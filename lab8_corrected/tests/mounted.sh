#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
mnt=$work/mount
mkdir "$mnt"
pid=
stop() {
    if mountpoint -q "$mnt"; then fusermount3 -u "$mnt"; fi
    if [[ -n "$pid" ]]; then wait "$pid"; pid=; fi
}
trap 'stop; if ! mountpoint -q "$mnt"; then rm -rf -- "$work"; fi' EXIT
start() {
    python "$root/fs/sqlitefs.py" --db "$work/lab.db" "$mnt" -f -s &
    pid=$!
    for ((i=0;i<100;i++)); do
        if mountpoint -q "$mnt"; then return; fi
        kill -0 "$pid" || return 1
        sleep .1
    done
    kill "$pid"
    return 1
}
start
python - "$mnt" <<'PY'
import errno, os, sys
from pathlib import Path
root = Path(sys.argv[1])
d = root / "docs"
d.mkdir()
p = d / "test"
with p.open("w+b", buffering=0) as f:
    f.write(b"abc")
    os.pwrite(f.fileno(), b"Z", 5)
    assert os.pread(f.fileno(), 10, 0) == b"abc\0\0Z"
    assert os.pread(f.fileno(), 10, 6) == b""
assert list(d.iterdir()) == [p]
renamed = d / "renamed"
p.rename(renamed)
assert renamed.read_bytes() == b"abc\0\0Z"
renamed.rename(p)
try:
    d.rmdir()
except OSError as e:
    assert e.errno == errno.ENOTEMPTY
else:
    raise AssertionError("nonempty directory removed")
p.write_bytes(b"Q")
assert p.stat().st_size == 1
with p.open("rb") as f:
    p.unlink()
    assert f.read() == b"Q"
d.rmdir()
(root / "persist").write_bytes(b"survives\0restart")
PY
stop
start
python - "$mnt" <<'PY'
import sys
from pathlib import Path
assert (Path(sys.argv[1]) / "persist").read_bytes() == b"survives\0restart"
PY
echo "OK: kernel calls and remount with same database"

