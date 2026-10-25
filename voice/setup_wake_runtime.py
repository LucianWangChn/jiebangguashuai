# -*- coding: utf-8 -*-
"""Build the local wake-word runtime for 「小星」 from a clean checkout.

Why a separate environment is required
-------------------------------------
The other services run under `.local/venv`, which is an MSYS2 mingw build of
CPython. Its extension suffix is `.cp312-mingw_x86_64_ucrt_gnu.pyd`, so PyPI's
`win_amd64` extension modules cannot be imported at all - the file is simply not
found. That never showed up before because every package in that venv is pure
Python.

sherpa-onnx is a native extension, so the wake-word relay runs under its own
CPython 3.11 environment (`.local/kws-venv`) created from the CPython that
DevEco Studio ships. This script creates that environment and installs:

* `sherpa-onnx 1.13.8` (cp311 win_amd64) - the keyword spotter
* `onnxruntime` (cp311 win_amd64) - sherpa 1.12+ links onnxruntime dynamically;
  1.9.30 bundles its own but that build cannot read the 2025-12-20 KWS model
  ("No graph was found in the protobuf"), so a current onnxruntime is required
  and its `onnxruntime.dll` is copied next to sherpa's extension module
* `websockets`, `websocket-client`, `requests` (+ its dependencies) for the
  relay and the Huawei SIS SDK

pip is unusable in this repository (it is pinned to a dead proxy), so wheels are
downloaded from the Tsinghua mirror and unpacked into site-packages directly.

Usage
-----
    .local\\venv\\bin\\python.exe voice\\setup_wake_runtime.py [--base-python PATH]

Then start the relay with the KWS interpreter:

    .local\\kws-venv\\Scripts\\python.exe -m voice.relay --host 0.0.0.0 --port 8796 --allow-lan

and fetch the model into `.local/models/` (see `voice/README.md`).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
os.environ["NO_PROXY"] = "*"

REPO_ROOT = Path(__file__).resolve().parents[1]
MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple/%s/"

# (package, required wheel-name tokens, version prefix or "")
PURE_PACKAGES = [
    ("websockets", ["py3-none-any"], "17.1"),
    ("websocket-client", ["py3-none-any"], ""),
    ("requests", ["py3-none-any"], ""),
    ("certifi", ["py3-none-any"], ""),
    ("idna", ["py3-none-any"], ""),
    ("urllib3", ["py3-none-any"], ""),
    ("charset-normalizer", ["py3-none-any"], ""),
]
NATIVE_PACKAGES = [
    ("numpy", ["cp311", "win_amd64"], ""),
    ("sherpa-onnx", ["cp311", "win_amd64"], "1.13.8"),
    ("onnxruntime", ["cp311", "win_amd64"], ""),
]

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _version_key(name: str) -> tuple:
    match = re.match(r"[A-Za-z0-9_.]+-([0-9][^-]*)-", name)
    return tuple(int(part) for part in re.findall(r"\d+", match.group(1))) if match else (0,)


def _pick(package: str, tokens: list[str], version: str) -> str:
    index = MIRROR % package
    html = _opener.open(index, timeout=60).read().decode("utf-8", "replace")
    links = [link.split("#")[0] for link in re.findall(r'href="([^"]+)"', html)]
    hits = [
        (link.rsplit("/", 1)[-1], link) for link in links
        if link.endswith(".whl")
        and all(token in link.rsplit("/", 1)[-1] for token in tokens)
        and "py2.py3" not in link.rsplit("/", 1)[-1]
        and (not version or link.rsplit("/", 1)[-1].split("-")[1].startswith(version))
    ]
    if not hits:
        raise SystemExit("no wheel for %s matching %s" % (package, tokens))
    name, link = max(hits, key=lambda pair: _version_key(pair[0]))
    return urllib.parse.urljoin(index, link)


def _fetch(url: str, cache: Path) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / url.rsplit("/", 1)[-1]
    if not target.is_file() or target.stat().st_size == 0:
        print("  downloading %s" % target.name)
        with _opener.open(url, timeout=1800) as response, open(target, "wb") as handle:
            shutil.copyfileobj(response, handle, 1 << 20)
    return target


def _install(package: str, tokens: list[str], version: str, site: Path, cache: Path) -> None:
    wheel = _fetch(_pick(package, tokens, version), cache)
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(site)
    print("  installed %-52s %d bytes" % (wheel.name, wheel.stat().st_size))


def main() -> int:
    parser = argparse.ArgumentParser(description="build the local wake-word runtime")
    parser.add_argument(
        "--base-python",
        default=os.environ.get("WAKE_BASE_PYTHON", ""),
        help="a CPython 3.11 (MSVC) interpreter; may also be supplied as WAKE_BASE_PYTHON",
    )
    parser.add_argument("--venv", default=str(REPO_ROOT / ".local" / "kws-venv"))
    parser.add_argument("--recreate", action="store_true", help="delete an existing venv first")
    args = parser.parse_args()

    if not args.base_python:
        raise SystemExit("pass --base-python to a CPython 3.11 (MSVC) interpreter "
                         "or set WAKE_BASE_PYTHON")
    base = Path(args.base_python)
    if not base.is_file():
        raise SystemExit("base interpreter not found: %s\n"
                         "Install DevEco Studio or pass --base-python to a CPython 3.11 (MSVC) build."
                         % base)
    venv = Path(args.venv)
    if args.recreate and venv.exists():
        shutil.rmtree(venv)
    if not (venv / "Scripts" / "python.exe").is_file():
        print("creating venv at %s" % venv)
        venv.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(base), "-m", "venv", "--without-pip", str(venv)], check=True)
    site = venv / "Lib" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    cache = REPO_ROOT / ".local" / "wheels"

    print("pure-python dependencies")
    for package, tokens, version in PURE_PACKAGES:
        _install(package, tokens, version, site, cache)

    print("native dependencies")
    for package, tokens, version in NATIVE_PACKAGES:
        _install(package, tokens, version, site, cache)

    # sherpa's extension module imports onnxruntime.dll by plain name, so the DLL
    # has to sit next to the .pyd. Leaving the 1.9.30 copy there would load a
    # build that cannot parse current models.
    ort = site / "onnxruntime" / "capi" / "onnxruntime.dll"
    shared = site / "onnxruntime" / "capi" / "onnxruntime_providers_shared.dll"
    lib = site / "sherpa_onnx" / "lib"
    for name in ("onnxruntime.dll", "onnxruntime_providers_shared.dll"):
        source = site / name if (site / name).is_file() else (ort.parent / name)
        if source.is_file():
            shutil.copy2(source, lib / name)
            print("  placed %s next to the sherpa extension" % name)
    if not ort.is_file() and not (lib / "onnxruntime.dll").is_file():
        print("  WARNING: onnxruntime.dll not found; the spotter will fail to load")

    probe = (
        "import sys, numpy, sherpa_onnx;"
        "print('python', sys.version.split()[0]);"
        "print('sherpa', sherpa_onnx.__version__);"
        "print('KeywordSpotter', hasattr(sherpa_onnx, 'KeywordSpotter'))"
    )
    done = subprocess.run([str(venv / "Scripts" / "python.exe"), "-c", probe],
                          cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8")
    print(done.stdout.strip() or done.stderr.strip())
    ok = done.returncode == 0
    print("WAKE_RUNTIME_%s" % ("READY" if ok else "FAILED"))
    print("model: fetch into %s and see voice/README.md" % (REPO_ROOT / ".local" / "models"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
