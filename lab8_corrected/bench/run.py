"""Run on Linux. Each invocation owns a fresh prefix. All timings use a monotonic clock."""
import argparse
import csv
import errno
import hashlib
import os
import platform
import random
import subprocess
import sys
import threading
import time
import uuid
from urllib.request import urlopen
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.config import Config

MIB = 1024**2
BIG = 64*MIB
SMALL = 4096
HERE = Path(__file__).resolve().parent
HOME = Path(os.environ["LAB_HOME"])
BUCKET = os.environ["BUCKET"]
ENDPOINT = os.environ["ENDPOINT"]
SESSION = uuid.uuid4().hex


def client():
    return boto3.client("s3", endpoint_url=ENDPOINT, config=Config(s3={"addressing_style": "path"}))


def keys(api, prefix):
    pages = api.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix)
    return [item["Key"] for page in pages for item in page.get("Contents", [])]


def cache_bytes():
    total = 0
    for root, _, files in os.walk(HOME / "cache"):
        for name in files:
            if name == "current":
                continue
            try:
                total += (Path(root) / name).stat().st_size
            except FileNotFoundError:
                pass
    return total


def request_counter():
    # Dedicated loopback MinIO, no concurrent bucket traffic during B7.
    with urlopen(ENDPOINT + "/minio/metrics/v3/api/requests", timeout=10) as response:
        lines = response.read().decode().splitlines()
    values = [float(line.split()[1]) for line in lines
              if line.startswith("minio_api_requests_total{")]
    if not values:
        raise RuntimeError("MinIO request counter unavailable; verify /minio/metrics/v3/api/requests")
    return int(sum(values))


class Access:
    def __init__(self, tool, prefix):
        self.tool, self.prefix = tool, prefix
        self.api = client()
        self.directory = HOME / tool / prefix
        if tool != "api":
            self.directory.mkdir(parents=True, exist_ok=True)

    def put(self, name, data):
        if self.tool == "api":
            self.api.put_object(Bucket=BUCKET, Key=self.prefix + name, Body=data)
        else:
            with (self.directory / name).open("wb") as f:
                if f.write(data) != len(data):
                    raise IOError("short write")

    def get(self, name, offset=None):
        if self.tool == "api":
            params = {} if offset is None else {"Range": f"bytes={offset}-{offset+SMALL-1}"}
            body = self.api.get_object(Bucket=BUCKET, Key=self.prefix + name, **params)["Body"]
            try:
                return body.read()
            finally:
                body.close()
        with (self.directory / name).open("rb") as f:
            return f.read() if offset is None else os.pread(f.fileno(), SMALL, offset)

    def patch(self, name, off, data):
        if self.tool == "api":
            raise NotImplementedError("PutObject has no in-place overwrite in this stand")
        with (self.directory / name).open("r+b", buffering=0) as f:
            if os.pwrite(f.fileno(), data, off) != len(data):
                raise IOError("short pwrite")

    def listing(self):
        if self.tool == "api":
            return sorted(k[len(self.prefix):] for k in keys(self.api, self.prefix) if k != self.prefix)
        return sorted(os.listdir(self.directory))

    def cold(self):
        if self.tool == "api":
            self.api.close()
            self.api = client()
        else:
            subprocess.run(["bash", str(HERE / "mount.sh"), self.tool], check=True)


def csv_writer(file, columns):
    writer = csv.DictWriter(file, fieldnames=columns.split())
    writer.writeheader()
    return writer


