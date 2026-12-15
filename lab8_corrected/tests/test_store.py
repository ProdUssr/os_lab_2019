import errno
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fs"))
from store import LIMIT, Store


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "lab.db"
        self.s = Store(self.path)
        self.addCleanup(lambda: self.s.db.close())
        self.d = self.s.create(1, b"docs", "dir", 0o755)
        self.f = self.s.create(self.d, b"a", "file", 0o644)

    def error(self, code, fn, *args):
        with self.assertRaises(OSError) as caught:
            fn(*args)
        self.assertEqual(caught.exception.errno, code)

    def test_root(self):
        self.assertEqual(self.s.node(1)["kind"], "dir")

    def test_nested(self):
        self.assertEqual(self.s.lookup(self.s.lookup(1, b"docs"), b"a"), self.f)

    def test_list(self):
        self.assertEqual([n["name"] for n in self.s.children(self.d)], [b"a"])

    def test_duplicate(self):
        self.error(errno.EEXIST, self.s.create, self.d, b"a", "dir", 0o755)

    def test_missing(self):
        self.error(errno.ENOENT, self.s.lookup, 1, b"absent")

    def test_parent_type(self):
        self.error(errno.ENOTDIR, self.s.create, self.f, b"x", "file", 0o644)

    def test_binary(self):
        self.s.modify(self.f, 0, b"a\x00b")
        self.assertEqual(self.s.read(self.f, 0, 9), b"a\x00b")

    def test_overwrite(self):
        self.s.modify(self.f, 0, b"hello")
        self.s.modify(self.f, 1, b"XY")
        self.assertEqual(self.s.read(self.f, 0, 5), b"hXYlo")

    def test_hole(self):
        self.s.modify(self.f, 3, b"x")
        self.assertEqual(self.s.read(self.f, 0, 4), b"\0\0\0x")

    def test_eof(self):
        self.assertEqual(self.s.read(self.f, 99, 4), b"")

    def test_truncate(self):
        self.s.modify(self.f, 0, b"abc")
        self.s.modify(self.f, 1)
        self.s.modify(self.f, 3)
        self.assertEqual(self.s.read(self.f, 0, 3), b"a\0\0")
        self.s.modify(self.f, 0)
        self.assertEqual(self.s.node(self.f)["size"], 0)

    def test_bounds(self):
        self.s.modify(self.f, 0, b"a")
        self.error(errno.EOVERFLOW, self.s.read, self.f, LIMIT, 2)
        self.error(errno.EFBIG, self.s.modify, self.f, 2**63, b"x")
        self.error(errno.EINVAL, self.s.modify, self.f, -1, b"x")
        self.assertEqual(self.s.read(self.f, 0, LIMIT), b"a")

    def test_directory_read(self):
        self.error(errno.EISDIR, self.s.read, self.d, 0, 1)

    def test_nonempty(self):
        self.error(errno.ENOTEMPTY, self.s.remove, 1, b"docs", "dir")

    def test_remove(self):
        self.s.remove(self.d, b"a", "file")
        self.s.remove(1, b"docs", "dir")
        self.assertEqual(self.s.children(1), [])

    def test_reopen(self):
        self.s.modify(self.f, 0, b"persistent")
        self.s.db.close()
        self.s = Store(self.path)
        self.assertEqual(self.s.read(self.s.lookup(self.d, b"a"), 0, 64), b"persistent")
        self.assertEqual(self.s.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(list(self.s.db.execute("PRAGMA foreign_key_check")), [])


    def test_move_tree(self):
        self.s.rename(1, b"docs", 1, b"new", 0)
        self.assertEqual(self.s.lookup(self.s.lookup(1,b"new"),b"a"),self.f)
        self.error(errno.EINVAL,self.s.rename,1,b"new",self.d,b"loop",0)

    def test_rollback_between_blocks_and_size(self):
        self.s.modify(self.f, 0, b"before")
        self.s.db.execute("""CREATE TEMP TRIGGER simulate_error
            BEFORE UPDATE OF size ON nodes
            BEGIN SELECT RAISE(ABORT, 'metadata failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.modify(self.f, 0, b"x" * 8193)
        self.assertEqual(self.s.read(self.f, 0, 20), b"before")
        self.assertEqual(self.s.node(self.f)["size"], 6)
        self.assertEqual(self.s.db.execute("SELECT count(*) FROM file_data").fetchone()[0], 1)

    def test_replace_and_keep_open_reference(self):
        other = self.s.create(self.d, b"b", "file", 0o600)
        self.s.modify(other, 0, b"old")
        self.error(errno.EEXIST, self.s.rename, self.d, b"a", self.d, b"b", 1)
        self.assertEqual(self.s.rename(self.d, b"a", self.d, b"b", 0), other)
        self.assertEqual(self.s.lookup(self.d, b"b"), self.f)
        self.assertEqual(self.s.read(other, 0, 3), b"old")

    def test_block_edges_and_sparse_file(self):
        self.s.modify(self.f,4095,b"abc")
        self.s.modify(self.f,4096,b"Z")
        self.assertEqual(self.s.read(self.f,4094,4),b"\0aZc")
        self.s.modify(self.f,4096)
        self.s.modify(self.f,9*1024**2,b"!")
        self.assertEqual(self.s.read(self.f,4095,3),b"a\0\0")
        self.assertEqual(self.s.db.execute("SELECT count(*) FROM file_data").fetchone()[0],2)
