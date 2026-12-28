#!/usr/bin/env bash
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ESV_DIR="${ESV_REPO_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
ART_DIR="$ESV_DIR/artifacts"
LOG_DIR="$ART_DIR/logs"
mkdir -p "$LOG_DIR"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
LOG_FILE="$LOG_DIR/sweep_${TS}.log"
REPORT_FILE="$ART_DIR/esv_66book_sweep_latest.jsonl"
SUMS_FILE="$ART_DIR/SHA256SUMS"

{
  echo "=== ESV Weekly Sweep Start: $TS ==="

  # 1. Verify tracked scripts/docs against SHA256SUMS (excluding the report that this run refreshes)
  if [ -f "$SUMS_FILE" ]; then
    tmp_sums="$(mktemp)"
    grep -v 'esv_66book_sweep\.jsonl$' "$SUMS_FILE" > "$tmp_sums"
    (cd "$ESV_DIR" && sha256sum -c --status "$tmp_sums")
    sha_rc=$?
    if [ "$sha_rc" -ne 0 ]; then
      (cd "$ESV_DIR" && sha256sum -c "$tmp_sums") || true
    fi
    rm -f "$tmp_sums"
  else
    echo "WARN: $SUMS_FILE missing"
    sha_rc=2
  fi
  echo "SHA256_RC=$sha_rc"

  # 2. Run allowlisted 66-book sweep
  python3 "$ART_DIR/sweep_esv_dups.py" \
    --threshold 5 \
    --report "$REPORT_FILE"
  sweep_rc=$?
  echo "SWEEP_RC=$sweep_rc"

  echo "=== ESV Weekly Sweep End: $(date -u +%Y%m%dT%H%M%SZ) ==="
} 2>&1 | tee -a "$LOG_FILE"

ln -sfn "$(basename "$LOG_FILE")" "$LOG_DIR/latest.log"

# Exit non-zero if either integrity check or sweep failed (sweep takes precedence if non-zero)
if [ "${sweep_rc:-1}" -ne 0 ]; then
  exit "$sweep_rc"
fi
if [ "${sha_rc:-1}" -ne 0 ]; then
  exit "$sha_rc"
fi
exit 0
