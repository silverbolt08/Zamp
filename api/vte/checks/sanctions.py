"""Loader for the bundled watchlist snapshot (UN Consolidated List + MHA UAPA).

Loading only; matching lives elsewhere. Nothing is cached at import time.
"""

import csv
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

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
