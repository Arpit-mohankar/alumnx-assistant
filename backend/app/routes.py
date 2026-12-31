"""The HTTP API. Every chat query is limited to the guest in the signed cookie."""
import json
import logging
from collections.abc import Iterator
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from google.genai import errors
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from . import agent, analysis, auth, db, resume
from .config import DAILY_BUDGET_USD
from .trace import Trace

log = logging.getLogger("alumnx")
router = APIRouter(prefix="/api")

PER_MINUTE, PER_DAY = 8, 80
BUSY = "I'm getting a lot of questions right now. Please try again in a minute."
FULL = "I've reached today's usage limit. Please come back tomorrow, or write to support@alumnx.com."


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None


class RatingIn(BaseModel):
    rating: Literal["happy", "neutral", "not_happy"]


class LoginIn(BaseModel):
    password: str = Field(max_length=200)


# ---------- helpers ----------

def _check_limits(guest: UUID) -> None:
    row = db.one(
        """select
             count(*) filter (where m.created_at > now() - interval '1 minute') as minute,
             count(*) as day,
             (select coalesce(sum(cost_usd), 0) from trace_steps where created_at > date_trunc('day', now())) as spent
           from messages m join conversations c on c.id = m.conversation_id
           where c.guest_id = %s and m.role = 'user' and m.created_at > now() - interval '1 day'""",
        (guest,),
    )
    if float(row["spent"]) >= DAILY_BUDGET_USD:
        raise HTTPException(429, FULL)
    if row["minute"] >= PER_MINUTE or row["day"] >= PER_DAY:
        raise HTTPException(429, "You're sending messages very quickly. Please wait a minute and try again.")


def _own_conversation(guest: UUID, conversation_id: UUID) -> dict:
    row = db.one("select id, title from conversations where id = %s and guest_id = %s", (conversation_id, guest))
    if not row:
        raise HTTPException(404, "That chat was not found.")
    return row


def _open_conversation(guest: UUID, conversation_id: UUID | None, title: str) -> UUID:
    if conversation_id:
        return _own_conversation(guest, conversation_id)["id"]
    short = title if len(title) <= 48 else title[:47].rstrip() + "…"
    return db.one("insert into conversations (guest_id, title) values (%s, %s) returning id", (guest, short))["id"]


def _add_message(conversation_id: UUID, role: str, content: str, citations=(), jobs=()) -> dict:
    return db.one(
        """with touched as (update conversations set updated_at = now() where id = %(c)s)
           insert into messages (conversation_id, role, content, citations, jobs)
           values (%(c)s, %(role)s, %(content)s, %(citations)s, %(jobs)s)
           returning id, role, content, citations, jobs, created_at""",
        {"c": conversation_id, "role": role, "content": content, "citations": Jsonb(list(citations)), "jobs": Jsonb(list(jobs))},
    )


def _profile(guest: UUID) -> resume.Profile | None:
    row = db.one("select profile from resume_profiles where guest_id = %s", (guest,))
    return resume.Profile.model_validate(row["profile"]) if row else None


def _event(kind: str, data) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"


def _stream(conversation_id: UUID, user_message: dict, trace: Trace, work: Iterator) -> StreamingResponse:
    """Send progress while the agent works, then the finished, checked reply."""

    def events():
        yield _event("start", {"conversation_id": conversation_id, "message": user_message})
        try:
            for item in work:
                if isinstance(item, str):
                    yield _event("status", item)
                    continue
                message = _add_message(conversation_id, "assistant", item.text, item.citations, item.jobs)
                tokens = sum(s.input_tokens + s.output_tokens + s.thinking_tokens for s in trace.steps)
                cost = sum(s.cost for s in trace.steps)
                trace.save(conversation_id, message["id"])
                yield _event("reply", {**message, "rating": None, "tokens": tokens, "cost_usd": cost})
        except resume.ResumeError as e:
            trace.save(conversation_id)
            yield _event("error", str(e))
            return
        except Exception as e:
            log.error("Chat failed: %s", type(e).__name__)  # the message could contain private text
            trace.save(conversation_id)
            budget = isinstance(e, errors.APIError) and "budget" in str(e).lower()
            yield _event("error", FULL if budget else BUSY)
            return
        try:
            analysis.label_pending(minimum=analysis.WAIT_FOR)
        except Exception as e:
            log.error("Labelling failed: %s", type(e).__name__)  # the dashboard will try again

    headers = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
    return StreamingResponse(events(), media_type="text/event-stream", headers=headers)


USAGE_COLUMNS = """step, model, sum(input_tokens)::int as input_tokens, sum(cached_tokens)::int as cached_tokens,
  sum(output_tokens)::int as output_tokens, sum(thinking_tokens)::int as thinking_tokens,
  sum(cost_usd)::float as cost_usd, count(*)::int as calls"""


# ---------- chat ----------

@router.get("/health")
def health():
    db.one("select 1")
    return {"ok": True}


