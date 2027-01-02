import json

from fastapi.testclient import TestClient

from app import analysis, auth, db, privacy
from app.trace import Trace
from conftest import call_part, text_part
from google.genai import errors
from main import app


def events(response):
    assert response.status_code == 200, response.text
    found = {}
    for block in response.text.strip().split("\n\n"):
        kind, data = block.split("\n", 1)
        found[kind.removeprefix("event: ")] = json.loads(data.removeprefix("data: "))
    return found


def ask(client, model, text="What is the fee?", **body):
    model.say(call_part("search_kb", query="fee"))
    model.say(text_part("It is Fact 1 [kb-01]. Not this [kb-77]."))
    return events(client.post("/api/chat", json={"text": text, **body}))


def test_chat_answers_with_checked_citations_and_cost(guest, model):
    result = ask(guest, model)
    reply = result["reply"]
    assert reply["content"] == "It is Fact 1 [1]. Not this."
    assert reply["citations"] == [{"number": 1, "id": "kb-01", "title": "Section 1"}]
    assert reply["tokens"] >= 2200 and reply["cost_usd"] > 0

    chat = guest.get(f"/api/conversations/{result['start']['conversation_id']}").json()
    assert [m["role"] for m in chat["messages"]] == ["user", "assistant"]
    assert {u["step"] for u in chat["usage"]} == {"agent_decide", "agent_answer", "embed_query"}
    steps = [s["step"] for s in guest.get(f"/api/messages/{reply['id']}/trace").json()]
    assert steps == ["agent_decide", "embed_query", "search_kb", "agent_answer", "check_reply"]


def test_follow_up_sees_earlier_messages(guest, model):
    first = ask(guest, model)
    model.seen.clear()
    ask(guest, model, "And when does it start?", conversation_id=first["start"]["conversation_id"])
    sent = [p.text for c in model.seen[0][0] for p in c.parts if p.text]
    assert sent == ["What is the fee?", "It is Fact 1. Not this.", "And when does it start?"]


def test_our_own_job_note_never_reaches_the_user(guest, model):
    model.say(text_part("I found one role in Pune.\n\n(Job card shown: Engineer at X (missing: none noted))"))
    assert events(guest.post("/api/chat", json={"text": "any in Pune?"}))["reply"]["content"] == "I found one role in Pune."


def test_chats_are_private_to_each_guest(guest, model):
    result = ask(guest, model)
    chat, message = result["start"]["conversation_id"], result["reply"]["id"]
    other = TestClient(app)
    other.get("/api/me")
    assert other.get(f"/api/conversations/{chat}").status_code == 404
    assert other.get(f"/api/conversations/{chat}/usage").status_code == 404
    assert other.get(f"/api/messages/{message}/trace").status_code == 404
    assert other.put(f"/api/messages/{message}/feedback", json={"rating": "happy"}).status_code == 404
    assert other.delete(f"/api/conversations/{chat}").status_code == 404
    assert other.post("/api/chat", json={"text": "hi", "conversation_id": chat}).status_code == 404
    assert TestClient(app).post("/api/chat", json={"text": "hi"}).status_code == 401


def test_forged_cookies_fail(guest):
    client = TestClient(app, cookies={"guest": "00000000-0000-0000-0000-000000000000.bad"})
    assert client.post("/api/chat", json={"text": "hi"}).status_code == 401


def test_dashboard_is_open_and_separates_human_from_ai(guest, model):
    rated, unrated = ask(guest, model)["reply"]["id"], ask(guest, model)["reply"]["id"]
    assert guest.put(f"/api/messages/{rated}/feedback", json={"rating": "not_happy"}).status_code == 204
    label = {"question_type": "Programs and fees", "sentiment": "happy", "unanswered": True}
    say_private(model)
    model.say(text_part(json.dumps({"labels": [{"id": rated, **label}, {"id": unrated, **label}, {"id": 999999, **label}]})))
    data = TestClient(app).get("/api/dashboard/summary").json()
    assert data["human"] == [{"label": "not_happy", "count": 1}]
    assert data["ai"] == [{"label": "happy", "count": 1}]
    assert data["agreement"] == {"both_known": 1, "same": 0}
    assert data["totals"]["queries"] == 2 and data["totals"]["conversations"] == 2
    assert len(data["unanswered"]) == 2 and data["question_types"][0]["count"] == 2
    assert {c["source"] for c in data["conversations"]} == {"human", "ai"}
    # The shared labelling cost is split between the two replies.
    split = db.query("select input_tokens from trace_steps where step = 'classify'")
    assert [s["input_tokens"] for s in split] == [500, 500]


