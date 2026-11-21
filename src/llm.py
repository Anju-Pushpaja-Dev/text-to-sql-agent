"""One place that creates the LLM. Swap provider or model in .env, not here."""
import os
from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain_core.rate_limiters import InMemoryRateLimiter

from src.config import LLM_REQUESTS_PER_MINUTE, MODEL_NAME, MODEL_PROVIDER


@lru_cache(maxsize=1)
def get_llm():
    if not MODEL_NAME:
        raise RuntimeError("MODEL_NAME is empty. Fill it in .env.")
    # Free tiers allow only a few requests per minute. The limiter makes each
    # call wait its turn, so a long evaluation run does not hit 429 errors.
    limiter = InMemoryRateLimiter(
        requests_per_second=LLM_REQUESTS_PER_MINUTE / 60,
        check_every_n_seconds=0.1,
        max_bucket_size=1,
    )
        # Some models (Gemini 3) ignore temperature, so only send it when it is set.
    extra = {}
    if os.getenv("LLM_TEMPERATURE"):
        extra["temperature"] = float(os.environ["LLM_TEMPERATURE"])
    return init_chat_model(
        MODEL_NAME,
        model_provider=MODEL_PROVIDER,
        rate_limiter=limiter,
        max_retries=3,
        **extra,
    )


def call_llm(messages: list) -> str:
    """Send messages, return the reply as plain text."""
    reply = get_llm().invoke(messages)
    content = reply.content
    if isinstance(content, str):
        return content.strip()
    # Some models return a list of parts. Keep only the text parts.
    parts = [p.get("text", "") if isinstance(p, dict) else str(p) for p in content]
    return "".join(parts).strip()