@router.get("/me")
def me(request: Request, response: Response):
    guest = auth.ensure_guest(request, response)
    profile = _profile(guest)
    return {
        "conversations": db.query(
            "select id, title, updated_at from conversations where guest_id = %s order by updated_at desc limit 50", (guest,)
        ),
        "resume": profile and {"title": profile.current_title, "years": profile.years_experience, "skills": profile.skills},
    }


@router.post("/chat")
def chat(body: ChatIn, guest: UUID = Depends(auth.require_guest)):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Please type a message.")
    _check_limits(guest)
    conversation_id = _open_conversation(guest, body.conversation_id, text)
    user_message = _add_message(conversation_id, "user", text)
    history = db.query(
        "select role, content, jobs from messages where conversation_id = %s order by id desc limit %s",
        (conversation_id, agent.HISTORY_MESSAGES),
    )[::-1]
    trace = Trace()
    return _stream(conversation_id, user_message, trace, agent.run(trace, history, _profile(guest)))


@router.post("/resume")
def upload_resume(
    file: UploadFile = File(), conversation_id: UUID | None = Form(None), guest: UUID = Depends(auth.require_guest)
):
    _check_limits(guest)
    try:
        text = resume.extract_text(file.file.read(resume.MAX_BYTES + 1))
    except resume.ResumeError as e:
        raise HTTPException(422, str(e)) from None
    conversation_id = _open_conversation(guest, conversation_id, "Resume and job matches")
    user_message = _add_message(conversation_id, "user", "📄 Resume uploaded")
    trace = Trace()

    def work():
        yield "Reading your resume…"
        profile = resume.read_profile(trace, text)
        db.query(
            """insert into resume_profiles (guest_id, profile) values (%s, %s)
               on conflict (guest_id) do update set profile = excluded.profile, created_at = now()""",
            (guest, Jsonb(profile.model_dump())),
        )
        yield from agent.resume_reply(trace, profile)

    return _stream(conversation_id, user_message, trace, work())


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: UUID, guest: UUID = Depends(auth.require_guest)):
    row = _own_conversation(guest, conversation_id)
    return {**row, "messages": _messages(conversation_id), "usage": _usage(conversation_id)}


def _messages(conversation_id: UUID) -> list[dict]:
    return db.query(
        """select m.id, m.role, m.content, m.citations, m.jobs, m.created_at, f.rating,
             coalesce(t.tokens, 0)::int as tokens, coalesce(t.cost_usd, 0)::float as cost_usd
           from messages m
           left join feedback f on f.message_id = m.id
           left join (select message_id, sum(input_tokens + output_tokens + thinking_tokens) as tokens, sum(cost_usd) as cost_usd
                      from trace_steps where conversation_id = %(c)s group by message_id) t on t.message_id = m.id
           where m.conversation_id = %(c)s order by m.id""",
        {"c": conversation_id},
    )


def _usage(conversation_id: UUID) -> list[dict]:
    return db.query(
        f"select {USAGE_COLUMNS} from trace_steps where conversation_id = %s and model is not null group by step, model order by min(id)",
        (conversation_id,),
    )


@router.get("/conversations/{conversation_id}/usage")
def conversation_usage(conversation_id: UUID, guest: UUID = Depends(auth.require_guest)):
    _own_conversation(guest, conversation_id)
    return _usage(conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, guest: UUID = Depends(auth.require_guest)):
    _own_conversation(guest, conversation_id)
    # Costs are kept for the totals, but the search text inside the trace goes.
    db.query("update trace_steps set detail = '{}' where conversation_id = %s", (conversation_id,))
    db.query("delete from conversations where id = %s", (conversation_id,))


@router.delete("/me", status_code=204)
def delete_my_data(response: Response, guest: UUID = Depends(auth.require_guest)):
    db.query(
        "update trace_steps set detail = '{}' where conversation_id in (select id from conversations where guest_id = %s)", (guest,)
    )
    db.query("delete from guests where id = %s", (guest,))
    response.delete_cookie(auth.GUEST, path="/")


@router.put("/messages/{message_id}/feedback", status_code=204)
def rate(message_id: int, body: RatingIn, guest: UUID = Depends(auth.require_guest)):
    saved = db.query(
        """insert into feedback (message_id, rating)
           select m.id, %s from messages m join conversations c on c.id = m.conversation_id
           where m.id = %s and c.guest_id = %s and m.role = 'assistant'
           on conflict (message_id) do update set rating = excluded.rating, created_at = now()
           returning message_id""",
        (body.rating, message_id, guest),
    )
    if not saved:
        raise HTTPException(404, "That message was not found.")


@router.get("/messages/{message_id}/trace")
def message_trace(message_id: int, request: Request):
    guest = auth.current_guest(request)
    allowed = auth.is_admin(request) or (
        guest and db.one(
            "select 1 from messages m join conversations c on c.id = m.conversation_id where m.id = %s and c.guest_id = %s",
            (message_id, guest),
        )
    )
    if not allowed:
        raise HTTPException(404, "That message was not found.")
    return db.query(
        """select step, model, input_tokens, cached_tokens, output_tokens, thinking_tokens, cost_usd::float as cost_usd,
             duration_ms, detail, error from trace_steps where message_id = %s order by id""",
        (message_id,),
    )


