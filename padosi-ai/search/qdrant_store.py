"""Qdrant client factory (server via QDRANT_URL, or embedded local mode via QDRANT_PATH)."""
import warnings

from qdrant_client import QdrantClient

import config


def client() -> QdrantClient:
    if config.QDRANT_PATH and not config.QDRANT_URL:
        return QdrantClient(path=config.QDRANT_PATH)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return QdrantClient(url=config.QDRANT_URL, api_key=config.QDRANT_API_KEY, timeout=30,
                            check_compatibility=False)


def point_id(merchant_id: str) -> int:
    return int(merchant_id.lstrip("M"))
