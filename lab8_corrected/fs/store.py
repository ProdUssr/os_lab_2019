"""SQLite operations. Names and payloads are bytes, offsets are in bytes."""
import errno
import posixpath
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path

from database import Blocks

LIMIT = 2**63 - 1
SCHEMA = Path(__file__).resolve().parents[1] / "sql" / "schema.sql"
META = "id,parent_id,name,kind,mode,size,created_ns,mtime_ns,atime_ns"


def fail(code):
    raise OSError(code, errno.errorcode[code])


class Store(Blocks):
    def __init__(self, path, sync="FULL"):
        if sync not in ("FULL", "NORMAL"):
            raise ValueError(sync)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=" + sync)
        schema = SCHEMA.read_text(encoding="utf8")
        legacy = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='files'").fetchone()
        if legacy:
            self.migrate(schema)
        else:
            self.db.executescript(schema)
        now = time.time_ns()
        self.db.execute("""INSERT OR IGNORE INTO nodes VALUES
            (1,NULL,x'','dir',493,0,?,?,?)""", (now, now, now))
        # Orphans left by an unclean exit have no directory entry.
        self.db.execute("DELETE FROM nodes WHERE parent_id IS NULL AND id<>1")

    def migrate(self, schema):
        """Upgrade the original path-based database and keep all block identifiers."""
        self.db.executescript("BEGIN IMMEDIATE; ALTER TABLE file_data RENAME TO old_blocks;" + schema)
        try:
            ids = {}
            for row in self.db.execute("SELECT * FROM files ORDER BY length(path)"):
                path = row["path"]
                parent = None if path == "/" else ids[posixpath.dirname(path)]
                if path == "/" and row["id"] != 1:
                    raise ValueError("expected root inode 1")
                kind = "dir" if stat.S_ISDIR(row["mode"]) else "file"
                self.db.execute("INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?,?)",
                                (row["id"], parent, posixpath.basename(path).encode(), kind,
                                 row["mode"] & 0o7777, row["size"],
                                 *(int(row[key]*1e9) for key in ("ctime","mtime","atime"))))
                ids[path] = row["id"]
            self.db.execute("INSERT INTO file_data SELECT file_id,chunk_index,data FROM old_blocks")
            self.db.execute("DROP TABLE old_blocks")
            self.db.execute("DROP TABLE files")
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def node(self, ino, kind=None):
        row = self.db.execute(f"SELECT {META} FROM nodes WHERE id=?", (ino,)).fetchone()
        if row is None:
            fail(errno.ENOENT)
        if kind and row["kind"] != kind:
            fail(errno.ENOTDIR if kind == "dir" else errno.EISDIR)
        return row

    def lookup(self, parent, name):
        directory = self.node(parent, "dir")
        if name == b".":
            return parent
        if name == b"..":
            return directory["parent_id"] or 1
        row = self.db.execute("SELECT id FROM nodes WHERE parent_id=? AND name=?",
                              (parent, name)).fetchone()
        if not row:
            fail(errno.ENOENT)
        return row[0]

    def children(self, parent):
        self.node(parent, "dir")
        return self.db.execute("SELECT id,name FROM nodes WHERE parent_id=? ORDER BY id",
                               (parent,)).fetchall()

    def create(self, parent, name, kind, mode):
        if not name or name in (b".", b"..") or b"/" in name or b"\0" in name:
            fail(errno.EINVAL)
        now = time.time_ns()
        with self.transaction():
            self.node(parent, "dir")
            try:
                cur = self.db.execute("""INSERT INTO nodes
                    (parent_id,name,kind,mode,size,created_ns,mtime_ns,atime_ns)
                    VALUES (?,?,?,?,0,?,?,?)""",
                    (parent, name, kind, mode & 0o7777, 
                     now, now, now))
            except sqlite3.IntegrityError as exc:
                if exc.sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE":
                    fail(errno.EEXIST)
                raise
            self.db.execute("UPDATE nodes SET mtime_ns=? WHERE id=?", (now, parent))
            return cur.lastrowid

    def remove(self, parent, name, kind, retain=False):
        with self.transaction():
            ino = self.lookup(parent, name)
            if ino == 1 or name in (b".", b".."):
                fail(errno.EINVAL)
            self.node(ino, kind)
            if kind == "dir" and self.children(ino):
                fail(errno.ENOTEMPTY)
            if retain:
                self.db.execute("UPDATE nodes SET parent_id=NULL WHERE id=?", (ino,))
            else:
                self.db.execute("DELETE FROM nodes WHERE id=?", (ino,))
            self.db.execute("UPDATE nodes SET mtime_ns=? WHERE id=?", (time.time_ns(), parent))

    def read(self, ino, offset, size):
        node = self.node(ino, "file")
        if min(size, offset) < 0:
            fail(errno.EINVAL)
        if offset > LIMIT or size > LIMIT - offset:
            fail(errno.EOVERFLOW)
        if offset >= node["size"]:
            return b""
        return self.read_blocks(self.db, ino, node["size"], offset, size)

    def modify(self, ino, offset, data=None):
        if offset < 0:
            fail(errno.EINVAL)
        if offset > LIMIT or (data is not None and len(data) > LIMIT - offset):
            fail(errno.EFBIG)
        with self.transaction():
            old = self.node(ino, "file")["size"]
            if data is None:
                self.truncate_blocks(self.db, ino, old, offset)
                size = offset
            elif data:
                self.write_blocks(self.db, ino, offset, data)
                size = max(old, offset + len(data))
            else:
                return 0
            self.db.execute("UPDATE nodes SET size=?,mtime_ns=? WHERE id=?",
                            (size, time.time_ns(), ino))
        return len(data) if data is not None else 0

    def rename(self, parent, name, dest, new_name, flags):
        if flags & ~1:
            fail(errno.EINVAL)
        with self.transaction():
            ino = self.lookup(parent, name)
            source = self.node(ino)
            cursor = dest
            while cursor:
                if cursor == ino:
                    fail(errno.EINVAL)
                cursor = self.node(cursor, "dir")["parent_id"]
            target = self.db.execute("SELECT id FROM nodes WHERE parent_id=? AND name=?",
                                     (dest, new_name)).fetchone()
            if target:
                if flags & 1:
                    fail(errno.EEXIST)
                if target[0] == ino:
                    return None
                self.node(target[0], source["kind"])
                if source["kind"] == "dir" and self.children(target[0]):
                    fail(errno.ENOTEMPTY)
                self.db.execute("UPDATE nodes SET parent_id=NULL WHERE id=?", (target[0],))
            self.db.execute("UPDATE nodes SET parent_id=?,name=? WHERE id=?", (dest,new_name,ino))
            self.db.execute("UPDATE nodes SET mtime_ns=? WHERE id IN (?,?)",
                            (time.time_ns(),parent,dest))
            return target[0] if target else None
