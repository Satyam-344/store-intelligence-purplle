#!/usr/bin/env bash
# One command to process all CCTV clips and feed events into the API.
# Usage:
#   bash scripts/run_pipeline.sh
#   bash scripts/run_pipeline.sh --skip-preview

set -e

echo "========================================"
echo " Store Intelligence — Pipeline Runner   "
echo "========================================"

# Step 1: Preview tripwire/zone overlays (skip with --skip-preview)
if [[ "$1" != "--skip-preview" ]]; then
    echo ""
    echo "[Step 1/3] Generating calibration previews..."
    python scripts/preview_tripwire.py
    echo ""
    echo "CHECK: Open ./data/preview_*.png and verify:"
    echo "  - Entry cameras: red line crosses the entrance door"
    echo "  - Floor cameras: zones match actual store floor areas"
    echo ""
    read -p "Proceed with pipeline? (y/N): " confirm
    [[ "$confirm" =~ ^[Yy]$ ]] || { echo "Aborted. Edit app/config.py and re-run."; exit 1; }
fi

# Step 2: Run video processing pipeline
echo ""
echo "[Step 2/3] Running detection pipeline (this takes 2-4 hours on CPU)..."
python -m scripts.ingest

# Step 3: Verify events were generated
echo ""
echo "[Step 3/3] Verifying pipeline output..."
python -c "
import sqlite3
conn = sqlite3.connect('./data/store.db')
count = conn.execute('SELECT COUNT(*) FROM events').fetchone()[0]
stores = conn.execute('SELECT DISTINCT store_id FROM events').fetchall()
types = conn.execute('SELECT event_type, COUNT(*) FROM events GROUP BY event_type').fetchall()
conn.close()
print(f'Total events: {count}')
for s in stores: print(f'  Store: {s[0]}')
for t, c in types: print(f'  {t}: {c}')
"

echo ""
echo "Pipeline complete! Start the API with:"
echo "  uvicorn app.main:app --reload"
echo "  curl http://localhost:8000/stores/STORE_BLR_002/metrics"
