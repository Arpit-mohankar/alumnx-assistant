"""Turn the Alumnx overview .docx into backend/kb/chunks.json.

Usage: python backend/scripts/build_chunks.py path/to/overview.docx
"""
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.chunking import build_chunks

chunks = [{"id": c.id, "title": c.title, "content": c.text} for c in build_chunks(sys.argv[1])]
(BACKEND / "kb" / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf8")
print(f"Wrote {len(chunks)} chunks")
