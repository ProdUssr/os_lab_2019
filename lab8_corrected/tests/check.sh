#!/usr/bin/env bash
set -euo pipefail
python -m unittest discover -s tests -v 2>&1 | tee /out/unit.txt
bash tests/mounted.sh 2>&1 | tee /out/mounted.txt
python tests/sync_cost.py | tee /out/sync-cost.csv

