# ESV RAG Roadmap

## Immediate (Closeout)
- Fix `if __name__ == "__main__":` ordering in `/home/tim/ESV/test_esv_rag.py`.
- Archive `/tmp/sweep_esv_dups.py` and `/tmp/esv_66book_sweep.jsonl` into `/home/tim/ESV/artifacts/`.
- Record SHA-256 checksums for `query_esv.py`, `test_esv_rag.py`, and the sweep ledger.

## Short-Term (CI & Guardrails)
- Track `/home/tim/ESV` in git for clean diffs instead of `/tmp` backups.
- Add an allowlist for expected OT repetition chapters (`Numbers 7`, `Numbers 29`, `Leviticus 4`, `Ezekiel 18`, `Numbers 1`, `Ezekiel 20`) in the sweep runner.
- Add regression checks for verse monotonicity and `source_file` pinning.

## Medium-Term (Pipeline & Features)
- Fix upstream EPUB splice extraction during `esv_rag.sqlite` builds.
- Support explicit verse-range lookups in `--passage`.
- Add vector-endpoint and embedding-dimension health checks.
