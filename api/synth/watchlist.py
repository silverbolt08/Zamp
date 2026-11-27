"""One-off helpers that produced the bundled watchlist snapshot.

Run manually: ``python -m synth.watchlist`` (from ``api/``). The committed files in
``vte/data/watchlist`` are the source of truth; nothing here runs at request time and
tests never touch the network.
"""

from __future__ import annotations

import csv
import html
import re
import urllib.request
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / "vte" / "data" / "watchlist"
UN_URL = "https://scsanctions.un.org/resources/xml/en/consolidated.xml"
IND_URL = "https://www.mha.gov.in/individuals-terrorists-fourth-schedule-unlawful-activities-prevention-act"
ORG_URL = "https://www.mha.gov.in/files/documents/List46TerroristOrganisationsWebsite.pdf"
UA = "Mozilla/5.0"

# Transcribed from the MHA PDF (First Schedule list). Serial 33 is a generic reference to
# the UN 1947-Act schedule, not a named organisation, so it is omitted.
ORGS: dict[int, str] = {
    1: "Babbar Khalsa International",
    2: "Khalistan Commando Force",
    3: "Khalistan Zindabad Force",
    4: "International Sikh Youth Federation",
    5: "Lashkar-E-Taiba/Pasban-E-Ahle Hadis/ The Resistance Front and all its manifestations and front Organisations",
    6: "Jaish-E-Mohammed/Tahreik-E-Furquan/ People's Anti-Fascist-Front (PAFF) and all its manifestations and front organisations",
    7: "Harkat-ul-Mujahideen/Harkat-ul-Ansar/Harkat-ul-Jehad-E-Islami or Ansar-Ul-Ummah",
    8: "Hizb-Ul-Mujahideen/Hizb-Ul-Mujahideen Pir Panjal Regiment",
    9: "Al-Umar-Mujahideen",
    10: "Jammu and Kashmir Islamic Front",
    11: "United Liberation Front of Assam (ULFA)",
    12: "National Democratic Front of Bodoland (NDFB) in Assam",
    13: "People Liberation Army (PLA)",
    14: "United National Liberation Front (UNLF)",
    15: "Peoples Revelutionary Party of Kangleipak (PREPAK)",
    16: "Kangleipak Communist Party (KCP)",
    17: "Kanglei Yaol Kanba Lup (KYKL)",
    18: "Manipur Peoples Liberation Front (MPLF)",
    19: "All Tripura Tiger Force",
    20: "National Liberation Front of Tripura",
    21: "Liberation Tigers of Tamil Eelam (LTTE)",
    22: "Students Islamic Movement of India (SIMI)",
    23: "Deendar Anjuman",
    24: "Communist Party of India (Marxizt-Leninst) - Peoples War, all its formations and front Organizations",
    25: "Maoist Communist Centre (MCC), all its formations and Front Organizations",
    26: "Al Badr",
    27: "Jamiat-ul-Mujahideen",
    28: "Al-Qaida/ Al-Qaida in Indian Sub-continent (AQIS) and all its manifestations",
    29: "Dukhtaran-E-Millat (DEM)",
    30: "Tamil Nadu Liberation Army (TNLA)",
    31: "Tamil National Retrieval Troops (TNRT)",
    32: "Akhil Bharat Nepali Ekta Samaj (ABNES)",
    34: "Communist Party of India (Maoist) all its formations and front organizations.",
    35: "Indian Mujahideen, all its formations and front organizations",
    36: "Garo National Liberation Army (GNLA), all its formations and front organizations",
    37: "Kamatapur Liberation Organization, all its formations and front organizations",
    38: "Islamic State/Islamic State of Iraq and Levant/Islamic State of Iraq and Syria/Daish/ Islamic State in Khorasan Province (ISKP) /ISIS Wilayat Khorasan/ Islamic State of Iraq and the Sham- Khorasan (ISISK) and all its manifestations",
    39: "National Socialist Council of Nagaland (Khaplang) (NSCN(K), all its formations and front organizations.",
    40: "The Khalistan Liberation Force and all its manifestations.",
    41: "Tehreek-ul-Mujahideen (TuM) and all its manifestations",
    42: "Jamaat-ul-Mujahideen Bangladesh or Jamaat-ul Mujahideen India or Jamaat-ul-Mujahideen Hindustan and all its manifestations",
    43: "Jammu and Kashmir Ghaznavi Force (JKGF) and all its manifestations and front organisations",
    44: "Khalistan Tiger Force (KTF) and all its manifestations and front organisations.",
    45: "Hizb-Ut-Tahrir (HuT) and all its manifestations and front organisations.",
    46: "Shahzad Bhatti Network (SBN)",
}

_SUFFIX = re.compile(
    r"[,\s]+(?:and\s+)?all its (?:manifestations|formations)(?: and (?:front|Front) [Oo]rgani[sz]ations)?\.?$",
    re.I,
)


def _clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" .,")
    return _SUFFIX.sub("", s).strip(" .,")


def split_org(raw: str) -> tuple[str, list[str]]:
    """Split 'A/B/C and all its manifestations' into name A and aliases [B, C]."""
    raw = _SUFFIX.sub("", re.sub(r"\s+", " ", raw).strip(" ."))
    parts = [_clean(p) for p in raw.split("/")]
    parts = [p for p in parts if p]
    return parts[0], parts[1:]


def split_individual(title: str) -> tuple[str, list[str]]:
    """MHA writes aliases after '@': 'Name @ alias1 @ alias2'."""
    parts = [re.sub(r"\s+", " ", p).strip(' .,;"“”') for p in title.split("@")]
    parts = [p for p in parts if p]
    return parts[0], parts[1:]


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310 - one-off, fixed URLs
        return r.read()


def fetch_individuals() -> list[str]:
    titles: list[str] = []
    for page in range(0, 20):
        text = _get(f"{IND_URL}?page={page}").decode("utf-8")
        found = re.findall(r'class="documentRecordTitle">\s*(.*?)\s*</div>', text, re.S)
        found = [html.unescape(re.sub(r"\s+", " ", t)).strip() for t in found]
        if not found or (titles and found[0] == titles[-10] if len(titles) >= 10 else False):
            break
        titles.extend(found)
        if len(found) < 10:
            break
    return titles


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "un_consolidated.xml").write_bytes(_get(UN_URL))
    rows = []
    for n, raw in ORGS.items():
        name, aliases = split_org(raw)
        rows.append([f"MHA-ORG-{n}", name, "entity", ";".join(aliases), "First", ORG_URL])
    for i, title in enumerate(fetch_individuals(), 1):
        name, aliases = split_individual(title)
        rows.append([f"MHA-IND-{i}", name, "individual", ";".join(aliases), "Fourth", IND_URL])
    with (OUT_DIR / "mha_uapa.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ref", "name", "kind", "aliases", "schedule", "source_url"])
        w.writerows(rows)


if __name__ == "__main__":
    main()