# ---------- dashboard ----------

@router.post("/admin/login", status_code=204)
def login(body: LoginIn, request: Request, response: Response):
    auth.admin_login(request, response, body.password)


@router.post("/admin/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(auth.ADMIN, path="/")


@router.get("/admin/summary", dependencies=[Depends(auth.require_admin)])
def summary(days: int = 30):
    try:
        analysis.label_pending()
    except Exception as e:
        log.error("Labelling failed: %s", type(e).__name__)
    since = {"days": max(1, min(days, 365))}
    in_range = "created_at > now() - make_interval(days => %(days)s)"
    replies = f"""
      with r as (
        select m.id, m.conversation_id, m.created_at, f.rating, a.sentiment, a.question_type, a.unanswered
        from messages m left join feedback f on f.message_id = m.id left join message_analysis a on a.message_id = m.id
        where m.role = 'assistant' and m.{in_range}
      )"""
    return {
        "totals": db.one(
            f"""select (select count(*) from conversations where {in_range})::int as conversations,
                  (select count(*) from messages where role = 'user' and {in_range})::int as queries,
                  coalesce(sum(input_tokens), 0)::int as input_tokens,
                  coalesce(sum(output_tokens + thinking_tokens), 0)::int as output_tokens,
                  coalesce(sum(cost_usd), 0)::float as cost_usd,
                  count(*) filter (where error is not null)::int as errors
                from trace_steps where {in_range} and step <> 'eval_queries'""", since),
        "question_types": db.query(replies + " select question_type as label, count(*)::int as count from r where question_type is not null group by 1 order by 2 desc", since),
        "human": db.query(replies + " select rating as label, count(*)::int as count from r where rating is not null group by 1", since),
        "ai": db.query(replies + " select sentiment as label, count(*)::int as count from r where sentiment is not null and rating is null group by 1", since),
        "agreement": db.one(replies + " select count(*)::int as both_known, count(*) filter (where rating = sentiment)::int as same from r where rating is not null and sentiment is not null", since),
        "daily": db.query(
            f"""select (created_at at time zone 'Asia/Kolkata')::date as day,
                  sum(input_tokens + output_tokens + thinking_tokens)::int as tokens, sum(cost_usd)::float as cost_usd
                from trace_steps where {in_range} and step <> 'eval_queries' group by 1 order by 1""", since),
        "steps": db.query(
            f"""select step, count(*)::int as calls, sum(input_tokens + output_tokens + thinking_tokens)::int as tokens,
                  sum(cost_usd)::float as cost_usd,
                  percentile_cont(0.5) within group (order by duration_ms)::int as median_ms,
                  percentile_cont(0.95) within group (order by duration_ms)::int as p95_ms,
                  count(*) filter (where error is not null)::int as errors
                from trace_steps where {in_range} and step <> 'eval_queries' group by 1 order by cost_usd desc, calls desc""", since),
        "unanswered": db.query(
            replies + """ select r.id, r.created_at, (select content from messages p where p.conversation_id = r.conversation_id
                and p.id < r.id and p.role = 'user' order by p.id desc limit 1) as question
              from r where unanswered order by r.id desc limit 20""", since),
        "conversations": db.query(
            f"""select c.id, c.title, c.updated_at,
                  (select count(*) from messages m where m.conversation_id = c.id and m.role = 'user')::int as queries,
                  coalesce(t.input_tokens, 0)::int as input_tokens, coalesce(t.output_tokens, 0)::int as output_tokens,
                  coalesce(t.cost_usd, 0)::float as cost_usd,
                  coalesce(s.rating, s.sentiment) as sentiment,
                  case when s.rating is not null then 'human' when s.sentiment is not null then 'ai' end as source
                from conversations c
                left join lateral (select sum(input_tokens) as input_tokens, sum(output_tokens + thinking_tokens) as output_tokens,
                    sum(cost_usd) as cost_usd from trace_steps where conversation_id = c.id) t on true
                left join lateral (select f.rating, a.sentiment from messages m left join feedback f on f.message_id = m.id
                    left join message_analysis a on a.message_id = m.id where m.conversation_id = c.id and m.role = 'assistant'
                    order by (f.rating is not null) desc, m.id desc limit 1) s on true
                where c.updated_at > now() - make_interval(days => %(days)s)
                order by c.updated_at desc limit 50""", since),
    }


@router.get("/admin/conversations/{conversation_id}", dependencies=[Depends(auth.require_admin)])
def admin_conversation(conversation_id: UUID):
    row = db.one("select id, title from conversations where id = %s", (conversation_id,))
    if not row:
        raise HTTPException(404, "That chat was not found.")
    labels = db.query(
        """select a.message_id, a.question_type, a.sentiment, a.unanswered from message_analysis a
           join messages m on m.id = a.message_id where m.conversation_id = %s""", (conversation_id,))
    by_id = {x["message_id"]: x for x in labels}
    messages = [{**m, "analysis": by_id.get(m["id"])} for m in _messages(conversation_id)]
    return {**row, "messages": messages, "usage": _usage(conversation_id)}
