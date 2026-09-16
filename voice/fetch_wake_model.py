# -*- coding: utf-8 -*-
"""Fetch the 「小星」 keyword-spotting model into the Git-ignored .local area.

The model is deployment data and never enters the repository. Which host is
reachable from this network changes by the hour, so the GitHub release archive is
tried first and the Hugging Face mirror second.

Usage:
    python voice/fetch_wake_model.py
"""

from __future__ import annotations

import io
import os
import sys
import tarfile
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
os.environ["NO_PROXY"] = "*"

REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL = "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
DEST = REPO_ROOT / ".local" / "models"
SOURCES = [
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/%s.tar.bz2" % MODEL,
    "https://hf-mirror.com/csukuangfj/%s/resolve/main/%s.tar.bz2" % (MODEL, MODEL),
]

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def main() -> int:
    target = DEST / MODEL
    if target.is_dir():
        names = os.listdir(target)
        if any("encoder" in n and n.endswith(".onnx") for n in names) and "tokens.txt" in names:
            print("model already present: %s" % target)
            return 0

    DEST.mkdir(parents=True, exist_ok=True)
    blob = None
    for url in SOURCES:
        print("trying %s" % url)
        try:
            with _opener.open(url, timeout=1800) as response:
                blob = response.read()
            print("  got %d bytes" % len(blob))
            break
        except Exception as exc:
            print("  failed: %s: %s" % (type(exc).__name__, exc))
    if blob is None:
        raise SystemExit("no source could be reached; download %s.tar.bz2 manually into %s"
                         % (MODEL, DEST))

    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:bz2") as archive:
        archive.extractall(DEST)  # noqa: S202 - archive comes from the model publisher
    for name in sorted(os.listdir(target)):
        full = target / name
        if full.is_file():
            print("  %-48s %10d" % (name, full.stat().st_size))
    print("WAKE_MODEL_READY %s" % target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
