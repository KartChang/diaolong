"""0.15.0-dev：故事日帳、相對時間、姓氏稱呼來源、年齡年數、場景位置、大綱揭曉時程。全部使用合成文本。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from diaolong_pkg import continuity_v15 as cv
from diaolong_pkg import novel
from diaolong_pkg.bible import load_bible
from diaolong_pkg.novel import NovelContext


def chapters_from(texts):
    out = []
    for i, t in enumerate(texts, start=1):
        paras = [p.strip() for p in t.strip().split("\n\n") if p.strip()]
        if paras and paras[0].startswith("#"):
            paras = paras[1:]
        out.append({"seq": i, "chapter_title": f"第{i}章", "paragraphs": paras, "rating": "", "warnings": ""})
    return out


def ctx_for(texts, bible=None):
    ctx = NovelContext(chapters_from(texts), packet_mode="unified", bible=bible)
    ctx.is_active = lambda s: True
    return ctx


def codes(diags, code):
    return [d for d in diags if d.code == code]


class DayLedgerTests(unittest.TestCase):
    def test_paragraph_level_day_markers(self):
        chs = chapters_from([
            "# 第1章\n\n清晨，她出門。\n\n夜裡下了雨。",
            "# 第2章\n\n次日清晨，雨停了。",
            "# 第3章\n\n第三日清晨，她打掃院子。",
            "# 第4章\n\n午後，客人離開。\n\n第五日清晨，她去了河邊。\n\n送走客人後，整個第五日下午，她都在補籬笆。",
            "# 第5章\n\n入夜後，院子很靜。\n\n第六日破曉，晨風微冷。",
        ])
        led = cv.build_day_ledger(chs)
        self.assertEqual(led[(1, 1)]["day"], 1)
        self.assertEqual(led[(2, 1)]["day"], 2)
        self.assertEqual(led[(3, 1)]["day"], 3)
        self.assertEqual(led[(4, 1)]["day"], 3)  # 沒有換日標記，沿用前一日
        self.assertEqual(led[(4, 2)]["day"], 5)
        self.assertEqual(led[(5, 1)]["day"], 5)
        self.assertEqual(led[(5, 2)]["day"], 6)


REL_BASE = [
    "# 第1章\n\n清晨，她抵達小鎮。",
    "# 第2章\n\n次日清晨，她去集市。",
    "# 第3章\n\n第三日清晨，她在屋後翻出一小畦地，把青菜種子撒了下去。",
    "# 第4章\n\n第四日午後，她在院裡曬藥材。\n\n第五日清晨，她去河邊挑水。",
    "# 第5章\n\n入夜後，院子裡靜悄悄的。\n\n野豬夜裡闖進來，踩過她{word}剛翻好、才冒出嫩芽的那畦青菜地。\n\n第六日破曉，她看著一片狼藉。",
]


class RelativeTimeTests(unittest.TestCase):
    def test_wrong_relative_word_is_flagged(self):
        texts = [t.replace("{word}", "昨日") for t in REL_BASE]
        diags = codes(cv.check_reltime_day(ctx_for(texts)), "N-RELTIME-DAY")
        self.assertEqual(len(diags), 1, "第 5 日夜裡說「昨日」翻地，實際是第 3 日翻的")

    def test_correct_relative_word_is_not_flagged(self):
        texts = [t.replace("{word}", "前日") for t in REL_BASE]
        # 第 5 日的「前日」＝第 3 日，正確
        self.assertEqual(codes(cv.check_reltime_day(ctx_for(texts)), "N-RELTIME-DAY"), [])


NAME_BASE = [
    "# 第1章\n\n沈玉蘭在堂前簽了契書，轉身離開。她沿著河堤走了很久，傍晚才到渡口。",
    "# 第2章\n\n次日清晨，沈玉蘭打開院門。門外站著一位挑擔的婦人。\n\n「姑娘，要買針線嗎？」婦人笑著問。沈玉蘭搖搖頭。\n\n婦人姓周，大家都叫她周大嬸。周大嬸挑著擔子走遠了。",
    "# 第3章\n\n第三日上午，沈玉蘭在院裡曬穀。周大嬸又從門口經過，停下腳步。\n\n「{addr}，今天天氣真好。」周大嬸笑道。沈玉蘭點點頭，繼續翻曬穀子。",
]


class SurnameProvenanceTests(unittest.TestCase):
    def test_surname_without_source_flagged(self):
        texts = [t.replace("{addr}", "沈姑娘") for t in NAME_BASE]
        diags = codes(cv.check_surname_provenance(ctx_for(texts)), "N-KNOW-SURNAME")
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0].meta.get("target"), "沈玉蘭")

    def test_surname_after_introduction_ok(self):
        texts = [t.replace("{addr}", "沈姑娘") for t in NAME_BASE]
        texts[1] += "\n\n「我叫沈玉蘭，剛搬來這裡。」她對婦人說。"
        self.assertEqual(codes(cv.check_surname_provenance(ctx_for(texts)), "N-KNOW-SURNAME"), [])

    def test_plain_address_ok(self):
        texts = [t.replace("{addr}", "姑娘") for t in NAME_BASE]
        self.assertEqual(codes(cv.check_surname_provenance(ctx_for(texts)), "N-KNOW-SURNAME"), [])


OUTLINE = """# 《渡口》作品大綱

