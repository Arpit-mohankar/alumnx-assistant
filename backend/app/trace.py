"""Records what happened for one message: every step's time, tokens, cost and errors."""
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field

from psycopg.types.json import Jsonb

from . import db

# US dollars per million tokens: input, cached input, output. Checked 31 December 2026.
PRICES = {
    "gemini-3.1-flash-lite": (0.25, 0.025, 1.50),
    "gemini-embedding-001": (0.15, 0.15, 0.0),
}


def cost_usd(model: str, input_tokens: int, cached_tokens: int, output_tokens: int, thinking_tokens: int) -> float:
    """Cached tokens are part of input_tokens. Thinking tokens are billed as output."""
    full, cached, output = PRICES[model]
    fresh = input_tokens - cached_tokens
    return (fresh * full + cached_tokens * cached + (output_tokens + thinking_tokens) * output) / 1_000_000


@dataclass
class Step:
    name: str
    model: str | None = None
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    duration_ms: int = 0
    detail: dict = field(default_factory=dict)
    error: str | None = None

    @property
    def cost(self) -> float:
        if not self.model:
            return 0.0
        return cost_usd(self.model, self.input_tokens, self.cached_tokens, self.output_tokens, self.thinking_tokens)


class Trace:
    def __init__(self):
        self.id = uuid.uuid4()
        self.steps: list[Step] = []

    @contextmanager
    def step(self, name: str, model: str | None = None):
        step = Step(name, model)
        self.steps.append(step)
        start = time.perf_counter()
        try:
            yield step
        except Exception as e:
            step.error = type(e).__name__  # the message could contain a key or resume text
            raise
        finally:
            step.duration_ms = round((time.perf_counter() - start) * 1000)

    def save(self, conversation_id=None, message_id=None) -> None:
        if not self.steps:
            return
        rows = [
            (self.id, conversation_id, message_id, s.name, s.model, s.input_tokens, s.cached_tokens, s.output_tokens,
             s.thinking_tokens, s.cost, s.duration_ms, Jsonb(s.detail), s.error)
            for s in self.steps
        ]
        placeholders = ", ".join(["(" + ", ".join(["%s"] * len(rows[0])) + ")"] * len(rows))
        db.query(
            f"""insert into trace_steps (trace_id, conversation_id, message_id, step, model, input_tokens,
                  cached_tokens, output_tokens, thinking_tokens, cost_usd, duration_ms, detail, error)
                values {placeholders}""",
            [value for row in rows for value in row],
        )
        self.steps = []
