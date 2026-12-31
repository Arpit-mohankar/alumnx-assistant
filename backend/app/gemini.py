"""The only place that calls Gemini. Every call is recorded in a trace."""
import time

from google import genai
from google.genai import errors, types

from .config import CHAT_MODEL, EMBEDDING_MODEL, EMBEDDING_SIZE, GEMINI_BASE_URL, GEMINI_KEY
from .trace import Trace

client = genai.Client(api_key=GEMINI_KEY, http_options={"base_url": GEMINI_BASE_URL, "timeout": 45_000})

RETRY_CODES = {429, 502, 503}
RETRY_WAITS = (2, 6, 14)  # the key allows 30 requests a minute


def _with_retry(call, step):
    for wait in (*RETRY_WAITS, None):
        try:
            return call()
        except errors.APIError as e:
            out_of_budget = "budget" in str(e).lower()
            if e.code not in RETRY_CODES or out_of_budget or wait is None:
                raise
            step.detail["retries"] = step.detail.get("retries", 0) + 1
            time.sleep(wait)


def generate(trace: Trace, step_name: str, contents, **config) -> types.GenerateContentResponse:
    with trace.step(step_name, CHAT_MODEL) as step:
        response = _with_retry(
            lambda: client.models.generate_content(
                model=CHAT_MODEL, contents=contents, config=types.GenerateContentConfig(**config)
            ),
            step,
        )
        usage = response.usage_metadata
        if usage:
            step.input_tokens = usage.prompt_token_count or 0
            step.cached_tokens = usage.cached_content_token_count or 0
            step.output_tokens = usage.candidates_token_count or 0
            step.thinking_tokens = usage.thoughts_token_count or 0
        return response


def embed(trace: Trace, step_name: str, texts: list[str], task: str) -> list[list[float]]:
    """task is RETRIEVAL_DOCUMENT for chunks and RETRIEVAL_QUERY for questions."""
    with trace.step(step_name, EMBEDDING_MODEL) as step:
        response = _with_retry(
            lambda: client.models.embed_content(
                model=EMBEDDING_MODEL,
                contents=texts,
                config=types.EmbedContentConfig(task_type=task, output_dimensionality=EMBEDDING_SIZE),
            ),
            step,
        )
        # The API does not report tokens for embeddings, so this is an estimate.
        step.input_tokens = sum(len(t) for t in texts) // 4
        step.detail["tokens_estimated"] = True
        return [e.values for e in response.embeddings]
