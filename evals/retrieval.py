"""Measure Knowledge Base search on evals/questions.json, using the real database.

A question counts as found when the top chunks contain every fact it needs.
Usage: python evals/retrieval.py
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app import db, gemini
from app.trace import Trace

# Each search ranks its best 8 chunks. A chunk scores 1 / (60 + rank) in each list it
# appears in, and the scores are added (reciprocal rank fusion).
HYBRID_SQL = """
with q as (
  select to_tsquery('english', coalesce(
    (select string_agg(quote_literal(w), ' | ') from unnest(tsvector_to_array(to_tsvector('english', %(text)s))) w), ''
  )) as words
),
by_vector as (
  select id, row_number() over (order by embedding operator(extensions.<=>) %(vector)s::extensions.vector) as rank
  from kb_chunks order by rank limit %(vector_n)s
),
by_text as (
  select id, row_number() over (order by ts_rank_cd(fts, words, 1) desc, id) as rank
  from kb_chunks, q where fts @@ words order by rank limit %(text_n)s
)
select c.id, c.title, c.content
from kb_chunks c
left join by_vector v using (id)
left join by_text t using (id)
where v.id is not null or t.id is not null
order by coalesce(1.0 / (60 + v.rank), 0) + coalesce(1.0 / (60 + t.rank), 0) desc, c.id
limit %(k)s
"""


def rank_chunks(text: str, vector: list[float], k: int, vector_n: int, text_n: int) -> list[dict]:
    return db.query(HYBRID_SQL, {"text": text, "vector": str(vector), "k": k, "vector_n": vector_n, "text_n": text_n})


questions = json.loads((ROOT / "evals" / "questions.json").read_text(encoding="utf8"))
trace = Trace()
vectors = gemini.embed(trace, "eval_queries", [q["q"] for q in questions], "RETRIEVAL_QUERY")
trace.save()

for name, vector_n, text_n in (("keyword", 0, 8), ("vector", 8, 0), ("hybrid", 8, 8)):
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(lambda qv: rank_chunks(qv[0]["q"], qv[1], 8, vector_n, text_n), zip(questions, vectors)))
    for k in (3, 4, 5, 6):
        texts = [[f"{c['title']}\n{c['content']}" for c in chunks[:k]] for chunks in found]
        missed = [q["q"] for q, t in zip(questions, texts) if not all(any(f in x for x in t) for f in q["need"])]
        tokens = sum(len(x) for t in texts for x in t) // 4 // len(questions)
        print(f"{name:8} top {k}: {len(questions) - len(missed)}/{len(questions)} found, ~{tokens} tokens", missed if len(missed) <= 6 else "")
db.pool.close()