def test_the_public_dashboard_hides_personal_details(guest, model):
    secrets = ("rahul", "sharma", "gmail", "43210")
    question = "My name is Rahul Sharma, rahul.s@gmail.com, 98765 43210. Do you have a hostel in Pune?"
    model.say(call_part("search_kb", query="Does Rahul Sharma get a hostel? rahul.s@gmail.com"))
    model.say(text_part("Hi Rahul! I don't have that. I can't write to rahul.s@gmail.com."))
    result = events(guest.post("/api/chat", json={"text": question}))
    chat, reply = result["start"]["conversation_id"], result["reply"]["id"]
    say_private(model, names=["Rahul Sharma"])
    label = {"id": reply, "question_type": "Other", "sentiment": "neutral", "unanswered": True}
    model.say(text_part(json.dumps({"labels": [label]})))

    stranger = TestClient(app)
    summary = stranger.get("/api/dashboard/summary")
    pages = [summary, stranger.get(f"/api/dashboard/conversations/{chat}"), stranger.get(f"/api/dashboard/messages/{reply}/trace")]
    for page in pages:
        assert page.status_code == 200
        assert not [s for s in secrets if s in page.text.lower()], page.text
    assert "hostel" in pages[0].json()["unanswered"][0]["question"] and "hostel" in pages[1].text
    assert pages[0].json()["conversations"][0]["title"].startswith("My name is [name hidden]")

    # The person who wrote it still sees their own chat in full, and nobody else can use those routes.
    assert "rahul.s@gmail.com" in guest.get(f"/api/conversations/{chat}").text
    stranger.get("/api/me")
    assert stranger.get(f"/api/conversations/{chat}").status_code == 404
    assert stranger.get(f"/api/messages/{reply}/trace").status_code == 404


def test_public_refreshes_do_not_call_the_model_past_the_daily_budget(guest, model):
    ask(guest, model)
    db.query("insert into trace_steps (trace_id, step, cost_usd) values (%s, 'x', 0.3)", (Trace().id,))
    model.seen.clear()
    assert TestClient(app).get("/api/dashboard/summary").status_code == 200
    assert model.seen == []


def say_private(model, names=(), other=()):
    """The model's privacy check of every message that is still waiting."""
    waiting = db.query("select id from messages where role = 'user' and private is null")
    found = [{"id": m["id"], "names": list(names), "other": list(other)} for m in waiting]
    model.say(text_part(json.dumps({"messages": found})))


def test_text_stays_hidden_until_the_privacy_check_has_run(guest, model):
    chat = ask(guest, model, "i am priya sharma, what is the fee?")["start"]["conversation_id"]
    model.say(errors.APIError(400, {"error": {"message": "no"}}))  # the check fails
    stranger = TestClient(app)
    summary = stranger.get("/api/dashboard/summary")
    page = stranger.get(f"/api/dashboard/conversations/{chat}")
    assert summary.status_code == 200 and page.status_code == 200
    assert "priya" not in (summary.text + page.text).lower()
    assert {m["content"] for m in page.json()["messages"]} == {privacy.WAITING}


def say_label(model, message_id, sentiment):
    label = {"id": message_id, "question_type": "Programs and fees", "sentiment": sentiment, "unanswered": False}
    model.say(text_part(json.dumps({"labels": [label]})))


def sentiment_of(message_id):
    return db.one("select sentiment from message_analysis where message_id = %s", (message_id,))["sentiment"]


