from unittest.mock import Mock, patch

import requests

from clients import NewsCollectionClient

client = NewsCollectionClient("https://vimob.sbs")


def test_known_slug_is_used_without_a_network_call():
    with patch("clients.news_collection_client.requests.head") as head:
        assert client.landing_url("sha256:abc", "gia-vang-hom-nay") == "https://vimob.sbs/news/gia-vang-hom-nay"
    head.assert_not_called()


def test_slug_is_resolved_from_the_301_location():
    response = Mock(status_code=301, headers={"Location": "/news/gia-vang-hom-nay"})
    with patch("clients.news_collection_client.requests.head", return_value=response):
        assert client.landing_url("sha256:abc") == "https://vimob.sbs/news/gia-vang-hom-nay"


def test_falls_back_to_the_key_url_when_unreachable():
    with patch("clients.news_collection_client.requests.head", side_effect=requests.ConnectionError):
        assert client.landing_url("sha256:abc") == "https://vimob.sbs/news/sha256:abc"
