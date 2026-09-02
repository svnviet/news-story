import html
import re
import unicodedata

from bs4 import BeautifulSoup
from domain.source_item import NormalizedText
from settings.constants import VN_STOPWORDS

from .entity_extractor import EntityExtractor


class VietnameseNormalizer:
    def __init__(self, entity_extractor: EntityExtractor | None = None):
        self.entity_extractor = entity_extractor or EntityExtractor()

    def normalize(self, text: str | None) -> NormalizedText:
        original = text or ""
        clean = BeautifulSoup(html.unescape(original), "html.parser").get_text(" ")
        clean = unicodedata.normalize("NFC", clean).lower()
        clean = re.sub(r"[^\wÀ-ỹ%$./-]+", " ", clean, flags=re.UNICODE)
        clean = re.sub(r"\s+", " ", clean).strip()
        tokens = re.findall(r"[\wÀ-ỹ]+(?:[./-][\wÀ-ỹ]+)*|%", clean, re.UNICODE)
        ascii_text = "".join(
            c
            for c in unicodedata.normalize("NFD", clean)
            if unicodedata.category(c) != "Mn"
        ).replace("đ", "d")
        return NormalizedText(
            original=original,
            normalized=clean,
            ascii=ascii_text,
            tokens=tokens,
            important_tokens=[
                token
                for token in tokens
                if token not in VN_STOPWORDS and len(token) > 1
            ],
            entities=self.entity_extractor.extract(original),
        )
