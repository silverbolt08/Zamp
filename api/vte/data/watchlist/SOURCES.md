# Watchlist snapshot sources

Downloaded once on 2026-11-27 with the owner's approval. Never fetched at runtime. Regenerate manually with `python -m synth.watchlist` from `api/`.

| File | Source URL | Entries |
|---|---|---|
| `un_consolidated.xml` | https://scsanctions.un.org/resources/xml/en/consolidated.xml (UN Security Council Consolidated List, generated 2026-11-27) | 733 individuals, 275 entities (2,182,296 bytes, saved verbatim) |
| `mha_uapa.csv` (organisations, First Schedule) | https://www.mha.gov.in/files/documents/List46TerroristOrganisationsWebsite.pdf (MHA list of terrorist organisations under s.35 UAPA; linked from https://www.mha.gov.in/counter-terrorism-counter-radicalization-division) | 45 named organisations (`MHA-ORG-<serial>`; serial 33, a generic reference to the UN (Security Council) Act 1947 schedule, is not a name and is omitted) |
| `mha_uapa.csv` (individuals, Fourth Schedule) | https://www.mha.gov.in/individuals-terrorists-fourth-schedule-unlawful-activities-prevention-act (pages `?page=0` to `?page=7`) | 80 individuals (`MHA-IND-<n>` in page order) |

Notes: MHA publishes the organisation list only as a PDF, transcribed by hand into `synth/watchlist.py`. Individual aliases follow `@` on the page. Text is kept as published, including its spelling quirks.
