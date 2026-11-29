"""Record genuine Gemini readings of every demo-scenario document into the demo cache.

    python -m scripts.record_demo_cache [--scenario ID ...] [--force] [--only S/FILE ...] [--check]

Run from api/ with GEMINI_API_KEY set. Every document of the demo scenarios (including E3's
portal reply) is read by the real Gemini stack (main model + backup model, one call at a time,
back-off) and written to vte/data/llm_cache/ with the same key a demo run computes. Documents
already cached are skipped unless --force. A document Gemini could not read is not written;
re-run the script to fill the gap.

Each reading is compared with synth_out/truth_index.json. A disagreement is reported, never
fixed: the cache holds what Gemini actually read. Exit code 1 if any document failed or
disagrees with the truth index.

--check needs no network or key: it lists the demo documents missing from the cache (exit 1 if
any are missing).

Vendor messages are not recorded by this script: their prompt is built by the workflow's
communication stage from the run's checks, so they are recorded by running the demo itself
with the cache in `fill` mode (replay what is recorded, call Gemini and write what is not):

  1. Set DEMO_CACHE=fill (and a GEMINI_API_KEY with quota) for the api, then restart it.
  2. From the demo panel, run E2B and E3 (the scenarios that wait for the vendor; the other
     decisions use the fixed template and make no model call). Each writes one
     `write_message` file to vte/data/llm_cache/ (the prompt carries the [PORTAL_LINK]
     placeholder, never the real link, so the key is the same on every run).
  3. Check each run's vendor message has source "llm". A "template" source means the model
     failed or its rewrite was refused by the leak/completeness checks; a refused rewrite is
     still written, so delete that new file (`git status` lists it) and try again. Then set
     DEMO_CACHE=on again and commit the new files.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from vte.checks.consistency import parse_doc_date
from vte.checks.formats import norm_id
from vte.checks.intake import _ID_FIELDS, CONFIDENCE_THRESHOLD
from vte.checks.names import PASS_AT, name_score
from vte.config import get_settings
from vte.llm import gemini_reader, load_truth_index
from vte.llm.base import LLMUnavailable
from vte.llm.cache import DEFAULT_CACHE_DIR, CachedProvider, extract_cache_path
from vte.llm.limiter import RateLimited
from vte.llm.schemas import FIELDS_BY_TYPE, DocumentInput, Extraction
from vte.routes.demo import SCENARIOS, SCENARIOS_DIR
from vte.routes.uploads import validate_upload

DEMO_SCENARIOS: tuple[str, ...] = tuple(s["id"] for s in SCENARIOS)
# Provenance of each recording (which document, which model, when). Not read by the app.
MANIFEST = DEFAULT_CACHE_DIR / "recordings.json"
_DATE_FIELDS = {"registration_date", "document_date"}


@dataclass
class DemoDoc:
    scenario: str
    path: Path
    doc: DocumentInput = field(repr=False)

    @property
    def label(self) -> str:
        return self.path.relative_to(SCENARIOS_DIR).as_posix()


def _demo_doc(scenario: str, path: Path) -> DemoDoc:
    # Same construction as a demo run: validate_upload sniffs the mime exactly as the upload
    # route does, and documents are keyed by the sha256 of their bytes (repo.add_document).
    upload = validate_upload(path.name, path.read_bytes())
    sha = hashlib.sha256(upload.content).hexdigest()
    return DemoDoc(scenario, path, DocumentInput(sha256=sha, mime=upload.mime,
                                                 content=upload.content))


def demo_documents(scenarios: tuple[str, ...] | list[str] = DEMO_SCENARIOS) -> list[DemoDoc]:
    """Every document a demo run reads: each scenario's submission documents, then any portal
    reply documents in its reply/ folder."""
    docs = []
    for sid in scenarios:
        folder = SCENARIOS_DIR / sid
        names = json.loads((folder / "submission.json").read_text(encoding="utf-8"))["documents"]
        docs += [_demo_doc(sid, folder / n) for n in names]
        reply = folder / "reply"
        if reply.is_dir():
            docs += [_demo_doc(sid, p) for p in sorted(reply.iterdir()) if p.is_file()]
    return docs


def cached_reading(d: DemoDoc, cache_dir: Path | None = None) -> Extraction | None:
    path = extract_cache_path(d.doc.sha256, cache_dir)
    if not path.is_file():
        return None
    try:
        return Extraction.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def missing_from_cache(docs: list[DemoDoc], cache_dir: Path | None = None) -> list[DemoDoc]:
    return [d for d in docs if cached_reading(d, cache_dir) is None]


# -- comparison with the truth index ----------------------------------------------------------


@dataclass
class Comparison:
    disagreements: list[str] = field(default_factory=list)
    # Differs as text, but the rules' own name/address matcher scores it a match (>= PASS_AT).
    equivalent: list[str] = field(default_factory=list)
    low_confidence: list[str] = field(default_factory=list)
    # issued_on is the LLM's own reading of the issue date; no rule reads it (the address-proof
    # age check uses the OCR-confirmed document_date field), so it is reported but not counted.
    unused: list[str] = field(default_factory=list)


def _text(s: str) -> str:
    return " ".join(re.sub(r"[^\w]", " ", s.upper()).split())


def _same(name: str, truth: str | None, read: str | None) -> str:
    """'same', 'equivalent' or 'differs'. ID fields are normalised as the intake check does
    (norm_id); dates by value; other text by case, punctuation and spacing."""
    if truth is None or read is None:
        return "same" if truth == read else "differs"
    if name in _ID_FIELDS:
        return "same" if norm_id(truth) == norm_id(read) else "differs"
    if name in _DATE_FIELDS:
        a, b = parse_doc_date(truth), parse_doc_date(read)
        if a is not None and a == b:
            return "same"
    if _text(truth) == _text(read):
        return "same"
    return "equivalent" if name_score(truth, read) >= PASS_AT else "differs"


def compare(truth: Extraction | None, read: Extraction) -> Comparison:
    out = Comparison()
    if truth is None:
        out.disagreements.append("not in the truth index")
        return out
    if truth.doc_type != read.doc_type:
        out.disagreements.append(
            f"doc_type: truth {truth.doc_type.value}, read {read.doc_type.value}")
    # The intake keeps only the fields of the document's type; compare those.
    names = set(FIELDS_BY_TYPE.get(truth.doc_type, [])) | set(truth.fields)
    for name in sorted(names):
        t, r = truth.fields.get(name), read.fields.get(name)
        tv, rv = (t.value if t else None), (r.value if r else None)
        verdict = _same(name, tv, rv)
        line = f"{name}: truth {tv!r}, read {rv!r}"
        if verdict == "differs":
            out.disagreements.append(line)
        elif verdict == "equivalent":
            out.equivalent.append(line)
        if r is not None and r.value and r.confidence < CONFIDENCE_THRESHOLD:
            out.low_confidence.append(f"{name} ({r.confidence:.2f})")
    if truth.issued_on != read.issued_on:
        out.unused.append(f"issued_on: truth {truth.issued_on}, read {read.issued_on}")
    return out


# -- recording --------------------------------------------------------------------------------


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Row:
    label: str
    status: str  # cached | recorded | failed
    model: str | None = None
    seconds: float | None = None
    doc_type: str | None = None
    comparison: Comparison | None = None
    error: str | None = None
    replaced: Comparison | None = None  # --force/--only: how the overwritten reading compared


def _print_row(row: Row) -> None:
    secs = f"{row.seconds:5.1f}s" if row.seconds is not None else "    - "
    print(f"{row.label:<42} {row.status:<9} {row.model or '-':<24} {secs} "
          f"{row.doc_type or '-'}", flush=True)
    if row.error:
        print(f"    error: {row.error}", flush=True)
    if row.replaced is not None:
        n = len(row.replaced.disagreements)
        print(f"    replaced the previous recording ({n} disagreement{'s' * (n != 1)} "
              "with the truth index)", flush=True)
    c = row.comparison
    if c:
        for line in c.disagreements:
            print(f"    DISAGREES  {line}", flush=True)
        for line in c.equivalent:
            print(f"    equivalent {line}", flush=True)
        for line in c.unused:
            print(f"    unused     {line}", flush=True)
        if c.low_confidence:
            print(f"    low confidence: {', '.join(c.low_confidence)}", flush=True)


def write_manifest(manifest: dict, path: Path = MANIFEST) -> None:
    """Sorted pretty JSON, written to a temp file then swapped in (never half-written)."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(dict(sorted(manifest.items())), indent=2) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


