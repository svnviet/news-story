import pytest

from pipeline.geocoding.geo_resolver import GeoResolver


@pytest.mark.parametrize("text", [
    "Sau đó, người dân miền Nam đến trụ sở.",
    "Cần can thiệp sớm, theo trang vnexpress.net dot com.",
    "Che chắn vườn sen và lao động an toàn.",
])
def test_ordinary_words_are_not_countries(text):
    assert not [m for m in GeoResolver().find_mentions(text) if m["type"] == "COUNTRY"]


def test_country_names_and_curated_codes_still_resolve():
    found = GeoResolver().find_mentions("USA, Canada và Saudi Arabia ký thỏa thuận tại Việt Nam.")
    assert {"US", "CA", "SA", "VN"} <= {m["country_code"] for m in found}
