"""Audit one completed full experiment. Usage: python tests/validate_results.py out/full-..."""
import csv
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree


def validate(folder):
    if not (folder / "COMPLETE").is_file() or "quick=False" not in (folder / "environment.txt").read_text():
        raise ValueError("A completed --full experiment is required")
    expected = {}
    for tool in ("s3fs", "goofys", "api"):
        for run in range(1, 6):
            for workers in (1, 4):
                base = (tool, str(run), str(workers))
                for size in (1048576, 67108864):
                    for label, state in (("B1","initial"), ("B2","cold"), ("B2","warm")):
                        expected[base+(label,state,str(size),"3")] = 3
                for count in (100,1000):
                    expected[base+("B3","initial","4096",str(count))] = count
                    expected[base+("B4","after_remount","4096",str(count))] = count
                expected[base+("B5","after_remount","4096","random")] = 1000
                expected[base+("B6","functional","4096","random")] = 100
                expected[base+("B7","after_B4","0","1000")] = workers

    def rows(name):
        with (folder / name).open(encoding="utf8",newline="") as f:
            yield from csv.DictReader(f)

    def key(row):
        return tuple(row[c] for c in ("tool","run","concurrency","workload","cache_state","size_bytes","dataset"))

    counts = Counter()
    success = Counter()
    for row in rows("operations.csv"):
        k = key(row)
        if int(row["operation"]) != counts[k] or float(row["latency_ms"]) < 0:
            raise ValueError(f"Bad operation sequence: {k}")
        counts[k] += 1
        success[k] += int(row["success"])
        if row["success"] == "0" and (row["workload"] != "B6" or not row["error"]):
            raise ValueError(f"Unexpected failure: {row}")
    if counts != expected:
        raise ValueError("Missing or repeated workload groups")
    groups = list(rows("runs.csv"))
    if Counter(map(key, groups)) != Counter(expected.keys()):
        raise ValueError("Group summary is incomplete")
    for row in groups:
        k = key(row)
        if int(row["count"]) != counts[k] or int(row["successes"]) != success[k]:
            raise ValueError(f"Raw and grouped counts disagree: {k}")
        if row["workload"] == "B7" and int(row["s3_requests"]) < 0:
            raise ValueError("Server counter was reset")
    checks = list(rows("integrity.csv"))
    if len(checks) != 75 or any(r["verification"] != "ok" for r in checks):
        raise ValueError("Incomplete or failed B6 hash verification")
    for name in ("sequential.svg","small.svg","random.svg"):
        ElementTree.parse(folder / name)
    doc = (folder/"report.html").read_text(encoding="utf8")
    if "{{" in doc or doc.count("<section>") != 9:
        raise ValueError("Unresolved fields or incomplete report")
    print(f"OK: {len(groups)} groups, {sum(counts.values())} rows, {len(checks)} B6 checks, 3 figures, 9 sections")


if __name__ == "__main__":
    validate(Path(sys.argv[1]))

