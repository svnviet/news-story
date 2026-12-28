"""3. Semantic Intelligence: embeddings and similarity. Off unless a model is set."""


class SemanticUnavailable(RuntimeError):
    pass


class SemanticService:
    def __init__(self, model_name: str = "", loader=None):
        self.model_name, self._loader, self._model = model_name, loader, None

    def _encoder(self):
        if self._model is None:
            if not self.model_name:
                raise SemanticUnavailable("no embedding model configured")
            try:
                if self._loader is None:
                    from sentence_transformers import SentenceTransformer
                    self._loader = SentenceTransformer
                self._model = self._loader(self.model_name)
            except ImportError as exc:
                raise SemanticUnavailable("sentence-transformers is not installed") from exc
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self._encoder().encode(texts, normalize_embeddings=True)
        return [[float(x) for x in vector] for vector in vectors]

    def similarity(self, left: str, right: str) -> float:
        a, b = self.embed([left, right])
        return sum(x * y for x, y in zip(a, b))
