"""The agent: one model, three tools, and a check on every reply."""
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from google.genai import types

from . import gemini, kb, matching
from .jobs_mcp import JobsUnavailable
from .resume import Profile
from .trace import Trace

PROMPT = (Path(__file__).resolve().parents[1] / "prompts" / "system.md").read_text(encoding="utf8")
IST = timezone(timedelta(hours=5, minutes=30))
MAX_TOOL_ROUNDS = 3
HISTORY_MESSAGES = 10
JOB_NOTE = re.compile(r"\s*\(Job cards? shown:.*", re.S)  # our own note in the history, which the model sometimes copies
CITATION = re.compile(r"\s*\[(kb-\d+(?:\s*[,;]\s*kb-\d+)*)\]")


def _tool(name: str, description: str, properties: dict, required: list[str]) -> types.FunctionDeclaration:
    schema = {"type": "object", "properties": properties, "required": required}
    return types.FunctionDeclaration(name=name, description=description, parameters_json_schema=schema)


LOCATION = {"type": "string", "description": "City or country, only if the user asked for one"}
TOOLS = [
    types.Tool(
        function_declarations=[
            _tool(
                "search_kb",
                "Search the Alumnx Knowledge Base: company, founder, programs, fees, dates, curriculum, career advice, "
                "projects, success stories and the FDE Talent Hunt.",
                {"query": {"type": "string", "description": "The user's full question, rewritten to make sense without the chat. Keep words such as when, how much or who. Leave out the name Alumnx: every section is about it, so it only blurs the search."}},
                ["query"],
            ),
            _tool(
                "search_jobs",
                "Search the Alumnx Jobs portal by role or skill.",
                {"keywords": {"type": "string", "description": "A role or skill, 1 to 3 words"}, "location": LOCATION},
                ["keywords"],
            ),
            _tool("recommend_jobs", "Find jobs that match the user's uploaded resume.", {"location": LOCATION}, []),
        ]
    )
]
STATUS = {
    "search_kb": "Checking the Knowledge Base…",
    "search_jobs": "Searching Alumnx Jobs…",
    "recommend_jobs": "Matching jobs to your resume…",
}


@dataclass
class Reply:
    text: str
    citations: list[dict] = field(default_factory=list)
    jobs: list[dict] = field(default_factory=list)


def number_citations(text: str, chunks: dict[str, dict]) -> tuple[str, list[dict]]:
    """Turn [kb-07] into [1] and list its source. Citations we did not retrieve are dropped."""
    order: list[str] = []

    def replace(match: re.Match) -> str:
        ids = [i for i in re.findall(r"kb-\d+", match[1]) if i in chunks]
        for i in ids:
            if i not in order:
                order.append(i)
        return "".join(f" [{order.index(i) + 1}]" for i in dict.fromkeys(ids))

    text = CITATION.sub(replace, text).strip()
    return text, [{"number": n, "id": i, "title": chunks[i]["title"]} for n, i in enumerate(order, 1)]


def _history(messages: list[dict]) -> list[types.Content]:
    contents = []
    for m in messages[-HISTORY_MESSAGES:]:
        text = re.sub(r" \[\d+\]", "", m["content"])[:1500]
        if m["jobs"]:
            shown = "; ".join(
                f"{j['title']} at {j['company'] or 'company not stated'} (missing: {', '.join(j['missing_skills']) or 'none noted'})"
                for j in m["jobs"]
            )
            text += f"\n(Job cards shown: {shown})"
        contents.append(types.Content(role="model" if m["role"] == "assistant" else "user", parts=[types.Part(text=text)]))
    return contents


