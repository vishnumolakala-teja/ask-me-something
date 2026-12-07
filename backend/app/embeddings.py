from collections.abc import Sequence
from functools import lru_cache
from math import isfinite
from threading import Lock
from typing import Protocol


class Embedder(Protocol):
    identity: str

    def offsets(self, text: str) -> Sequence[tuple[int, int]]: ...
    def documents(self, texts: list[str]) -> list[list[float]]: ...
    def query(self, text: str) -> list[float]: ...


class BGE:
    dimension = 384
    prefix = "Represent this sentence for searching relevant passages: "

    def __init__(self, name: str, revision: str):
        self.identity = f"{name}@{revision}"
        self.name = name
        self.revision = revision
        self._model = None
        self._lock = Lock()

    @property
    def model(self):
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(
                    self.name, revision=self.revision, device="cpu", trust_remote_code=False
                )
            return self._model

    def offsets(self, text: str) -> list[tuple[int, int]]:
        return self.model.tokenizer(
            text, add_special_tokens=False, return_offsets_mapping=True, verbose=False
        )["offset_mapping"]

    def documents(self, texts: list[str]) -> list[list[float]]:
        vectors = self.model.encode(texts, batch_size=8, normalize_embeddings=True).tolist()
        if len(vectors) != len(texts) or any(
            len(vector) != self.dimension or not all(isfinite(x) for x in vector)
            for vector in vectors
        ):
            raise ValueError("Invalid embedding response")
        return vectors

    @lru_cache(maxsize=128)
    def query(self, text: str) -> list[float]:
        return self.documents([self.prefix + text])[0]
