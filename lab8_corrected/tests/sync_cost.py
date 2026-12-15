"""Compare durable commit costs on the current local volume; never touches the lab DB."""
import statistics
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fs"))
from store import Store

print("mode,round,writes,p50_ms,p95_ms")
with tempfile.TemporaryDirectory(dir=".") as tmp:
    for rep in range(6):
        mode = ("FULL", "NORMAL")[rep % 2]
        store = Store(Path(tmp) / f"{rep}.db", mode)
        ino = store.create(1, b"sample", "file", 0o600)
        data = bytes(4096)
        times = []
        for i in range(201):
            start = time.perf_counter_ns()
            store.modify(ino, 0, data)
            if i:
                times.append((time.perf_counter_ns()-start)/1e6)
        print(f"{mode},{rep//2+1},200,{statistics.median(times):.4f},{sorted(times)[189]:.4f}")
        store.db.close()

