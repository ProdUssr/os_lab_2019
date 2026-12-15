CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER REFERENCES nodes(id),
    name BLOB NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('dir','file')),
    mode INTEGER NOT NULL,
    size INTEGER NOT NULL CHECK(size BETWEEN 0 AND 9223372036854775807),
    created_ns INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    atime_ns INTEGER NOT NULL,
    UNIQUE(parent_id, name),
    CHECK (kind='file' OR size=0)
);
CREATE TABLE IF NOT EXISTS file_data (
    file_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK(chunk_index >= 0),
    data BLOB NOT NULL CHECK(typeof(data)='blob' AND length(data)<=4096),
    PRIMARY KEY(file_id, chunk_index)
) WITHOUT ROWID;
