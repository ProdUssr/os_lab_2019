"""Block algorithms adapted from task1_sqlitefs/database.py. Caller owns the transaction."""
import sqlite3

CHUNK_SIZE = 4096


class Blocks:
    chunk_size = CHUNK_SIZE

    def read_blocks(self, conn, file_id, file_size, offset, size):
        end = min(offset + size, file_size)
        cs = self.chunk_size
        start_chunk = offset // cs
        end_chunk = (end - 1) // cs

        rows = conn.execute(
            """
            SELECT chunk_index, data
            FROM file_data
            WHERE file_id = ? AND chunk_index BETWEEN ? AND ?;
            """,
            (file_id, start_chunk, end_chunk),
        ).fetchall()
        chunks = {
            int(r["chunk_index"]): bytes(r["data"]) if r["data"] is not None else b""
            for r in rows
        }

        parts: List[bytes] = []
        for idx in range(start_chunk, end_chunk + 1):
            chunk_base = idx * cs
            c_start = max(0, offset - chunk_base)
            c_end = min(cs, end - chunk_base)
            needed = c_end - c_start

            blob = chunks.get(idx, b"")
            segment = blob[c_start:c_end]
            if len(segment) < needed:
                segment += b"\x00" * (needed - len(segment))
            parts.append(segment)

        return b"".join(parts)

    def write_blocks(self, conn, file_id, offset, payload):
        write_end = offset + len(payload)
        cs = self.chunk_size
        start_chunk = offset // cs
        end_chunk = (write_end - 1) // cs

        rows = conn.execute(
            """
            SELECT chunk_index, data
            FROM file_data
            WHERE file_id = ? AND chunk_index IN (?, ?);
            """,
            (file_id, start_chunk, end_chunk),
        ).fetchall()
        existing_chunks = {
            int(r["chunk_index"]): bytes(r["data"]) if r["data"] is not None else b""
            for r in rows
        }

        for idx in range(start_chunk, end_chunk + 1):
            chunk_base = idx * cs
            c_start = max(0, offset - chunk_base)
            c_end = min(cs, write_end - chunk_base)
            data_start = chunk_base + c_start - offset
            data_end = chunk_base + c_end - offset
            piece = payload[data_start:data_end]

            if c_start == 0 and c_end == cs:
                new_blob = piece
            else:
                buf = bytearray(existing_chunks.get(idx, b""))
                if len(buf) < c_end:
                    buf.extend(b"\x00" * (c_end - len(buf)))
                buf[c_start:c_end] = piece
                new_blob = bytes(buf)

            conn.execute(
                """
                INSERT INTO file_data (file_id, chunk_index, data)
                VALUES (?, ?, ?)
                ON CONFLICT(file_id, chunk_index)
                DO UPDATE SET data = excluded.data;
                """,
                (file_id, idx, sqlite3.Binary(new_blob)),
            )

    def truncate_blocks(self, conn, file_id, old_size, length):
        if length == 0:
            conn.execute(
                "DELETE FROM file_data WHERE file_id = ?;", (file_id,)
            )
        elif length < old_size:
            cs = self.chunk_size
            last_chunk = (length - 1) // cs
            keep = length - last_chunk * cs
            conn.execute(
                "DELETE FROM file_data WHERE file_id = ? AND chunk_index > ?;",
                (file_id, last_chunk),
            )
            if keep < cs:
                row = conn.execute(
                    """
                    SELECT data FROM file_data
                    WHERE file_id = ? AND chunk_index = ?;
                    """,
                    (file_id, last_chunk),
                ).fetchone()
                if row is not None and row["data"] is not None:
                    blob = bytes(row["data"])
                    if len(blob) > keep:
                        conn.execute(
                            """
                            UPDATE file_data
                            SET data = ?
                            WHERE file_id = ? AND chunk_index = ?;
                            """,
                            (sqlite3.Binary(blob[:keep]), file_id, last_chunk),
                        )
