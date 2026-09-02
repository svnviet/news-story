"""HTTP/XML boundary for Google Trends' official Trending Now RSS feed."""

from email.utils import parsedate_to_datetime
from xml.etree import ElementTree
from urllib.parse import urlencode

import requests
from clients.dto.google_trends import GoogleTrendItem, GoogleTrendNewsItem


class GoogleTrendsClient:
    FEED_URL = "https://trends.google.com/trending/rss"
    NS = {"ht": "https://trends.google.com/trending/rss"}

    def __init__(self, *, timeout_seconds=20, session=None):
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()

    def fetch_trending(self, geo="VN") -> list[GoogleTrendItem]:
        geo = self._geo(geo)
        response = self.session.get(
            self.FEED_URL,
            params={"geo": geo},
            headers={
                "Accept": "application/rss+xml, application/xml",
                "User-Agent": "news-story/1.0",
            },
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        return self.parse_feed(response.content, geo=geo)

    @staticmethod
    def explore_url(keyword, geo="VN"):
        return f"https://trends.google.com/trends/explore?{urlencode({'q': keyword, 'geo': geo})}"

    @classmethod
    def parse_feed(cls, content: bytes | str, *, geo="VN") -> list[GoogleTrendItem]:
        root = ElementTree.fromstring(content)
        items = []
        for node in root.findall("./channel/item"):
            keyword = cls._text(node, "title")
            published = cls._text(node, "pubDate")
            if not keyword or not published:
                continue
            traffic = cls._text(node, "ht:approx_traffic")
            news_items = []
            for news in node.findall("ht:news_item", cls.NS):
                title = cls._text(news, "ht:news_item_title")
                url = cls._text(news, "ht:news_item_url")
                if title and url:
                    news_items.append(
                        GoogleTrendNewsItem(
                            title=title,
                            url=url,
                            source=cls._text(news, "ht:news_item_source") or None,
                            snippet=cls._text(news, "ht:news_item_snippet"),
                            picture_url=cls._text(news, "ht:news_item_picture") or None,
                        )
                    )
            items.append(
                GoogleTrendItem(
                    keyword=keyword,
                    geo=cls._geo(geo),
                    approx_traffic=traffic or None,
                    approx_traffic_value=cls._traffic_value(traffic),
                    started_at=parsedate_to_datetime(published),
                    picture_url=cls._text(node, "ht:picture") or None,
                    picture_source=cls._text(node, "ht:picture_source") or None,
                    news_items=news_items,
                )
            )
        return items

    @classmethod
    def _text(cls, node, path):
        value = node.findtext(path, default="", namespaces=cls.NS)
        return value.strip() if value else ""

    @staticmethod
    def _traffic_value(value):
        normalized = (value or "").strip().upper().replace(",", "")
        digits = "".join(
            character
            for character in normalized
            if character.isdigit() or character == "."
        )
        if not digits:
            return 0
        multiplier = (
            1_000_000 if "M" in normalized else 1_000 if "K" in normalized else 1
        )
        return int(float(digits) * multiplier)

    @staticmethod
    def _geo(value):
        geo = str(value).strip().upper()
        if len(geo) != 2 or not geo.isalpha():
            raise ValueError("geo must be a two-letter country code")
        return geo
