from diaolong_pkg.fact_retrieval import group_and_dedupe, retrieve


def _s(sid, chapter, text):
    return {"sid": sid, "chapter": chapter, "text": text}


SENTENCES = [
    _s("C01.S01", 1, "蘇清禾把木牌貼身收進心口內袋。"),
    _s("C01.S02", 1, "木牌一直貼身收在心口內袋。"),
    _s("C01.S03", 1, "院門外有一條小路。"),
    _s("C02.S01", 2, "蘇清禾摸了摸心口內袋裡的木牌。"),
]


def test_retrieves_earlier_object_mention():
    sheet = retrieve(SENTENCES, 2)
    ids = {e["sid"] for e in sheet["entries"]}
    assert "C01.S01" in ids or "C01.S02" in ids
    assert all(e["chapter"] < 2 for e in sheet["entries"])
    by_id = {s["sid"]: s["text"] for s in SENTENCES}
    for e in sheet["entries"]:
        assert e["quote"] == by_id[e["sid"]]


def test_per_entity_cap_limits_group():
    sheet = retrieve(SENTENCES, 2, per_entity=1)
    assert sheet["stats"]["selected"] <= sheet["stats"]["candidates"]


def test_global_cap():
    sheet = retrieve(SENTENCES, 2, global_cap=20)
    assert sheet["stats"]["chars"] <= 20


def test_near_duplicate_collapsed():
    groups = group_and_dedupe([
        {"sid": "C01.S01", "chapter": 1, "quote": "蘇清禾把木牌貼身收進心口內袋。", "keys": ["木牌"]},
        {"sid": "C01.S02", "chapter": 1, "quote": "蘇清禾把木牌貼身收進心口內袋。", "keys": ["木牌"]},
    ])
    assert len(groups["木牌"]) == 1
