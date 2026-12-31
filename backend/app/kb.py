"""Knowledge Base search by meaning, using pgvector.

evals/retrieval.py compares this with keyword and hybrid search. Vector search alone
found the right chunk most often, so it is the only one used here.
"""
from . import db, gemini
from .trace import Trace

TOP_K = 8


def search(trace: Trace, text: str) -> list[dict]:
    [vector] = gemini.embed(trace, "embed_query", [text], "RETRIEVAL_QUERY")
    with trace.step("search_kb") as step:
        chunks = db.query(
            """select id, title, content from kb_chunks
               order by embedding operator(extensions.<=>) %s::extensions.vector limit %s""",
            (str(vector), TOP_K),
        )
        step.detail = {"query": text, "chunks": [c["id"] for c in chunks]}
        return chunks
