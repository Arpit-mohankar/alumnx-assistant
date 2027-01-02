"""Create the tables if they are missing, then load and embed the Knowledge Base.

Safe to run again: it replaces only the Knowledge Base chunks.
Usage: python backend/scripts/setup_db.py
"""
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app import db, gemini
from app.trace import Trace

if not db.one("select to_regclass('public.kb_chunks') as t")["t"]:
    migrations = sorted((BACKEND.parent / "supabase" / "migrations").glob("*.sql"))
    with db.pool.connection() as conn, conn.transaction():
        conn.execute("create schema if not exists extensions")  # Supabase already has it, plain Postgres does not
        for migration in migrations:
            conn.execute(migration.read_text(encoding="utf8"))
    print("Created tables")

chunks = json.loads((BACKEND / "kb" / "chunks.json").read_text(encoding="utf8"))
trace = Trace()
vectors = gemini.embed(trace, "embed_kb", [f"{c['title']}\n{c['content']}" for c in chunks], "RETRIEVAL_DOCUMENT")
with db.pool.connection() as conn, conn.transaction():
    conn.execute("delete from kb_chunks")
    for c, v in zip(chunks, vectors, strict=True):
        conn.execute(
            "insert into kb_chunks (id, title, content, embedding) values (%s, %s, %s, %s::extensions.vector)",
            (c["id"], c["title"], c["content"], str(v)),
        )
trace.save()
db.pool.close()
print(f"Loaded {len(chunks)} chunks")
