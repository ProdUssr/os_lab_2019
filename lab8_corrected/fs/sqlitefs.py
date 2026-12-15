"""Linux entry point. One Trio event loop; SQL callbacks do not yield mid-transaction."""
import argparse
import errno
import fcntl
import functools
import os
from pathlib import Path
import sqlite3
import stat
from collections import Counter

import pyfuse3 as fuse
import trio
from store import Store


def handler(fn):
    @functools.wraps(fn)
    async def dispatch(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except OSError as exc:
            raise fuse.FUSEError(exc.errno) from exc
        except sqlite3.Error as exc:
            primary = getattr(exc, "sqlite_errorcode", 0) & 255
            code = {sqlite3.SQLITE_FULL: errno.ENOSPC, sqlite3.SQLITE_BUSY: errno.EBUSY}
            raise fuse.FUSEError(code.get(primary, errno.EIO)) from exc
    return dispatch


class Filesystem(fuse.Operations):
    enable_writeback_cache = False

    def __init__(self, store):
        super().__init__()
        self.s = store
        self.opens = Counter()
        self.lookups = Counter()

    def attr(self, ino):
        n = self.s.node(ino)
        a = fuse.EntryAttributes()
        directory = n["kind"] == "dir"
        a.st_ino = ino
        a.st_mode = (stat.S_IFDIR if directory else stat.S_IFREG) | n["mode"]
        a.st_uid, a.st_gid = os.getuid(), os.getgid()
        a.st_nlink = 2 if directory else 1
        if ino != 1 and n["parent_id"] is None:
            a.st_nlink = 0
        a.st_size = n["size"]
        a.st_blksize, a.st_blocks = 4096, (n["size"] + 511) // 512
        a.st_atime_ns, a.st_mtime_ns = n["atime_ns"], n["mtime_ns"]
        a.st_ctime_ns = n["mtime_ns"]
        a.entry_timeout = a.attr_timeout = 0
        a.generation = 0
        return a

    def entry(self, ino):
        attr = self.attr(ino)
        self.lookups[ino] += 1
        return attr

    def collect(self, ino):
        if ino != 1 and not self.opens[ino] and not self.lookups[ino]:
            self.s.db.execute("DELETE FROM nodes WHERE id=? AND parent_id IS NULL", (ino,))

    @handler
    def forget(self, inode_list):
        for ino, count in inode_list:
            self.lookups[ino] -= count
            if self.lookups[ino] <= 0:
                del self.lookups[ino]
            self.collect(ino)

    @handler
    def getattr(self, inode, ctx=None):
        return self.attr(inode)

    @handler
    def lookup(self, parent_inode, name, ctx=None):
        return self.entry(self.s.lookup(parent_inode, name))

    @handler
    def mkdir(self, parent_inode, name, mode, ctx):
        return self.entry(self.s.create(parent_inode, name, "dir", mode))

    def handle(self, ino):
        self.opens[ino] += 1
        info = fuse.FileInfo(fh=ino)
        info.direct_io = True
        return info

    @handler
    def create(self, parent_inode, name, mode, flags, ctx):
        ino = self.s.create(parent_inode, name, "file", mode)
        return self.handle(ino), self.entry(ino)

    @handler
    def open(self, inode, flags, ctx):
        self.s.node(inode, "file")
        if flags & os.O_TRUNC:
            self.s.modify(inode, 0)
        return self.handle(inode)

    @handler
    def opendir(self, inode, ctx):
        self.s.node(inode, "dir")
        self.opens[inode] += 1
        return inode

    @handler
    def readdir(self, fh, start_id, token):
        # Stable resume cookies even if earlier entries disappear.
        entries = [(1, b".", fh), (2, b"..", self.s.lookup(fh, b".."))]
        entries.extend((ino + 2, name, ino) for ino, name in self.s.children(fh))
        for cookie, name, ino in entries:
            if cookie <= start_id:
                continue
            if not fuse.readdir_reply(token, name, self.attr(ino), cookie):
                break
            if name not in (b".", b".."):
                self.lookups[ino] += 1

    @handler
    def release(self, fh):
        self.opens[fh] -= 1
        if self.opens[fh] <= 0:
            del self.opens[fh]
        self.collect(fh)

    releasedir = release

    @handler
    def read(self, fh, off, size):
        return self.s.read(fh, off, size)

    @handler
    def write(self, fh, off, buf):
        return self.s.modify(fh, off, bytes(buf))

    @handler
    def setattr(self, inode, attr, fields, fh, ctx):
        if fields.update_uid or fields.update_gid:
            raise OSError(errno.EPERM, "single owner")
        if fields.update_size:
            self.s.modify(inode, attr.st_size)
        changes = []
        values = []
        for enabled, column, value in (
            (fields.update_mode, "mode", attr.st_mode & 0o7777),
            (fields.update_atime, "atime_ns", attr.st_atime_ns),
            (fields.update_mtime, "mtime_ns", attr.st_mtime_ns),
        ):
            if enabled:
                changes.append(column + "=?")
                values.append(value)
        if changes:
            self.s.db.execute("UPDATE nodes SET " + ",".join(changes) + " WHERE id=?",
                              [*values, inode])
        return self.attr(inode)

    @handler
    def rename(self, parent_inode_old, name_old, parent_inode_new, name_new, flags, ctx):
        replaced = self.s.rename(parent_inode_old, name_old, parent_inode_new, name_new, flags)
        if replaced:
            self.collect(replaced)

    @handler
    def unlink(self, parent_inode, name, ctx):
        ino = self.s.lookup(parent_inode, name)
        self.s.remove(parent_inode, name, "file", retain=True)
        self.collect(ino)

    @handler
    def rmdir(self, parent_inode, name, ctx):
        ino = self.s.lookup(parent_inode, name)
        self.s.remove(parent_inode, name, "dir", retain=True)
        self.collect(ino)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mount", type=Path)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--sync", choices=["FULL", "NORMAL"], default="FULL")
    parser.add_argument("-f", action="store_true", help="foreground (default)")
    parser.add_argument("-s", action="store_true", help="single event loop (default)")
    args = parser.parse_args()
    mount, db = args.mount.resolve(), args.db.resolve()
    if db.is_relative_to(mount) or not mount.is_dir() or any(mount.iterdir()):
        parser.error("use an empty mount directory and a database outside it")
    db.parent.mkdir(parents=True, exist_ok=True)
    with open(str(db) + ".lock", "a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        store = Store(db, args.sync)
        try:
            fuse.init(Filesystem(store), str(mount), fuse.default_options | {"fsname=sqlitefs", "default_permissions"})
            try:
                trio.run(fuse.main)
            finally:
                fuse.close()
        finally:
            store.db.close()


if __name__ == "__main__":
    main()

