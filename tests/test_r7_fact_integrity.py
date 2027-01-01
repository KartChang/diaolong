"""Synthetic regression checks for evidence integrity, no network or model needed."""
from diaolong_pkg.fact_retrieval import retrieve, target_keys, select_policy
from diaolong_pkg.fact_sheet import build_fact_sheet, render_entry


def _row(chapter, n, text):
    return dict(chapter=chapter, sid=f"C{chapter:02d}.S{n:02d}", text=text)


def _story(*texts):
    return [_row(i, 1, t) for i, t in enumerate(texts,1)]


def _ids(sheet):
    return [e["sid"] for e in sheet["entries"]]


def test_changed_quantity():
    rows = _story("交給碼頭的同一只木盒內，一共存放了12枚銅錢。",
                  "交給碼頭的同一只木盒內，一共存放了21枚銅錢。", "木盒。")
    assert _ids(retrieve(rows,3)) == ["C01.S01", "C02.S01"]


def test_changed_side():
    t = "值班員在門口親自確認靠牆的那只木盒仍然放在左側抽屜裡。"
    assert _ids(retrieve(_story(t,t.replace("左","右"),"木盒。"),3)) == ["C01.S01","C02.S01"]


def test_negation():
    t = "他當晚親口向守門人保證自己已經把那只木盒轉交給掌櫃保管。"
    assert _ids(retrieve(_story(t,t.replace("已經","沒有"),"木盒。"),3)) == ["C01.S01","C02.S01"]


def test_no_future_in_v3():
    rows = _story("石墨原本不打算離開。","那張紙上只寫著石墨。","石墨把筆放下。","石墨從門邊走了過去。")
    assert retrieve(rows,2)==retrieve(rows[:2],2)
    assert target_keys(rows,2)==target_keys(rows[:2],2)


def test_no_future_in_v2():
    rows = _story("石墨說：「不能出門。」","今日的事與石墨有關。","石墨把筆放下。","石墨從門邊走了過去。")
    assert build_fact_sheet(rows,2)==build_fact_sheet(rows[:2],2)


def test_source_order_under_cap():
    rows = [_row(1,99,"掌櫃打開木盒。"),_row(1,100,"她把木盒交給門房。"),_row(2,1,"木盒。")]
    for cap in [None,200]:
        assert _ids(retrieve(rows,2,global_cap=cap)) == ["C01.S99","C01.S100"]


def test_direct_selection_without_source_map():
    rows=[dict(sid=f"C01.S{i:02d}",quote="示例",chapter=1,kinds=["ref"]) for i in [99,100]]
    out,_=select_policy({"key":rows},["key"])
    assert out==rows


def _dialogue():
    return [_row(1,1,"小周說：「別問。"),_row(1,2,"鎖匙和木盒都在西邊。」"),_row(2,1,"他打開木盒。")]


def test_speaker_and_continuation_together():
    rows=_dialogue()
    result=retrieve(rows,2,per_entity=1)
    assert _ids(result)==["C01.S01","C01.S02"]
    assert all(r["text"]==e["quote"] for r,e in zip(rows,result["entries"]))
    assert result["stats"]["quote_context_added"]==1


def test_no_half_quote_when_budget_too_small():
    rows=_dialogue()
    need=sum(len(render_entry(e))+1 for e in retrieve(rows,2)["entries"])
    result=retrieve(rows,2,global_cap=need-1)
    assert not result["entries"]
    assert result["stats"]["quote_units_over_budget"]==1
    assert len(retrieve(rows,2,global_cap=need)["entries"])==2


def test_nested_quote():
    rows=[_row(1,1,"守門人說：「你先聽。"),_row(1,2,"他那句『不准開』我還記得。"),
          _row(1,3,"木盒另放了。」"),_row(2,1,"打開木盒。")]
    assert _ids(retrieve(rows,2))==["C01.S01","C01.S02","C01.S03"]


def test_later_repetition_preserves_return_to_state():
    rows=_story("木盒已封。","木盒開封受檢。","木盒已封。","木盒。")
    assert _ids(retrieve(rows,4))==["C01.S01","C02.S01","C03.S01"]
    assert _ids(retrieve(rows,4,per_entity=2))==["C01.S01","C03.S01"]


def test_neighbours_do_not_cross_chapter():
    rows=_story("前章的尾聲。","木盒已封。","木盒。")
    assert _ids(retrieve(rows,3,neighbours=True))==["C02.S01"]


def test_duplicate_sid_rejected():
    rows=_dialogue()
    rows[1]["sid"]=rows[0]["sid"]
    try:
        retrieve(rows,2)
    except ValueError:
        return
    raise AssertionError("duplicate id must fail")


def test_exact_char_cap_including_tags():
    rows=_dialogue()
    for n in range(120):
        result=retrieve(rows,2,global_cap=n)
        assert result["stats"]["chars"]==sum(len(render_entry(e))+1 for e in result["entries"])
        assert result["stats"]["chars"]<=n
        assert len(result["entries"]) in (0,2)
