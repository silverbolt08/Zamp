"""Loader for the bundled watchlist snapshot (UN Consolidated List + MHA UAPA).

Loading, then screening (SanctionsIndex, built once on first use). Nothing is loaded at
import time.
"""

import csv
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict
from rapidfuzz import fuzz, process

from vte.checks.catalog import make_result
from vte.checks.names import normalise_company
from vte.models import CheckResult, Evidence, IssueCode, Stage

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

_INDIVIDUAL_NAME_PARTS = ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME")


class WatchEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: Literal["UN", "MHA_UAPA"]
    ref: str
    name: str
    kind: Literal["individual", "entity"]
    aliases: list[str]
    program: str


def _norm(text: str | None) -> str:
    return " ".join((text or "").split())


def _child_text(el: ET.Element, tag: str) -> str:
    return _norm(el.findtext(tag))


def _un_entries(path: Path) -> list[WatchEntry]:
    root = ET.parse(path).getroot()
    out: list[WatchEntry] = []
    groups = (
        ("INDIVIDUALS/INDIVIDUAL", "individual", "INDIVIDUAL_ALIAS"),
        ("ENTITIES/ENTITY", "entity", "ENTITY_ALIAS"),
    )
    for xpath, kind, alias_tag in groups:
        for el in root.findall(xpath):
            if kind == "individual":
                name = _norm(" ".join(_child_text(el, t) for t in _INDIVIDUAL_NAME_PARTS))
            else:
                name = _child_text(el, "FIRST_NAME")
            if not name:
                continue
            aliases = [a for a in (_child_text(x, "ALIAS_NAME") for x in el.findall(alias_tag)) if a]
            out.append(
                WatchEntry(
                    source="UN",
                    ref=_child_text(el, "REFERENCE_NUMBER"),
                    name=name,
                    kind=kind,
                    aliases=aliases,
                    program=_child_text(el, "UN_LIST_TYPE"),
                )
            )
    return out


def _mha_entries(path: Path) -> list[WatchEntry]:
    out: list[WatchEntry] = []
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            name = _norm(row.get("name"))
            if not name:
                continue
            aliases = [a for a in (_norm(p) for p in (row.get("aliases") or "").split(";")) if a]
            out.append(
                WatchEntry(
                    source="MHA_UAPA",
                    ref=_norm(row.get("ref")),
                    name=name,
                    kind=_norm(row.get("kind")),  # type: ignore[arg-type]
                    aliases=aliases,
                    program="UAPA " + _norm(row.get("schedule")) + " Schedule",
                )
            )
    return out


def load_watchlist(dir: Path = DATA_DIR / "watchlist") -> list[WatchEntry]:
    return _un_entries(dir / "un_consolidated.xml") + _mha_entries(dir / "mha_uapa.csv")


# --- screening -------------------------------------------------------------------------------

HIT_AT = 92
POSSIBLE_AT = 85
_SOURCE_LABEL = {"UN": "UN Consolidated List", "MHA_UAPA": "MHA UAPA list"}


class Match(BaseModel):
    model_config = ConfigDict(frozen=True)

    entry: WatchEntry
    name: str  # the listed name or alias that matched
    score: int


class SanctionsIndex:
    """Every listed name and alias, normalised once. A query is scored against all of them with
    token_sort_ratio (word order ignored, spelling not): a few thousand short strings, well under
    the 200 ms budget, so no blocking that could hide a near-match is needed."""

    def __init__(self, entries: list[WatchEntry]):
        self._keys: list[str] = []
        self._owners: list[tuple[WatchEntry, str]] = []
        for e in entries:
            for n in [e.name, *e.aliases]:
                key = normalise_company(n)
                if key:
                    self._keys.append(key)
                    self._owners.append((e, n))

    def screen(self, name: str | None, kinds: tuple[str, ...] = ("individual", "entity"),
               limit: int = 3) -> list[Match]:
        q = normalise_company(name)
        if not q:
            return []
        found = process.extract(q, self._keys, scorer=fuzz.token_sort_ratio,
                                score_cutoff=POSSIBLE_AT, limit=limit * 4)
        best: dict[tuple[str, str], Match] = {}
        for _key, score, i in found:
            entry, listed = self._owners[i]
            if entry.kind not in kinds:
                continue
            k = (entry.source, entry.ref)
            if k not in best or score > best[k].score:
                best[k] = Match(entry=entry, name=listed, score=int(score))
        return sorted(best.values(), key=lambda m: -m.score)[:limit]


_index: SanctionsIndex | None = None


def get_index() -> SanctionsIndex:
    global _index
    if _index is None:
        _index = SanctionsIndex(load_watchlist())
    return _index


def _reference(m: Match) -> str:
    e = m.entry
    return f"{m.name} ({_SOURCE_LABEL[e.source]}, ref {e.ref}, {e.program})"


def _screen_check(cid: str, label: str, value: object, deps: list[str],
                  kinds: tuple[str, ...]) -> CheckResult:
    rule = (f"The {label} is screened against the UN Consolidated List and the MHA UAPA list: "
            f"similarity >= {HIT_AT} rejects, {POSSIBLE_AT}-{HIT_AT - 1} goes to staff review.")
    name = value.strip() if isinstance(value, str) else ""
    if not name:
        return make_result(cid, Stage.sanctions, None, f"Skipped: no {label}", rule, [], deps)
    matches = get_index().screen(name, kinds)
    if not matches:
        return make_result(cid, Stage.sanctions, None, f"No watchlist match for the {label}",
                           rule, [Evidence(field=deps[0].split(":", 1)[1], extracted_value=name)],
                           deps)
    ev = [Evidence(field=deps[0].split(":", 1)[1], extracted_value=name,
                   reference_value=_reference(m), confidence=m.score / 100) for m in matches]
    top = matches[0]
    if top.score >= HIT_AT:
        return make_result(cid, Stage.sanctions, IssueCode.SANCTIONS_HIT,
                           f"The {label} matches a watchlist entry (score {top.score})",
                           rule, ev, deps)
    return make_result(cid, Stage.sanctions, IssueCode.SANCTIONS_POSSIBLE,
                       f"The {label} is similar to a watchlist entry (score {top.score}) — "
                       "staff to verify", rule, ev, deps)


def sanctions_checks(submission: dict) -> list[CheckResult]:
    """`sanctions.vendor` (legal name) and `sanctions.signatory`. Staff-only evidence names the
    listed entry; nothing here is ever shown to the vendor (no vendor_text)."""
    vendor_name = submission.get("legal_name") or submission.get("company_name")
    return [
        _screen_check("sanctions.vendor", "vendor's legal name", vendor_name,
                      ["field:legal_name"], ("entity", "individual")),
        _screen_check("sanctions.signatory", "signatory", submission.get("signatory_name"),
                      ["field:signatory_name"], ("individual",)),
    ]
