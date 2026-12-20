"""Optional embedding evidence for title similarity.

Disabled unless SI_EMBEDDING_MODEL names a sentence-transformers model (for
example a multilingual one). The dependency is imported lazily so the service
runs unchanged without it. A provider only needs ``similarity(a, b) -> float``.
"""

from functools import lru_cache

from settings.config import EMBEDDING_MODEL


class SentenceTransformerProvider:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # lazy, optional

        self.model = SentenceTransformer(model_name)
        self._embed = lru_cache(maxsize=8192)(self._embed_uncached)

    def _embed_uncached(self, text: str):
        return self.model.encode(text, normalize_embeddings=True)

    def similarity(self, left: str, right: str) -> float:
        if not left or not right:
            return 0.0
        return float(self._embed(left) @ self._embed(right))


_default = None
_default_loaded = False


def get_default_provider():
    """None when no model is configured or the dependency is missing."""
    global _default, _default_loaded
    if not _default_loaded:
        _default_loaded = True
        if EMBEDDING_MODEL:
            try:
                _default = SentenceTransformerProvider(EMBEDDING_MODEL)
            except Exception:  # missing package / model: fall back to no evidence
                _default = None
    return _default
