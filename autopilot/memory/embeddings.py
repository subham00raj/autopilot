import array
import math

import settings
from openai import AsyncOpenAI

EMBEDDING_MODEL = "text-embedding-3-small"


async def embed(text: str) -> list[float]:
    """Embed a single piece of text via OpenAI. Reused by semantic memory's hybrid search."""
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    response = await client.embeddings.create(model=EMBEDDING_MODEL, input=text)
    return response.data[0].embedding


def pack_embedding(vector: list[float]) -> bytes:
    return array.array("f", vector).tobytes()


def unpack_embedding(blob: bytes) -> list[float]:
    return list(array.array("f", blob))


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)
