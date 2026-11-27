"""Print the parsed Extraction for one file.

    python -m scripts.extract_one <path> [--fake]

--fake uses the synth truth index (by sha256) instead of the configured provider.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from vte.llm.schemas import DocumentInput, Extraction

_MIME = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--fake", action="store_true")
    args = ap.parse_args()
    p = Path(args.path)
    data = p.read_bytes()
    doc = DocumentInput(
        sha256=hashlib.sha256(data).hexdigest(),
        mime=_MIME.get(p.suffix.lower(), "application/octet-stream"),
        content=data,
    )
    if args.fake:
        from vte.llm.fake import FakeProvider

        idx = Path(__file__).resolve().parents[1] / "synth_out" / "truth_index.json"
        truth = {
            k: Extraction.model_validate(v)
            for k, v in json.loads(idx.read_text(encoding="utf-8")).items()
        }
        provider = FakeProvider(truth)
    else:
        from vte.llm import get_provider

        provider = get_provider()
    ext = await provider.extract(doc)
    print(ext.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(main())
