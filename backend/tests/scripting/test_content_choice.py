from pipeline.scripting.script_context_builder import ScriptContextBuilder
from pipeline.scripting.content_choice import TemplateChooser, must_tell_first


def fact(fact_id, sentence):
    return {"fact_id": fact_id, "sentence": sentence, "priority": {"score": 0.6}}


def test_a_thin_cluster_is_told_short():
    assert TemplateChooser().choose("phap-luat", 8) == "short-news-45s"


def test_a_rich_cluster_is_told_long_in_the_way_of_its_category():
    chooser = TemplateChooser()
    assert chooser.choose("phap-luat", 40) == "legal-long"
    assert chooser.choose("chinh-sach", 40) == "policy-long"
    assert chooser.choose("xa-hoi", 40) == "long-news"


def test_a_sentence_pointing_back_at_an_earlier_article_loses_main_event():
    back = fact("fact_001", "Liên quan vụ hóa đơn khống như đã thông tin, Công an đang mở rộng vụ án.")
    plain = fact("fact_002", "Công an đã khởi tố sáu người trong vụ hóa đơn khống.")
    score = ScriptContextBuilder._main_event_score
    assert score(plain, "Vụ hóa đơn khống", False, 4.0) > score(back, "Vụ hóa đơn khống", False, 4.0)


def test_the_outcome_is_moved_ahead_of_the_cap():
    facts = [
        fact("a", "Thành giao việc cho con."),
        fact("b", "Công an đã khởi tố sáu bị can."),
        fact("c", "Ông Vinh bị bắt tạm giam."),
    ]
    ordered = must_tell_first(facts[:1], facts, ScriptContextBuilder._normalize)
    assert [f["fact_id"] for f in ordered] == ["b", "c", "a"]


def test_a_new_kind_of_news_is_only_a_new_template_file(tmp_path):
    (tmp_path / "general.yaml").write_text("use_for: {}\n", encoding="utf-8")
    (tmp_path / "sport.yaml").write_text("use_for: {categories: [the-thao]}\n", encoding="utf-8")
    (tmp_path / "manual.yaml").write_text("name: only by id\n", encoding="utf-8")
    chooser = TemplateChooser(tmp_path)

    assert chooser.choose("the-thao", 5) == "sport"
    assert chooser.choose("thoi-su", 5) == "general"


def test_shipped_templates_give_every_cluster_exactly_one_choice():
    for category_id in (None, "phap-luat", "chinh-sach", "the-thao"):
        for fact_count in (0, 29, 30, 500):
            TemplateChooser().choose(category_id, fact_count)