def test_a_reply_is_labelled_again_once_the_user_responds(guest, model):
    first = ask(guest, model)
    chat, reply = first["start"]["conversation_id"], first["reply"]["id"]
    say_label(model, reply, "neutral")
    assert analysis.label_pending() == 1
    assert analysis.label_pending() == 0  # nothing new, so no second model call

    db.query("insert into messages (conversation_id, role, content) values (%s, 'user', 'Thanks, that helped!')", (chat,))
    say_label(model, reply, "happy")
    assert analysis.label_pending() == 1
    assert sentiment_of(reply) == "happy"
    assert analysis.label_pending() == 0


def test_a_response_sent_during_labelling_is_not_missed(guest, model, monkeypatch):
    first = ask(guest, model)
    chat, reply = first["start"]["conversation_id"], first["reply"]["id"]
    generate = analysis.gemini.generate

    def user_responds_meanwhile(*args, **kwargs):
        db.query("insert into messages (conversation_id, role, content) values (%s, 'user', 'This is wrong')", (chat,))
        return generate(*args, **kwargs)

    say_label(model, reply, "neutral")
    with monkeypatch.context() as patch:
        patch.setattr(analysis.gemini, "generate", user_responds_meanwhile)
        analysis.label_pending()
    say_label(model, reply, "not_happy")
    assert analysis.label_pending() == 1
    assert sentiment_of(reply) == "not_happy"


def test_limits(guest, model):
    ask(guest, model)
    chat = db.one("select id from conversations")["id"]
    db.query("insert into messages (conversation_id, role, content) select %s, 'user', 'x' from generate_series(1, 8)", (chat,))
    assert guest.post("/api/chat", json={"text": "hi"}).status_code == 429
    db.query("truncate guests cascade")
    fresh = TestClient(app)
    fresh.get("/api/me")
    db.query("insert into trace_steps (trace_id, step, cost_usd) values (%s, 'x', 0.3)", (Trace().id,))
    response = fresh.post("/api/chat", json={"text": "hi"})
    assert response.status_code == 429 and "tomorrow" in response.json()["detail"]


def test_model_failure_is_friendly_and_traced(guest, model):
    model.say(errors.APIError(400, {"error": {"message": "secret details"}}))
    result = events(guest.post("/api/chat", json={"text": "hi"}))
    assert "reply" not in result and "secret" not in result["error"]
    assert db.one("select error from trace_steps")["error"] == "APIError"


def test_resume_file_is_not_stored_and_data_can_be_deleted(guest, model, monkeypatch):
    from test_resume_and_cost import docx
    from app import jobs_mcp

    async def portal(calls):
        return ["1. **AI Engineer** at Acme\n   Experience: 3-5 yrs | Location: Pune, India | Skills: Python\n   Apply: https://alumnx.com/jobs/abc123"] * len(calls)
    monkeypatch.setattr(jobs_mcp, "_call_all", portal)
    profile = {"current_title": "Backend Engineer", "years_experience": 4, "skills": ["Python"], "target_roles": ["AI Engineer"],
               "education": "B.Tech", "city": "Pune", "country": "India", "summary": "Builds APIs."}
    model.say(text_part(json.dumps(profile)))
    model.say(text_part('{"jobs":[{"id":"abc123","score":90,"reason":"Fits.","missing_skills":[]}]}'))
    file = ("Asha_CV.docx", docx("Uniquetext asha@example.com " + "Python " * 40))
    result = events(guest.post("/api/resume", files={"file": file}))
    assert result["reply"]["jobs"][0]["url"] == "https://alumnx.com/jobs/abc123"
    assert "asha@example.com" not in str(model.seen)
    everything = str(db.query("select * from messages")) + str(db.query("select * from trace_steps")) + str(db.query("select * from resume_profiles"))
    assert "Uniquetext" not in everything and "Asha" not in everything
    assert guest.get("/api/me").json()["resume"]["title"] == "Backend Engineer"

    assert guest.delete("/api/me").status_code == 204
    assert not db.query("select 1 from messages") and not db.query("select 1 from resume_profiles")
    left = db.query("select cost_usd, detail from trace_steps")
    assert sum(r["cost_usd"] for r in left) > 0 and all(r["detail"] == {} for r in left)


def test_bad_upload_gets_a_clear_message(guest):
    response = guest.post("/api/resume", files={"file": ("cv.exe", b"MZ")})
    assert response.status_code == 422 and "PDF or Word" in response.json()["detail"]