async def record_extractions(docs: list[DemoDoc], force: bool) -> list[Row]:
    async def on_wait(seconds: float, reason: str) -> None:
        print(f"    ... back-off {seconds:g} s ({reason})", flush=True)

    recorder = CachedProvider(RateLimited(gemini_reader(), on_wait=on_wait), mode="record")
    truth = load_truth_index()
    manifest = json.loads(MANIFEST.read_text("utf-8")) if MANIFEST.is_file() else {}
    rows = []
    for d in docs:
        existing = None if force else cached_reading(d)
        if existing is not None:
            recorded_by = manifest.get(extract_cache_path(d.doc.sha256).name, {}).get("model")
            row = Row(d.label, "cached", model=recorded_by, doc_type=existing.doc_type.value,
                      comparison=compare(truth.get(d.doc.sha256), existing))
        else:
            previous = cached_reading(d)  # only replaced once the new read succeeds
            t0 = time.monotonic()
            try:
                ext = await recorder.extract(d.doc)  # record mode writes the reading
            except LLMUnavailable as e:
                row = Row(d.label, "failed", seconds=time.monotonic() - t0, error=str(e)[:300])
            else:
                row = Row(d.label, "recorded", model=recorder.answered_by(d.doc.sha256),
                          seconds=time.monotonic() - t0, doc_type=ext.doc_type.value,
                          comparison=compare(truth.get(d.doc.sha256), ext),
                          replaced=(compare(truth.get(d.doc.sha256), previous)
                                    if previous is not None else None))
                manifest[extract_cache_path(d.doc.sha256).name] = {
                    "document": d.label, "sha256": d.doc.sha256, "model": row.model,
                    "seconds": round(row.seconds, 1), "recorded_at": _now()}
                write_manifest(manifest)
        _print_row(row)
        rows.append(row)
    return rows


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scenario", action="append", choices=DEMO_SCENARIOS,
                    help="only this scenario (repeatable); default: all")
    ap.add_argument("--force", action="store_true", help="re-record documents already cached")
    ap.add_argument("--only", action="append", metavar="SCENARIO/FILE",
                    help="re-record just this document, e.g. HP/electricity_bill.pdf (repeatable)")
    ap.add_argument("--check", action="store_true",
                    help="no network: list demo documents missing from the cache")
    args = ap.parse_args(argv)
    scenarios = tuple(args.scenario) if args.scenario else DEMO_SCENARIOS
    docs = demo_documents(scenarios)
    if args.only:
        unknown = set(args.only) - {d.label for d in docs}
        if unknown:
            ap.error(f"not a demo document: {', '.join(sorted(unknown))}")
        docs = [d for d in docs if d.label in args.only]

    if args.check:
        missing = missing_from_cache(docs)
        for d in missing:
            print(f"missing: {d.label}")
        print(f"{len(docs) - len(missing)}/{len(docs)} demo documents cached")
        return 1 if missing else 0

    settings = get_settings()
    if not settings.gemini_api_key:
        print("GEMINI_API_KEY is not set; nothing recorded.", file=sys.stderr)
        return 2
    print(f"main model {settings.gemini_model}, backup {settings.gemini_fallback_model or '-'}")
    t0 = time.monotonic()
    rows = await record_extractions(docs, args.force or bool(args.only))
    failed = [r for r in rows if r.status == "failed"]
    disagree = [r for r in rows if r.comparison and r.comparison.disagreements]
    print(f"\n{len(rows)} documents in {time.monotonic() - t0:.0f} s: "
          f"{sum(r.status == 'recorded' for r in rows)} recorded, "
          f"{sum(r.status == 'cached' for r in rows)} already cached, {len(failed)} failed, "
          f"{len(disagree)} disagree with the truth index")
    return 1 if failed or disagree else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="    %(name)s: %(message)s")
    logging.getLogger("vte.llm.fallback").setLevel(logging.INFO)
    sys.exit(asyncio.run(main()))
