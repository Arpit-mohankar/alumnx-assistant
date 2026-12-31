"""Read-only client for the Alumnx Jobs portal."""
import asyncio
import logging
import re
import time
from dataclasses import dataclass, field, replace

from mcp import Client

from .config import MCP_URL
from .trace import Trace

# The portal also offers post_job, which creates a real listing. It must never be called.
ALLOWED_TOOLS = {"search_jobs_by_keyword", "search_jobs_by_resume"}
JOB_URL = re.compile(r"https://alumnx\.com/jobs/([\w-]+)")
SENIOR_TITLE = re.compile(r"\b(senior|sr|lead|principal|staff|head|director|manager|architect|founding)\b", re.I)

# These libraries log request URLs, and the MCP URL is a secret.
for name in ("httpx", "httpx2", "mcp"):
    logging.getLogger(name).setLevel(logging.WARNING)


class JobsUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Job:
    id: str
    title: str
    url: str
    company: str = ""
    mode: str = ""
    experience: str = ""
    locations: tuple[str, ...] = ()
    skills: tuple[str, ...] = field(default=())

    @property
    def years(self) -> tuple[float, float | None] | None:
        """Minimum and maximum years asked for, or None if the job does not say."""
        if "fresher" in self.experience.lower():
            # The portal marks some senior jobs "Fresher", probably when no experience was entered.
            return None if SENIOR_TITLE.search(self.title) else (0, 0)
        numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", self.experience)]
        if not numbers:
            return None
        return numbers[0], numbers[1] if len(numbers) > 1 else None

    def merge(self, other: "Job") -> "Job":
        """The two searches return different fields, so fill the gaps from the other one."""
        gaps = {k: getattr(other, k) for k in ("company", "mode", "experience", "locations", "skills") if not getattr(self, k)}
        return replace(self, **gaps)


def parse_jobs(text: str) -> list[Job]:
    """The portal replies with a numbered text list. Turn it into Job objects."""
    jobs = []
    for block in re.split(r"\n(?=\d+\. \*\*)", "\n" + text):
        head = re.search(r"\d+\. \*\*(.+?)\*\*(?: at (.+))?", block)
        link = JOB_URL.search(block)
        if not head or not link:
            continue
        fields: dict[str, list[str]] = {}
        current = None
        # Locations are separated by " | " too, so a part without a label belongs to the last label.
        for part in re.split(r" \| |\n", block[head.end() :]):
            label = re.match(r"\s*(Mode|Location|Experience|Skills): *(.*)", part)
            if label:
                current = label[1]
                fields[current] = [label[2].strip()]
            elif current and part.strip() and not part.strip().startswith("Apply:"):
                fields[current].append(part.strip())
        jobs.append(
            Job(
                id=link[1],
                title=head[1].strip(),
                url=link[0],
                company=(head[2] or "").strip(),
                mode=" ".join(fields.get("Mode", [])),
                experience=" ".join(fields.get("Experience", [])),
                locations=tuple(x for x in fields.get("Location", []) if x),
                skills=tuple(s.strip() for s in ", ".join(fields.get("Skills", [])).split(",") if s.strip()),
            )
        )
    return jobs


async def _call_all(calls: list[tuple[str, dict]]) -> list[str]:
    async with Client(MCP_URL, read_timeout_seconds=15) as client:
        results = await asyncio.gather(*(client.call_tool(name, args) for name, args in calls), return_exceptions=True)
    # One failed search should not lose the others.
    worked = [r for r in results if not isinstance(r, BaseException) and not getattr(r, "is_error", False)]
    if not worked:
        raise JobsUnavailable("The jobs portal returned an error")
    return ["\n".join(getattr(c, "text", "") for c in r.content) for r in worked]


def search(trace: Trace, calls: list[tuple[str, dict]]) -> list[Job]:
    """Run several searches at once and return each job once, in the order found."""
    for name, _ in calls:
        if name not in ALLOWED_TOOLS:
            raise ValueError(f"Tool not allowed: {name}")
    with trace.step("jobs_portal") as step:
        step.detail = {"searches": [args.get("keyword", "resume profile") for _, args in calls]}
        for attempt in (1, 2):
            try:
                texts = asyncio.run(asyncio.wait_for(_call_all(calls), timeout=20))
                break
            except Exception:
                if attempt == 2:
                    # "from None" keeps the secret URL out of any error log.
                    raise JobsUnavailable("The jobs portal did not respond") from None
                step.detail["retries"] = 1
                time.sleep(1)
        found: dict[str, Job] = {}
        for job in (j for text in texts for j in parse_jobs(text)):
            found[job.id] = found[job.id].merge(job) if job.id in found else job
        step.detail["found"] = len(found)
        return list(found.values())