def measure(access, label, run, state, workers, size, count, operation, workload_set, files):
    raw, totals, _ = files
    base = dict(tool=access.tool, workload=label, run=run, cache_state=state,
                concurrency=workers, size_bytes=size, dataset=workload_set)
    def one(i):
        stamp = datetime.now(timezone.utc).isoformat()
        start = time.perf_counter_ns()
        status, error = "ok", ""
        try:
            operation(i)
        except Exception as exc:
            known = isinstance(exc, NotImplementedError) or (
                label == "B6" and isinstance(exc, OSError) and
                exc.errno in (errno.ENOSYS, errno.EOPNOTSUPP, errno.EINVAL, errno.ESPIPE))
            status = "unsupported" if known else "error"
            error = f"{type(exc).__name__}: {exc}"
        elapsed = (time.perf_counter_ns() - start) / 1e6
        return dict(**base, operation=i, timestamp=stamp, latency_ms=elapsed,
                    success=int(status == "ok"), status=status, error=error)

    stop = threading.Event()
    samples = []
    def sample():
        while not stop.is_set():
            samples.append(cache_bytes())
            stop.wait(.1)
    thread = threading.Thread(target=sample)
    if access.tool == "s3fs":
        thread.start()
    try:
        before = request_counter() if label == "B7" else None
        with ThreadPoolExecutor(workers) as pool:
            start = time.perf_counter()
            rows = list(pool.map(one, range(count)))
            duration = time.perf_counter() - start
        requests = request_counter() - before if before is not None else ""
    finally:
        stop.set()
        if thread.is_alive():
            thread.join()
    if run:
        raw.writerows(rows)
        ok = sum(row["success"] for row in rows)
        totals.writerow(dict(**base, count=count, successes=ok, duration_s=duration, s3_requests=requests,
                             ops_s=ok/duration, mib_s=ok*size/MIB/duration,
                             cache_peak_sample_bytes=max(samples + [cache_bytes()]) if access.tool == "s3fs" else ""))
    return rows


