# ESV RAG Version Journal

- **v0.1.0 (2026-12-21)** — Baseline read-only FTS5 + RRF retrieval CLI (`query_esv.py`, `/home/tim/.local/bin/query-esv`).
- **v0.2.0 (2026-12-21)** — Added `--chapter` / `--passage` and `lookup_chapter_sections()` backed by `esv_rag.sqlite` (`sections` table).
- **v0.3.0 (2026-12-22)** — Lowered `seen_norms` threshold from 80 to 45 chars; cleared Romans 1 (`near_dup_15=0`).
- **v0.4.0 (2026-12-22)** — Added `_collapse_local_duplicate_runs` (`ngram_len=12`, `max_gap_words=250`) in `lookup_chapter_sections()`; cleared Galatians 2 (`91 -> 0`), John 3 (`29 -> 0`), and Ephesians 2 (`11 -> 0`) while preserving Psalm 136 refrains.
- **v0.5.0 (2026-12-22)** — Completed 66-book / 1,189-chapter sweep (0 misses; 6 expected OT repetition flags) and added `test_query_esv_no_intra_row_splices` to `test_esv_rag.py`.
