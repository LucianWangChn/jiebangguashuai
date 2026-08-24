from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree


WORD_NAMESPACE = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def extract_docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml_bytes = archive.read("word/document.xml")
    root = ElementTree.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for paragraph in root.iter(f"{WORD_NAMESPACE}p"):
        parts = [
            node.text or ""
            for node in paragraph.iter(f"{WORD_NAMESPACE}t")
            if node.text
        ]
        text = "".join(parts).strip()
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract plain text from a .docx file.")
    parser.add_argument("path", help="Path to a .docx file")
    args = parser.parse_args()

    path = Path(args.path)
    if not path.is_file():
        print(f"not found: {path}", file=sys.stderr)
        return 2
    try:
        print(extract_docx_text(path))
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        print(f"failed to extract {path}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
