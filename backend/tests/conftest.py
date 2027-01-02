"""Tests use a local throwaway database and a fake Gemini. They never touch real services.

Start the database first:
docker run -d --rm --name alumnx-test -p 54329:5432 -e POSTGRES_PASSWORD=test pgvector/pgvector:pg16
"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update(
    DATABASE_URL="postgresql://postgres:test@localhost:54329/postgres",
    GEMINI_FDE_TALENT_HUNT_KEY="fake", GEMINI_BASE_URL="http://localhost:1", ALUMNX_MCP_URL="http://localhost:1/mcp/secret-id",
    APP_SECRET="test-secret", DAILY_BUDGET_USD="0.25",
)

import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import db, gemini
from main import app


@pytest.fixture(scope="session", autouse=True)
def database():
    db.query("drop schema public cascade; create schema public; create schema if not exists extensions")
    db.query("drop extension if exists vector")
    for migration in sorted((ROOT / "supabase/migrations").glob("*.sql")):
        db.query(migration.read_text())
    for i in (1, 2):
        db.query("insert into kb_chunks (id, title, content, embedding) values (%s, %s, %s, %s::extensions.vector)",
                 (f"kb-0{i}", f"Section {i}", f"Fact {i}", str([float(i == 1)] + [0.1] * 767)))
    yield
    db.pool.close()


@pytest.fixture(autouse=True)
def clean():
    yield
    db.query("truncate guests, trace_steps cascade")


def text_part(text):
    return types.Part(text=text)


def call_part(name, **args):
    return types.Part(function_call=types.FunctionCall(name=name, args=args))


@pytest.fixture
def model(monkeypatch):
    """Queue up fake model replies with model.say(...). model.seen holds what was sent."""
    fake = SimpleNamespace(queue=[], seen=[])
    fake.say = lambda *parts: fake.queue.append(parts)

    def generate_content(model, contents, config):
        fake.seen.append((contents, config))
        item = fake.queue.pop(0)
        if isinstance(item[0], Exception):
            raise item[0]
        return types.GenerateContentResponse(
            candidates=[types.Candidate(content=types.Content(role="model", parts=list(item)))],
            usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=1000, candidates_token_count=100),
        )

    def embed_content(model, contents, config):
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0] + [0.1] * 767) for _ in contents])

    monkeypatch.setattr(gemini.client, "_models", SimpleNamespace(generate_content=generate_content, embed_content=embed_content), raising=False)
    monkeypatch.setattr(type(gemini.client), "models", property(lambda self: self._models))
    monkeypatch.setattr(gemini, "RETRY_WAITS", (0, 0, 0))
    return fake


@pytest.fixture
def guest():
    client = TestClient(app)
    client.get("/api/me")
    return client
