from pathlib import Path

from vte.checks.sanctions import load_watchlist

UN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<CONSOLIDATED_LIST>
  <INDIVIDUALS>
    <INDIVIDUAL>
      <FIRST_NAME> JOHN </FIRST_NAME>
      <SECOND_NAME>Q   PUBLIC</SECOND_NAME>
      <UN_LIST_TYPE>Al-Qaida</UN_LIST_TYPE>
      <REFERENCE_NUMBER>QDi.001</REFERENCE_NUMBER>
      <INDIVIDUAL_ALIAS><QUALITY>Good</QUALITY><ALIAS_NAME>Johnny P</ALIAS_NAME></INDIVIDUAL_ALIAS>
      <INDIVIDUAL_ALIAS><QUALITY>Low</QUALITY><ALIAS_NAME>J Public</ALIAS_NAME></INDIVIDUAL_ALIAS>
      <INDIVIDUAL_ALIAS><QUALITY>Low</QUALITY><ALIAS_NAME/></INDIVIDUAL_ALIAS>
    </INDIVIDUAL>
  </INDIVIDUALS>
  <ENTITIES/>
</CONSOLIDATED_LIST>
"""

MHA_HEADER = "ref,name,kind,aliases,schedule,source_url\n"


def test_loads_both_sources():
    entries = load_watchlist()
    un = [e for e in entries if e.source == "UN"]
    mha = [e for e in entries if e.source == "MHA_UAPA"]
    assert len(un) > 500
    assert len(mha) > 30
    assert all(e.name.strip() for e in entries)
    assert {e.kind for e in entries} == {"individual", "entity"}
    assert {e.program for e in mha} == {"UAPA First Schedule", "UAPA Fourth Schedule"}


def test_parses_un_aliases(tmp_path: Path):
    (tmp_path / "un_consolidated.xml").write_text(UN_XML, encoding="utf-8")
    (tmp_path / "mha_uapa.csv").write_text(MHA_HEADER, encoding="utf-8")
    entries = load_watchlist(tmp_path)
    assert len(entries) == 1
    e = entries[0]
    assert e.name == "JOHN Q PUBLIC"
    assert e.aliases == ["Johnny P", "J Public"]
    assert (e.source, e.ref, e.kind, e.program) == ("UN", "QDi.001", "individual", "Al-Qaida")


def test_skips_blank_names(tmp_path: Path):
    (tmp_path / "un_consolidated.xml").write_text(
        "<CONSOLIDATED_LIST><INDIVIDUALS/><ENTITIES/></CONSOLIDATED_LIST>", encoding="utf-8"
    )
    (tmp_path / "mha_uapa.csv").write_text(
        MHA_HEADER
        + "MHA-ORG-1,Real Org,entity,Alias One;Alias Two,First,http://x\n"
        + "MHA-ORG-2,   ,entity,,First,http://x\n",
        encoding="utf-8",
    )
    entries = load_watchlist(tmp_path)
    assert [e.ref for e in entries] == ["MHA-ORG-1"]
    assert entries[0].aliases == ["Alias One", "Alias Two"]
    assert entries[0].program == "UAPA First Schedule"
