"""Embeddings: ``intfloat/multilingual-e5-small`` via sentence-transformers (SPEC §7).

e5 needs a prefix: ``passage: `` for stored chunks and ``query: `` for questions. Vectors are
L2-normalised, so cosine similarity = dot product and pgvector's ``<=>`` gives ``1 - cos``.
The model runs locally on CPU and is loaded once per process.
"""

from __future__ import annotations

import os
import threading
from functools import lru_cache
from typing import Protocol

from hotelflow.db.models import EMBEDDING_DIM

DEFAULT_MODEL = "intfloat/multilingual-e5-small"


class Embedder(Protocol):
    name: str
    dim: int

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def passage_text(section_title: str, content: str) -> str:
    """What gets embedded for a chunk: the section title gives short chunks their topic."""
    return f"{section_title}\n{content}" if section_title else content


class E5Embedder:
    def __init__(self, model_name: str | None = None, device: str = "cpu") -> None:
        from sentence_transformers import SentenceTransformer  # heavy import, load lazily

        self.name = model_name or os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL)
        self._model = SentenceTransformer(self.name, device=device)
        self.dim = int(self._model.get_embedding_dimension() or 0)
        if self.dim != EMBEDDING_DIM:
            raise ValueError(f"{self.name} gives {self.dim}-d vectors; doc_chunks needs 384")
        self._lock = threading.Lock()  # one encode at a time per process

    def _encode(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            vectors = self._model.encode(
                texts, normalize_embeddings=True, batch_size=32, show_progress_bar=False
            )
        return [list(map(float, v)) for v in vectors]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return self._encode([f"passage: {t}" for t in texts]) if texts else []

    def embed_query(self, text: str) -> list[float]:
        return self._encode([f"query: {text}"])[0]


@lru_cache(maxsize=1)
def default_embedder() -> E5Embedder:
    return E5Embedder()