def _run_tool(trace: Trace, name: str, args: dict, profile: Profile | None, chunks: dict, reply: Reply) -> dict:
    if name == "search_kb":
        found = kb.search(trace, str(args.get("query", ""))[:300])
        chunks.update({c["id"]: c for c in found})
        return {"excerpts": [{"id": c["id"], "section": c["title"], "text": c["content"]} for c in found]}
    if name == "recommend_jobs" and not profile:
        return {"error": "No resume uploaded. Ask the user to attach a PDF or Word file with the paperclip button."}
    location = str(args.get("location") or "")[:60]
    try:
        if name == "recommend_jobs":
            jobs = matching.recommend(trace, profile, location)
        elif name == "search_jobs":
            jobs = matching.search_by_keyword(trace, str(args.get("keywords", ""))[:60], location, profile)
        else:
            return {"error": "Unknown tool"}
    except JobsUnavailable:
        return {"error": "The jobs portal is not responding. Tell the user and suggest trying again soon."}
    known = {j["id"] for j in reply.jobs}
    reply.jobs = (reply.jobs + [j for j in jobs if j["id"] not in known])[: matching.MAX_SHOWN]
    facts = ("title", "company", "locations", "experience", "reason", "missing_skills")
    return {"jobs": [{k: j[k] for k in facts} for j in jobs]} if jobs else {"jobs": [], "note": "No suitable jobs found"}


def run(trace: Trace, messages: list[dict], profile: Profile | None) -> Iterator[str | Reply]:
    """Yield short status texts while working, then one Reply. The last message is the user's."""
    system = PROMPT.format(
        today=f"{datetime.now(IST):%A, %d %B %Y}",
        resume=f"{profile.summary} {profile.years_experience:g} years experience." if profile else "None uploaded yet.",
    )
    contents = _history(messages)
    chunks: dict[str, dict] = {}
    reply = Reply("")

    for turn in range(MAX_TOOL_ROUNDS + 1):
        # On the last turn tools are off, so the model has to answer.
        mode = "NONE" if turn == MAX_TOOL_ROUNDS else "AUTO"
        response = gemini.generate(
            trace,
            "agent_decide" if turn == 0 else "agent_answer",
            contents,
            system_instruction=system,
            tools=TOOLS,
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode=mode)),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.2,
            max_output_tokens=1500,
        )
        calls = response.function_calls or []
        if not calls:
            break
        contents.append(response.candidates[0].content)
        results = []
        for call in calls[:3]:
            yield STATUS.get(call.name, "Working on it…")
            result = _run_tool(trace, call.name, call.args or {}, profile, chunks, reply)
            results.append(types.Part(function_response=types.FunctionResponse(id=call.id, name=call.name, response=result)))
        for call in calls[3:]:
            results.append(types.Part(function_response=types.FunctionResponse(id=call.id, name=call.name, response={"error": "Too many tool calls"})))
        contents.append(types.Content(role="user", parts=results))

    with trace.step("check_reply") as step:
        raw = JOB_NOTE.sub("", response.text or "")
        reply.text, reply.citations = number_citations(raw, chunks)
        cited = set(re.findall(r"kb-\d+", raw))
        step.detail = {"citations_kept": len(reply.citations), "citations_dropped": len(cited - chunks.keys())}
        if not reply.text:
            reply.text = "Sorry, I couldn't put an answer together. Please try asking that in a different way."
    yield reply


def resume_reply(trace: Trace, profile: Profile) -> Iterator[str | Reply]:
    """After an upload the next step is always the same, so no model call is spent on deciding it."""
    yield STATUS["recommend_jobs"]
    years = "less than a year" if profile.years_experience < 1 else f"{profile.years_experience:g} years"
    intro = f"Thanks, I've read your resume: *{profile.current_title}*, {years} of experience, strongest in {', '.join(profile.skills[:4])}."
    try:
        jobs = matching.recommend(trace, profile)
    except JobsUnavailable:
        yield Reply(f"{intro}\n\nThe jobs portal isn't responding right now. Ask me for matching jobs again in a few minutes.")
        return
    if not jobs:
        yield Reply(f"{intro}\n\nI didn't find a good match on Alumnx Jobs today. Tell me a role or city and I'll search again.")
        return
    yield Reply(f"{intro}\n\nThese {len(jobs)} jobs fit you best. Want to know which skills to highlight for them?", jobs=jobs)
