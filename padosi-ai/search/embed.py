"""Embedding backends: OpenAI-compatible /embeddings (when EMBED_API_KEY is set) or local fastembed."""
from __future__ import annotations

import httpx

import config


class OpenAIEmbedder:
    def __init__(self) -> None:
        self.name = f"openai:{config.EMBED_MODEL}"
        self._client = httpx.Client(
            base_url=config.EMBED_BASE_URL,
            headers={"Authorization": f"Bearer {config.EMBED_API_KEY}"},
            timeout=60,
        )

    def _embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 128):
            r = self._client.post("/embeddings", json={"model": config.EMBED_MODEL, "input": texts[i:i + 128]})
            r.raise_for_status()
            data = sorted(r.json()["data"], key=lambda d: d["index"])
            out.extend(d["embedding"] for d in data)
        return out

    def embed_docs(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text])[0]


class LocalEmbedder:
    BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self.name = f"fastembed:{config.LOCAL_EMBED_MODEL}"
        self._model = TextEmbedding(model_name=config.LOCAL_EMBED_MODEL)
        self._is_bge = "bge" in config.LOCAL_EMBED_MODEL.lower()

    def embed_docs(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(texts, batch_size=64)]

    def embed_query(self, text: str) -> list[float]:
        q = self.BGE_QUERY_PREFIX + text if self._is_bge else text
        return next(iter(self._model.embed([q]))).tolist()


_EMBEDDER = None


def get_embedder():
    global _EMBEDDER
    if _EMBEDDER is None:
        _EMBEDDER = OpenAIEmbedder() if config.EMBED_API_KEY else LocalEmbedder()
    return _EMBEDDER
