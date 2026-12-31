from types import SimpleNamespace

import pytest

from app import jobs_mcp, matching
from app.jobs_mcp import Job, parse_jobs
from app.trace import Trace
from conftest import text_part

RESUME_STYLE = """Here are jobs matching your resume's skills and experience:

1. **Forward Deployed Software Engineer** at Heizen
   Experience: 0-4 yrs | Location: Hyderabad, India | India | Skills: Python, SQL
   Apply: https://alumnx.com/jobs/65625666
"""
KEYWORD_STYLE = """Here are jobs matching "AI Engineer":

1. **AI Architect / AI Lead (Agentic AI & GenAI)**
   Mode: hybrid | Location: Bengaluru, India | Experience: 12+ yrs
   Apply: https://alumnx.com/jobs/19156a00

2. **Forward Deployed Software Engineer**
   Mode: office | Location: Hyderabad, India | India | Experience: 0-4 yrs
   Apply: https://alumnx.com/jobs/65625666
"""


def test_parses_both_portal_formats():
    [job] = parse_jobs(RESUME_STYLE)
    assert (job.company, job.locations, job.skills, job.years) == ("Heizen", ("Hyderabad, India", "India"), ("Python", "SQL"), (0, 4))
    first, second = parse_jobs(KEYWORD_STYLE)
    assert (first.mode, first.years, first.url) == ("hybrid", (12, None), "https://alumnx.com/jobs/19156a00")
    assert second.locations == ("Hyderabad, India", "India")
    assert parse_jobs("No jobs found.") == []


def test_post_job_is_blocked_before_any_request(monkeypatch):
    monkeypatch.setattr(jobs_mcp, "_call_all", lambda calls: pytest.fail("a request was made"))
    with pytest.raises(ValueError, match="not allowed"):
        jobs_mcp.search(Trace(), [("post_job", {})])


def test_duplicates_are_merged(monkeypatch):
    async def fake(calls):
        return [RESUME_STYLE, KEYWORD_STYLE]
    monkeypatch.setattr(jobs_mcp, "_call_all", fake)
    jobs = jobs_mcp.search(Trace(), [("search_jobs_by_resume", {"resumeText": "x"})])
    assert [j.id for j in jobs] == ["65625666", "19156a00"]
    assert jobs[0].mode == "office" and jobs[0].skills == ("Python", "SQL")


def test_one_failed_search_keeps_the_others(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return False
        async def call_tool(self, name, args):
            if args["keyword"] == "bad":
                raise TimeoutError
            return SimpleNamespace(is_error=False, content=[SimpleNamespace(text=KEYWORD_STYLE)])
    monkeypatch.setattr(jobs_mcp, "Client", FakeClient)
    search = lambda *words: jobs_mcp.search(Trace(), [("search_jobs_by_keyword", {"keyword": w}) for w in words])
    assert len(search("bad", "AI Engineer")) == 2
    with pytest.raises(jobs_mcp.JobsUnavailable):
        search("bad", "bad")


def test_portal_failure_hides_the_secret_link():
    with pytest.raises(jobs_mcp.JobsUnavailable) as e:
        jobs_mcp.search(Trace(), [("search_jobs_by_keyword", {"keyword": "x"})])
    assert "secret-id" not in repr(e.value) and e.value.__cause__ is None


def job(**kw):
    return Job(**{"id": "a", "title": "T", "url": "https://alumnx.com/jobs/a", **kw})


@pytest.mark.parametrize("locations, wanted, fits", [
    (("Bengaluru, India",), "India", True), (("San Francisco, United States",), "India", False),
    (("Bengaluru, India",), "Bangalore", True), (("Pune, India",), "Bangalore", False),
    ((), "India", True), (("Remote",), "India", True), (("Austin, USA",), "", True), (("New York, United States",), "US", True),
])
def test_location_filter(locations, wanted, fits):
    assert matching.location_fits(job(locations=locations), wanted) is fits


@pytest.mark.parametrize("experience, years, fits", [
    ("Fresher", 4, False), ("Fresher", 0, True), ("3-7 yrs", 4, True), ("3-7 yrs", 2, True), ("3-7 yrs", 1, False),
    ("12+ yrs", 4, False), ("0-2 yrs", 5, False), ("", 4, True),
])
def test_experience_filter(experience, years, fits):
    assert matching.experience_fits(job(experience=experience), years) is fits


def test_senior_job_marked_fresher_counts_as_not_stated():
    lead = job(title="Lead Data Scientist", experience="Fresher")
    assert lead.years is None and matching.experience_fits(lead, 8)
    assert matching.card(lead)["experience"] == "Experience not stated"
    assert job(title="Data Scientist Intern", experience="Fresher").years == (0, 0)


def test_ranking_cannot_invent_jobs_or_links(model):
    model.say(text_part('{"jobs":[{"id":"fake","score":99,"reason":"x","missing_skills":[]},{"id":"a","score":80,"reason":"ok","missing_skills":["Go","SQL"]}]}'))
    [card] = matching.rank(Trace(), "candidate", [job()], ["PostgreSQL"])
    assert (card["id"], card["url"], card["score"]) == ("a", "https://alumnx.com/jobs/a", 80)
    assert card["missing_skills"] == ["Go"]  # PostgreSQL on the resume already shows SQL


def test_bad_ranking_falls_back_to_filtered_jobs(model):
    model.say(text_part("not json"))
    [card] = matching.rank(Trace(), "candidate", [job()], ["PostgreSQL"])
    assert card["id"] == "a" and card["score"] is None
