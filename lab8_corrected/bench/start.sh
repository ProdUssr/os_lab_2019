#!/usr/bin/env bash
set -euo pipefail
case "${1:-}" in
    --quick) mode=smoke ;;
    --full) mode=full; shift ;;
    *) echo 'expected --quick or --full'; exit 2 ;;
esac
out="/out/$mode-$(date -u +%Y%m%d-%H%M%S)"
curl -fsS --retry 30 --retry-connrefused --retry-delay 1 "$ENDPOINT/minio/health/ready"
python - <<'PY'
from bench.run import client, BUCKET
api = client()
if BUCKET not in [b["Name"] for b in api.list_buckets()["Buckets"]]:
    api.create_bucket(Bucket=BUCKET)
PY
trap 'bash bench/mount.sh goofys stop; bash bench/mount.sh s3fs stop' EXIT
bash bench/mount.sh s3fs
bash bench/mount.sh goofys
python bench/run.py "$out" "$@"
pip freeze > "$out/python-packages.txt"
curl -fsS "$ENDPOINT/minio/v2/metrics/cluster" | grep '^minio_software_version_info' > "$out/minio-version.txt" || echo 'See pinned image in compose.yaml' > "$out/minio-version.txt"
python bench/analyze.py "$out"
if [[ $mode == full ]]; then
    python tests/validate_results.py "$out" | tee "$out/validation.txt"
fi
echo "Report: $out/report.html"

