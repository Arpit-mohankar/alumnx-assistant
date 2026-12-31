"""Ask the assistant every question in answers.json and check the replies against the Knowledge Base facts.

Run from the repo root:  .venv/bin/python evals/answers.py [id ...]
Nothing is written to the database, so the dashboard numbers stay clean. The key allows 30 requests
a minute, so the full set takes about five minutes.
"""
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import agent, gemini  # noqa: E402
from app.trace import Trace  # noqa: E402

RESULTS = ROOT / "evals" / "results" / "answers.json"
GAP = 60 / 26  # stay under the limit and leave room for the live site
_lock, _next = threading.Lock(), [0.0]
_call = gemini._with_retry


def paced(call, step):
    with _lock:
        start = max(time.time(), _next[0])
        _next[0] = start + GAP
    time.sleep(max(0, start - time.time()))
    begun = time.time()
    try:
        return _call(call, step)
    finally:
        step.detail["waited"] = begun - start


gemini._with_retry = paced


def ask(case: dict) -> dict:
    trace, messages, reply = Trace(), [], None
    try:
        for text in case["ask"]:
            messages.append({"role": "user", "content": text, "jobs": None})
            *_, reply = agent.run(trace, messages, None)
            messages.append({"role": "assistant", "content": reply.text, "jobs": reply.jobs})
    except Exception as e:
        return {**case, "problems": [f"failed: {type(e).__name__}"], "reply": "", "cost": sum(s.cost for s in trace.steps)}
    # Markdown marks, non-breaking spaces and dashes should not decide a check.
    plain = re.sub(r"[*_]| \[\d+\]", "", reply.text).replace("\u202f", " ").replace("\u00a0", " ").replace("’", "'").replace(":00", "")
    found = lambda pattern: re.search(pattern, plain, re.I | re.S)
    problems = [f"missing: {p}" for p in case.get("need", []) if not found(p)]
    problems += [f"should not say: {p}" for p in [*case.get("avoid", []), r"job cards? shown:"] if found(p)]
    if case["kind"] in ("fact", "across", "false claim") and not reply.citations:
        problems.append("no source given")
    if "tool" in case and case["tool"] not in {s.name for s in trace.steps}:
        problems.append(f"did not use {case['tool']}")
    if "jobs_in" in case:
        for job in reply.jobs:
            places = " ".join(job["locations"]).lower()
            if places and not any(p in places for p in case["jobs_in"]):
                problems.append(f"wrong place: {job['title']} ({places})")
    return {
        **case, "problems": problems, "reply": reply.text, "sources": [c["id"] for c in reply.citations],
        "jobs": [f"{j['title']} | {j['company']} | {', '.join(j['locations'])}" for j in reply.jobs],
        "steps": [s.name for s in trace.steps], "cost": sum(s.cost for s in trace.steps),
    }


if __name__ == "__main__":
    cases = json.loads((ROOT / "evals" / "answers.json").read_text("utf8"))
    chosen = [c for c in cases if not sys.argv[1:] or c["id"] in sys.argv[1:]]
    with ThreadPoolExecutor(5) as pool:
        done = list(pool.map(ask, chosen))
    saved = {r["id"]: r for r in json.loads(RESULTS.read_text("utf8"))} if RESULTS.exists() and sys.argv[1:] else {}
    saved.update({r["id"]: r for r in done})
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps([saved[c["id"]] for c in cases if c["id"] in saved], ensure_ascii=False, indent=1), "utf8")
    for r in done:
        print(f"\n[{'ok' if not r['problems'] else 'CHECK'}] {r['id']}: {' / '.join(r['ask'])}\n{r['reply']}")
        for line in [f"  job: {j}" for j in r.get("jobs", [])] + [f"  !! {p}" for p in r["problems"]]:
            print(line)
    print(f"\n{sum(not r['problems'] for r in done)} of {len(done)} passed every check. Cost ${sum(r['cost'] for r in done):.4f}")
