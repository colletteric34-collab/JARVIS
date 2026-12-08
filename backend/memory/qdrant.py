from __future__ import annotations
import hashlib, logging, time, re
from typing import Optional

import httpx

from backend.config import cfg

log = logging.getLogger("jarvis.qdrant")

COLLECTION = "jarvis_memories"
VECTOR_DIM = 768  # nomic-embed-text-v1.5 via LM Studio
EMBEDDING_MODEL = "text-embedding-nomic-embed-text-v1.5"

_client = None

_CREDENTIAL_RE = re.compile(
    r"(api[_-]?key|token|secret|password|private[_-]?key|bearer)\s*[:=]\s*\S+",
    re.IGNORECASE,
)


def _get_client():
    global _client
    if _client is not None:
        return _client
    try:
        from qdrant_client import QdrantClient
        _client = QdrantClient(url=cfg.qdrant_url, timeout=5)  # honors QDRANT_URL
        _client.get_collections()
        log.info("Qdrant connected")
        _ensure_collection()
        return _client
    except Exception as e:
        log.warning(f"Qdrant unavailable: {e}")
        _client = None
        return None


def _ensure_collection():
    if _client is None:
        return
    try:
        from qdrant_client.models import VectorParams, Distance
        collections = [c.name for c in _client.get_collections().collections]
        if COLLECTION not in collections:
            _client.create_collection(
                COLLECTION,
                vectors_config=VectorParams(size=VECTOR_DIM, distance=Distance.COSINE),
            )
            log.info(f"Created Qdrant collection: {COLLECTION}")
        else:
            info = _client.get_collection(COLLECTION)
            if info.config.params.vectors.size != VECTOR_DIM:
                log.warning(
                    f"Collection {COLLECTION} has wrong vector size "
                    f"({info.config.params.vectors.size} vs {VECTOR_DIM}), recreating"
                )
                _client.delete_collection(COLLECTION)
                _client.create_collection(
                    COLLECTION,
                    vectors_config=VectorParams(size=VECTOR_DIM, distance=Distance.COSINE),
                )
                log.info(f"Recreated {COLLECTION} with dim={VECTOR_DIM}")
    except Exception as e:
        log.warning(f"Qdrant collection setup failed: {e}")


def embed(text: str) -> list[float]:
    try:
        r = httpx.post(
            f"{cfg.lm_studio_url}/v1/embeddings",
            json={"model": EMBEDDING_MODEL, "input": text[:8000]},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()["data"][0]["embedding"]
    except Exception as e:
        log.warning(f"Embedding failed: {e}")
        return _simple_embed(text)


def embed_batch(texts: list[str]) -> list[list[float]]:
    try:
        r = httpx.post(
            f"{cfg.lm_studio_url}/v1/embeddings",
            json={"model": EMBEDDING_MODEL, "input": [t[:8000] for t in texts]},
            timeout=30,
        )
        r.raise_for_status()
        return [d["embedding"] for d in r.json()["data"]]
    except Exception as e:
        log.warning(f"Batch embedding failed: {e}")
        return [_simple_embed(t) for t in texts]


def _simple_embed(text: str) -> list[float]:
    import struct
    text = text.lower().strip()
    vec = [0.0] * VECTOR_DIM
    words = text.split()
    for i, word in enumerate(words):
        h = hashlib.md5(word.encode()).digest()
        for j in range(min(16, VECTOR_DIM)):
            idx = (i * 16 + j) % VECTOR_DIM
            vec[idx] += struct.unpack('b', h[j:j + 1])[0] / 128.0
    norm = sum(v * v for v in vec) ** 0.5
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def is_available() -> bool:
    return _get_client() is not None


def contains_credentials(text: str) -> bool:
    return bool(_CREDENTIAL_RE.search(text))


def _point_id(mid: str) -> int:
    return int(hashlib.sha256(mid.encode()).hexdigest()[:15], 16)


def upsert_memory(mid: str, category: str, content: str, metadata: dict | None = None) -> bool:
    if contains_credentials(content):
        log.warning("Blocked memory save: content appears to contain credentials")
        return False
    client = _get_client()
    if client is None:
        return False
    try:
        from qdrant_client.models import PointStruct
        vector = embed(content)
        point = PointStruct(
            id=_point_id(mid),
            vector=vector,
            payload={
                "mid": mid,
                "category": category,
                "content": content,
                "metadata": metadata or {},
                "timestamp": time.time(),
            },
        )
        client.upsert(COLLECTION, [point])
        return True
    except Exception as e:
        log.warning(f"Qdrant upsert failed: {e}")
        return False


def search(query: str, limit: int = 10, category: str | None = None,
           score_threshold: float = 0.3) -> list[dict]:
    client = _get_client()
    if client is None:
        return []
    try:
        from qdrant_client.models import Filter, FieldCondition, MatchValue
        vector = embed(query)
        query_filter = None
        if category:
            query_filter = Filter(must=[
                FieldCondition(key="category", match=MatchValue(value=category))
            ])
        results = client.query_points(
            COLLECTION,
            query=vector,
            limit=limit,
            query_filter=query_filter,
            score_threshold=score_threshold,
        ).points
        return [
            {
                "content": r.payload.get("content", ""),
                "category": r.payload.get("category", ""),
                "metadata": r.payload.get("metadata", {}),
                "score": r.score,
                "id": r.payload.get("mid", ""),
                "timestamp": r.payload.get("timestamp", 0),
            }
            for r in results
        ]
    except Exception as e:
        log.warning(f"Qdrant search failed: {e}")
        return []


def find_duplicates(content: str, threshold: float = 0.85) -> list[dict]:
    return search(content, limit=3, score_threshold=threshold)


def delete_memory(mid: str) -> bool:
    client = _get_client()
    if client is None:
        return False
    try:
        from qdrant_client.models import Filter, FieldCondition, MatchValue
        client.delete(
            COLLECTION,
            points_selector=Filter(must=[
                FieldCondition(key="mid", match=MatchValue(value=mid))
            ]),
        )
        return True
    except Exception as e:
        log.warning(f"Qdrant delete failed: {e}")
        return False


def get_collection_info() -> dict:
    client = _get_client()
    if client is None:
        return {"available": False}
    try:
        info = client.get_collection(COLLECTION)
        return {
            "available": True,
            "points": info.points_count,
            "vector_size": info.config.params.vectors.size,
            "embedding_model": EMBEDDING_MODEL,
            "status": str(info.status),
        }
    except Exception as e:
        return {"available": False, "error": str(e)}
