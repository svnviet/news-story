from api.routes_auto_publish import _list_templates


def test_list_templates_discovers_every_top_level_template_file():
    templates = _list_templates()
    template_ids = {t["template_id"] for t in templates}

    assert {"short-news", "impact-first", "change-first", "number-first"} <= template_ids
    # categories/ overlays are not standalone templates a schedule slot can
    # select -- the glob must not pick them up.
    assert "the-thao" not in template_ids

    short_news = next(t for t in templates if t["template_id"] == "short-news")
    assert short_news["name"]