def suite(tool, run, workers, files, data, quick):
    prefix = f"bench/{tool}/{SESSION}/r{run}-c{workers}/"
    api = client()
    def access(folder):
        return Access(tool, prefix + folder + "/")
    def timed(a, lab, state, size, count, op, ds):
        return measure(a, lab, run, state, workers, size, count, op, ds, files)
    def check(data_read, expected_length):
        if len(data_read) != expected_length:
            raise IOError(f"short read {len(data_read)} / {expected_length}")
    def verify(a, name, expected_hash):
        body = api.get_object(Bucket=BUCKET, Key=a.prefix + name)["Body"]
        try:
            digest = hashlib.sha256()
            for chunk in body.iter_chunks(chunk_size=MIB):
                digest.update(chunk)
        finally:
            body.close()
        if digest.digest() != expected_hash:
            raise IOError(f"SHA-256 mismatch: {a.prefix}{name}")
    for size in ([MIB] if quick else [BIG, MIB]):
        a = access(f"seq-{size}")
        payload = data[:size]
        names = [f"large-{i}" for i in range(3)]
        timed(a, "B1", "initial", size, 3, lambda i: a.put(names[i], payload), "3")
        for name in names:
            verify(a, name, hashlib.sha256(payload).digest())
        a.cold()
        for state in ("cold", "warm"):
            received = [None] * len(names)
            def read_whole(i):
                received[i] = a.get(names[i])
                check(received[i], size)
            timed(a, "B2", state, size, 3, read_whole, "3")
            expected = hashlib.sha256(payload).digest()
            if any(buf is None or hashlib.sha256(buf).digest() != expected for buf in received):
                raise IOError(f"B2 {state}: content mismatch")
            del received
    for count in ([10] if quick else [100, 1000]):
        a = access(f"small-{count}")
        names = [f"file-{i:04}" for i in range(count)]
        small = data[:SMALL]
        timed(a, "B3", "initial", SMALL, count, lambda i: a.put(names[i], small), str(count))
        a.cold()
        def read_small(i):
            if a.get(names[i]) != small:
                raise IOError("wrong small-file content")
        timed(a, "B4", "after_remount", SMALL, count, read_small, str(count))
        if count == (10 if quick else 1000):
            def listing(_):
                if a.listing() != names:
                    raise IOError("directory membership mismatch")
            timed(a, "B7", "after_B4", 0, workers, listing, str(count))
    a = access("random")
    a.put("source", data)
    rng = random.Random(42)
    n = 10 if quick else 1000
    offsets = [SMALL * rng.randrange(len(data)//SMALL) for _ in range(n)]
    a.cold()
    def random_read(i):
        pos = offsets[i]
        if a.get("source", pos) != data[pos:pos+SMALL]:
            raise IOError("wrong range")
    timed(a, "B5", "after_remount", SMALL, n, random_read, "random")
    # One independent object per worker. Disjoint slots; per-lane exclusion
    # prevents stale whole-object rewrites racing on the same object.
    lanes = [threading.Lock() for _ in range(workers)]
    for lane in range(workers):
        a.put(f"target-{lane}", data)
    patch = bytes([0x5a]) * SMALL
    attempts = 8 if quick else 100
    slots = rng.sample(range(1, len(data)//SMALL), attempts)
    def overwrite(i):
        if tool == "goofys":
            # This client only accepts sequential writes. Probe once per group:
            # repeated invalid seeks can terminate the v0.24.0 mount process.
            if i:
                raise NotImplementedError("goofys v0.24.0 supports sequential writes only")
            try:
                a.patch("target-0", slots[0]*SMALL, patch)
            except OSError as exc:
                raise NotImplementedError(f"goofys random pwrite: {exc}") from exc
            return
        lane = i % workers
        with lanes[lane]:
            a.patch(f"target-{lane}", slots[i]*SMALL, patch)
    rows = timed(a, "B6", "functional", SMALL, attempts, overwrite, "random")
    for lane in range(workers):
        expected = bytearray(data)
        for i in range(lane, attempts, workers):
            if rows[i]["success"]:
                pos = slots[i]*SMALL
                expected[pos:pos+SMALL] = patch
        try:
            verify(a, f"target-{lane}", hashlib.sha256(expected).digest())
            verdict = "ok"
        except Exception as exc:
            verdict = f"failed: {exc}"
        if run:
            files[2].writerow(dict(tool=tool, run=run, concurrency=workers, lane=lane, verification=verdict))
    # Remove only this invocation's verified, uniquely named objects.
    if tool == "goofys":
        a.cold()
    remaining = keys(api, prefix)
    for start in range(0, len(remaining), 1000):
        batch = [{"Key": key} for key in remaining[start:start+1000]]
        response = api.delete_objects(Bucket=BUCKET, Delete={"Objects": batch})
        if response.get("Errors"):
            raise IOError(response["Errors"])
    api.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    for tool in ("s3fs", "goofys"):
        if not os.path.ismount(HOME / tool):
            sys.exit(f"mount first: {tool}")
    versions = [platform.platform(), sys.version, "endpoint=" + ENDPOINT, "bucket=" + BUCKET,
                "session=" + SESSION, "quick=" + str(args.quick), "boto3=" + boto3.__version__]
    for cmd in (["s3fs","--version"], ["goofys","--version"], ["fusermount3","--version"]):
        result = subprocess.run(cmd, capture_output=True, text=True)
        versions.append((result.stdout or result.stderr).strip())
    (args.out / "environment.txt").write_text("\n".join(versions)+"\n")
    data = random.Random(7).randbytes(MIB if args.quick else BIG)
    common = "tool workload run cache_state concurrency size_bytes dataset"
    with (args.out/"operations.csv").open("w", newline="") as f, (args.out/"runs.csv").open("w", newline="") as g, (args.out/"integrity.csv").open("w", newline="") as h:
        files = (csv_writer(f, common+" operation timestamp latency_ms success status error"),
                 csv_writer(g, common+" count successes duration_s ops_s mib_s cache_peak_sample_bytes s3_requests"),
                 csv_writer(h, "tool run concurrency lane verification"))
        tools = ["s3fs","goofys","api"]
        for run in range(2 if args.quick else 6):
            for workers in (1,4):
                for tool in tools[run%3:] + tools[:run%3]:
                    print(f"run={run} concurrency={workers} tool={tool}", flush=True)
                    try:
                        suite(tool, run, workers, files, data, args.quick)
                    finally:
                        f.flush()
                        g.flush()
                        h.flush()
    (args.out/"COMPLETE").touch()


if __name__ == "__main__":
    main()