## 三、主要角色設定
1. **沈玉蘭（主角）**：{age}，渡口藥鋪的年輕掌櫃。
2. **周大嬸（鄰居）**：五十歲，賣針線的婦人。
"""

AGE_TEXT = [
    "# 第1章\n\n清晨，沈玉蘭坐在藥鋪裡。周大嬸提著針線籃走進來。",
    "# 第2章\n\n次日午後，周大嬸說起舊事：「大概十二年前吧，有位姓沈的娘子搬來渡口，懷裡抱著個剛會走路的小娃兒。」\n\n「後來過了三年，那孩子長到四五歲，常在碼頭邊玩水。」周大嬸嘆了口氣。沈玉蘭低頭沒有說話。",
]


class AgeSpanTests(unittest.TestCase):
    def _bible(self, age):
        d = tempfile.mkdtemp()
        Path(d, "outline.md").write_text(OUTLINE.replace("{age}", age), "utf-8")
        return load_bible(d)

    def test_age_conflicts_with_bible(self):
        b = self._bible("十八歲")
        self.assertEqual([c.get("age") for c in b["characters"] if c["name"] == "沈玉蘭"], [18])
        diags = codes(cv.check_age_span(ctx_for(AGE_TEXT, b)), "N-AGE-SPAN")
        self.assertEqual(len(diags), 1)

    def test_age_consistent_with_bible(self):
        b = self._bible("十三歲")
        self.assertEqual(codes(cv.check_age_span(ctx_for(AGE_TEXT, b)), "N-AGE-SPAN"), [])


SPACE_INSIDE = [
    "# 第1章\n\n夜裡，沈玉蘭沒有點燈，把前門和後門都插上門閂。",
    "# 第2章\n\n次日夜裡，兩個黑影翻過籬笆。\n\n「去那邊引開他們。」沈玉蘭低聲說，輕輕推開廚房的木窗。\n\n窗外的人忽然甩出兩枚飛鏢，一左一右封住沈玉蘭退回屋內的路。\n\n她來不及多想，翻身從後門衝了出去，把手裡的灰撒向來人。",
]
SPACE_OUTSIDE = [
    "# 第1章\n\n夜裡，沈玉蘭沒有點燈。",
    "# 第2章\n\n次日夜裡，兩個黑影翻過籬笆。\n\n沈玉蘭走出廚房，站在後院裡看著籬笆。\n\n窗外的人忽然甩出兩枚飛鏢，一左一右封住沈玉蘭退回屋內的路。\n\n她側身避開，退到牆角。",
]


class SpatialTests(unittest.TestCase):
    def test_inside_but_retreat_into_house(self):
        diags = codes(cv.check_spatial(ctx_for(SPACE_INSIDE)), "N-SPACE-CONT")
        self.assertEqual(len(diags), 1)

    def test_outside_retreat_ok(self):
        self.assertEqual(codes(cv.check_spatial(ctx_for(SPACE_OUTSIDE)), "N-SPACE-CONT"), [])


FORESHADOW = """# 伏筆帳

| 坑編號 | 伏筆內容（坑） | 埋設章 | 揭曉章（補坑） | 狀態 |
|---|---|---|---|---|
| AB-01 | 渡口老屋門柱上的刻痕。揭曉時，沈玉蘭得知自己幼年曾隨母親暫住渡口，刻痕是母親替她量身高所留。 | 第 1 章 | 第 30 章 | 已埋 |
"""
REVEAL_EARLY = [
    "# 第1章\n\n沈玉蘭在門柱上看到幾道刻痕。",
    "# 第2章\n\n次日夜裡，她把線索串了一遍。母親根本不是病死的，母親曾在這座渡口親手把她養到五歲。",
]
REVEAL_HINT = [
    "# 第1章\n\n沈玉蘭在門柱上看到幾道刻痕。",
    "# 第2章\n\n次日夜裡，她摸著門柱上的刻痕，心裡疑惑：這會是誰刻下的呢？",
]


class RevealTimingTests(unittest.TestCase):
    def _bible(self):
        d = tempfile.mkdtemp()
        Path(d, "outline.md").write_text(OUTLINE.replace("{age}", "十八歲"), "utf-8")
        Path(d, "foreshadowing.md").write_text(FORESHADOW, "utf-8")
        return load_bible(d)

    def test_early_backstory_conclusion_flagged(self):
        b = self._bible()
        diags = cv.check_reveal_timing(ctx_for(REVEAL_EARLY, b)) + cv.check_reveal_backstory(ctx_for(REVEAL_EARLY, b))
        self.assertTrue(diags)

    def test_hint_only_not_flagged(self):
        b = self._bible()
        diags = cv.check_reveal_timing(ctx_for(REVEAL_HINT, b)) + cv.check_reveal_backstory(ctx_for(REVEAL_HINT, b))
        self.assertEqual(diags, [])

    def test_no_bible_no_reveal_check(self):
        self.assertEqual(cv.check_reveal_timing(ctx_for(REVEAL_EARLY)), [])


class PlanningFileTests(unittest.TestCase):
    def test_planning_files_are_not_chapters(self):
        d = Path(tempfile.mkdtemp())
        (d / "001.md").write_text("# 第1章\n\n正文。", "utf-8")
        (d / "002.md").write_text("# 第2章\n\n正文。", "utf-8")
        (d / "outline.md").write_text("# 大綱\n\n設定。", "utf-8")
        (d / "foreshadowing.md").write_text("# 伏筆\n\n表。", "utf-8")
        chs = novel.load_novel_chapters(d)
        self.assertEqual(len(chs), 2)


if __name__ == "__main__":
    unittest.main()
