from .config import settings
from .llm import UpstreamError, http_client, post_with_retry


class EmbeddingNotConfigured(RuntimeError):
    pass


def embedding_configured():
    return bool(settings.embedding_base_url and settings.embedding_api_key and settings.embedding_model)


async def embed(texts):
    if not embedding_configured():
        return None
    if isinstance(texts, str):
        texts = [texts]
    url = settings.embedding_base_url.rstrip("/") + "/embeddings"
    async with http_client() as client:
        response = await post_with_retry(
            client,
            url,
            {"Authorization": f"Bearer {settings.embedding_api_key}"},
            {"model": settings.embedding_model, "input": texts},
            timeout=60,
        )
        data = response.json()
    try:
        vectors = [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]
    except (KeyError, TypeError) as exc:
        raise UpstreamError("upstream_invalid_embedding_response") from exc
    for vector in vectors:
        if len(vector) != settings.embedding_dim:
            raise ValueError(f"embedding dimension {len(vector)} != configured {settings.embedding_dim}")
    return vectors


def vector_literal(vector):
    if vector is None:
        return None
    return "[" + ",".join(f"{float(x):.8f}" for x in vector) + "]"
