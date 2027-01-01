from diaolong_pkg.fact_sheet import build_fact_sheet, classify, extract_entries, render_entry


def _s(sid, chapter, text):
    return {"sid": sid, "chapter": chapter, "text": text}


SENTENCES = [
    _s("C01.S01", 1, "她說：「這本簿子的第一頁是地圖。」"),
    _s("C01.S02", 1, "昨天傍晚，他把鑰匙放在抽屜裡。"),
    _s("C01.S03", 1, "風吹過屋簷。"),
    _s("C01.S04", 1, "她名叫阿青，小名青兒。"),
    _s("C01.S05", 1, "讀心只能在肢體接觸時聽見。"),
    _s("C02.S01", 2, "阿青翻開簿子，第一頁寫著日期。"),
    _s("C02.S02", 2, "鑰匙還在抽屜裡。"),
]


def test_classify_kinds():
    assert "speech" in classify(SENTENCES[0]["text"])
    assert "ordinal" in classify(SENTENCES[0]["text"])
    assert "time" in classify(SENTENCES[1]["text"])
    assert "object" in classify(SENTENCES[1]["text"])
    assert "name" in classify(SENTENCES[3]["text"])
    assert "ability" in classify(SENTENCES[4]["text"])
    assert classify(SENTENCES[2]["text"]) == []


def test_only_preceding_chapters_and_verbatim_quote():
    entries = extract_entries(SENTENCES, 2)
    assert [e["sid"] for e in entries] == ["C01.S01", "C01.S02", "C01.S04", "C01.S05"]
    by_id = {s["sid"]: s["text"] for s in SENTENCES}
    for e in entries:
        assert e["quote"] == by_id[e["sid"]]
        assert e["sid"] in render_entry(e)


def test_selection_cap_and_determinism():
    a = build_fact_sheet(SENTENCES, 2, cap_chars=1500)
    b = build_fact_sheet(SENTENCES, 2, cap_chars=1500)
    assert a == b
    assert a["entries"]
    small = build_fact_sheet(SENTENCES, 2, cap_chars=20)
    assert small["stats"]["chars"] <= 20
    assert small["stats"]["token_estimate"] == round(small["stats"]["chars"] * 2.58)


def test_first_chapter_has_no_preceding_entries():
    sheet = build_fact_sheet(SENTENCES, 1)
    assert sheet["entries"] == []
