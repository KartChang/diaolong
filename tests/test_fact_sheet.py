from diaolong_pkg.fact_sheet import (
    annotate,
    build_fact_sheet,
    classify,
    extract_entries,
    render_entry,
)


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

QUOTE = [
    _s("C01.S01", 1, "女人問，「你剛才說，頁是被換掉的。"),
    _s("C01.S02", 1, "換，總要有東西換過去。」"),
    _s("C02.S01", 2, "「換，總要有東西換過去。」"),
    _s("C02.S02", 2, "許停說，這句話你昨晚說過。"),
]


def test_classify_kinds():
    assert "speech" in classify(SENTENCES[0]["text"])
    assert "ordinal" in classify(SENTENCES[0]["text"])
    assert "time" in classify(SENTENCES[1]["text"])
    assert "object" in classify(SENTENCES[1]["text"])
    assert "name" in classify(SENTENCES[3]["text"])
    assert "ability" in classify(SENTENCES[4]["text"])
    assert classify(SENTENCES[2]["text"]) == []


def test_v1_only_preceding_and_verbatim():
    entries = extract_entries(SENTENCES, 2, version=1)
    assert [e["sid"] for e in entries] == ["C01.S01", "C01.S02", "C01.S04", "C01.S05"]
    by_id = {s["sid"]: s["text"] for s in SENTENCES}
    for e in entries:
        assert e["quote"] == by_id[e["sid"]]


def test_quote_continuation_is_speech():
    rows = annotate(QUOTE)
    assert rows[1]["speech"] is True
    entries = extract_entries(QUOTE, 2, version=2)
    ids = [e["sid"] for e in entries]
    assert "C01.S02" in ids
    cont = next(e for e in entries if e["sid"] == "C01.S02")
    assert cont["quote"] == QUOTE[1]["text"]
    assert cont.get("quote_group") == "C01.S01"


def test_repeated_line_selected_with_its_opening():
    sheet = build_fact_sheet(QUOTE, 2, cap_chars=1500, version=2)
    ids = {e["sid"] for e in sheet["entries"]}
    assert "C01.S01" in ids and "C01.S02" in ids


def test_cap_and_determinism():
    a = build_fact_sheet(SENTENCES, 2, cap_chars=1500)
    b = build_fact_sheet(SENTENCES, 2, cap_chars=1500)
    assert a == b
    small = build_fact_sheet(SENTENCES, 2, cap_chars=20)
    assert small["stats"]["chars"] <= 20


def test_first_chapter_empty():
    assert build_fact_sheet(SENTENCES, 1)["entries"] == []


def test_render_keeps_quote():
    e = {"sid": "C01.S02", "kinds": ["speech"], "speaker": "女人", "quote": "換，總要有東西換過去。」"}
    line = render_entry(e)
    assert e["quote"] in line and "C01.S02" in line
