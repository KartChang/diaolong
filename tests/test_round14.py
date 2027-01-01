"""Round 14 unit tests:
1. Fixed-attribute cross-chapter conflict detection (N-H4-FIXED-TRAIT) without cue words
2. State-change event cancellation (burned/rebuilt/replaced)
3. Entity alias normalization & disambiguation (清河縣 / 清河渡口 / 清河幫)
4. Left/right permanent feature conflict detection
5. Dual-queue separation (hard vs soft independent budgets)
6. Relative-time story-day normalization (昨晚 / 前兩夜 / N天前)
7. Exclusion-evidence enforcement in verify_and_merge_ai_responses
8. Miss-diagnosis classifier (not_retrieved vs retrieved_but_misjudged)
9. Comic (CM-FIXED-TRAIT) and Animation (AN-FIXED-TRAIT) cross-panel/shot fixed-attribute checks
10. v13 field-bug regressions & scripts/fetch_aimake.py HTML parser
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import diaolong_pkg
from diaolong_pkg.anim import check_an_fixed_trait
from diaolong_pkg.comic import check_cm_fixed_trait
from diaolong_pkg.core import AIRequest, content_hash, verify_and_merge_ai_responses
from diaolong_pkg.eval_utils import classify_misses
from diaolong_pkg.novel import (
    NovelContext,
    check_cont_firsttime,
    check_h4_fixed_trait,
    check_h4_reltime,
    check_h6_warn,
    check_logic_num,
    classify_candidate_queue,
)
from modules_draft.ledger.checkers import run_continuity_checks
from modules_draft.ledger.extractor import _canonical_entity_name, extract_chapter
from modules_draft.ledger.retrieval import ParagraphIndex
from modules_draft.ledger.schema import StoryLedger
from scripts.fetch_aimake import parse_chapter_html


def _ch(seq: int, paras: list[str], *, title: str = "", rating: str = "", warnings: str = "") -> dict:
    return {
        "seq": seq,
        "chapter_no": seq,
        "chapter_title": title or f"第{seq}章",
        "work_title": "測試作品",
        "rating": rating,
        "warnings": warnings,
        "paragraphs": paras,
    }


class TestRound14(unittest.TestCase):
    def test_fixed_trait_long_range_without_cues(self):
        # Ch.1 says bakery back door is wood; Ch.60 says glass with NO "之前/上次" cue
        chapters = [_ch(1, ["烘焙坊的後門是木門，門板有些斑駁。"])]
        for s in range(2, 60):
            chapters.append(_ch(s, [f"第{s}章，主角照常在街上巡邏，沒有特別的事發生。"]))
        chapters.append(_ch(60, ["主角推開烘焙坊那扇玻璃後門，走進了廚房。"]))

        ctx = NovelContext(chapters, active_seqs={60})
        led = StoryLedger(work_id="t14-door")
        for c in chapters:
            extract_chapter(led, c)
        ctx._ledger = led

        _, reqs = check_h4_fixed_trait(ctx)
        self.assertTrue(any(r.check_code == "N-H4-FIXED-TRAIT" and "烘焙坊後門" in r.span and "Ch.1" in r.span and "Ch.60" in r.span for r in reqs))

    def test_state_change_event_cancels_fixed_trait_conflict(self):
        chapters = [
            _ch(1, ["烘焙坊的後門是木門，門板有些斑駁。"]),
            _ch(30, ["半夜一場大火，烘焙坊後門被火燒毀，老闆隔天請人重建。"]),
            _ch(60, ["主角推開烘焙坊那扇玻璃後門，走進了廚房。"]),
        ]
        ctx = NovelContext(chapters, active_seqs={60})
        led = StoryLedger(work_id="t14-door-rebuilt")
        for c in chapters:
            extract_chapter(led, c)
        ctx._ledger = led

        _, reqs = check_h4_fixed_trait(ctx)
        self.assertEqual(reqs, [])
        self.assertGreaterEqual(getattr(ctx, "_fixed_trait_cancelled", 0), 1)

    def test_entity_alias_and_disambiguation(self):
        # Distinguishing suffixes must NOT collapse into 「清河」
        self.assertEqual(_canonical_entity_name("清河縣"), "清河縣")
        self.assertEqual(_canonical_entity_name("清河渡口"), "清河渡口")
        self.assertEqual(_canonical_entity_name("清河上游"), "清河上游")
        self.assertEqual(_canonical_entity_name("清河幫"), "清河幫")
        self.assertEqual(len({_canonical_entity_name(x) for x in ("清河縣", "清河渡口", "清河上游", "清河幫")}), 4)
        # Possessive & demonstrative modifiers normalize to same canonical entity
        self.assertEqual(_canonical_entity_name("那扇烘焙坊的後門"), "烘焙坊後門")
        self.assertEqual(_canonical_entity_name("烘焙坊後門"), "烘焙坊後門")

    def test_left_right_fixed_trait_conflict(self):
        chapters = [
            _ch(1, ["沈烈抬起左手，左手掌心有一道舊疤痕。"]),
            _ch(20, ["沈烈伸出右手，右手掌心有一道舊疤痕。"]),
        ]
        ctx = NovelContext(chapters, active_seqs={20})
        led = StoryLedger(work_id="t14-lr")
        for c in chapters:
            extract_chapter(led, c)
        ctx._ledger = led
        _, reqs = check_h4_fixed_trait(ctx)
        self.assertTrue(any(r.check_code == "N-H4-FIXED-TRAIT" and "left_right" in r.span for r in reqs))

    def test_dual_queue_separation_protects_hard_budget(self):
        self.assertEqual(classify_candidate_queue("N-H4-FIXED-TRAIT"), "hard")
        self.assertEqual(classify_candidate_queue("N-R2-FLUENCY"), "soft")
        self.assertEqual(classify_candidate_queue("N-R3-RESTATE"), "soft")

        paras = [f"第{i}段，林清霜站在廊下看著雨勢。" for i in range(1, 35)]
        ctx = NovelContext([_ch(1, paras)], active_seqs={1}, packet_mode="unified", enable_plugins=False)
        ctx._rule_diagnostics = []
        reqs = []
        # 30 soft cues + 1 hard fixed-trait candidate
        for i in range(1, 31):
            reqs.append(AIRequest(
                request_id=f"soft-{i}", check_code="N-R3-RESTATE", checklist_code="R3", module="novel",
                priority="low", location=f"Ch.1 P.{i}", span=f"軟帳重述線索{i}：" + "重複說明文字" * 8,
                question="q", tool_context={"chapter_seq": 1, "para_idx": i}, allowed_tools=[],
            ))
        reqs.append(AIRequest(
            request_id="hard-1", check_code="N-H4-FIXED-TRAIT", checklist_code="H4", module="novel",
            priority="high", location="Ch.1 P.32", span="固定屬性跨章衝突［烘焙坊後門｜material］：木 vs 玻璃",
            question="q", tool_context={"chapter_seq": 1, "para_idx": 32}, allowed_tools=[],
        ))
        pkts, cov = ctx.build_unified_packets(reqs)
        span = pkts[0].span
        self.assertIn("[硬帳候選（高優先，必查）]", span)
        self.assertIn("烘焙坊後門", span)
        self.assertIn("軟帳另已壓縮略過", span)
        self.assertEqual(cov["queue_stats"]["hard_candidates"], 1)
        self.assertEqual(cov["queue_stats"]["soft_candidates"], 30)
        self.assertEqual(len(pkts[0].tool_context["required_hard_checks"]), 1)

    def test_relative_time_story_day_normalization(self):
        chapters = [
            _ch(1, ["三月一日，晚上八點。", "張文彬在碼頭倉庫撿到那張泛黃的船票。"]),
            _ch(2, ["三月二日，上午九點。", "張文彬在街上買了早餐。"]),
            _ch(3, ["三月三日，下午三點。", "張文彬整理文件。"]),
            _ch(4, ["三月四日，清晨六點。", "張文彬笑著說昨晚在碼頭倉庫撿到那張泛黃的船票真是巧合。"]),
        ]
        ctx = NovelContext(chapters, active_seqs={4})
        _, reqs = check_h4_reltime(ctx)
        self.assertTrue(any(r.priority == "high" and "相對時間換算衝突" in r.span and "相差 2 天" in r.span for r in reqs))

    def test_exclusion_evidence_enforcement(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            lint_p = d / "lint.json"
            req_p = d / "ai_requests.jsonl"
            resp_p = d / "ai_responses.jsonl"
            ref_p = d / "refine.jsonl"
            lint_p.write_text(json.dumps({"diagnostics": [], "hybrid_stats": {}}), "utf-8")
            req_p.write_text(json.dumps({
                "request_id": "N-UNIFIED-Ch60-C1",
                "tool_context": {
                    "required_hard_checks": [{"id": "N-H4-FIXED-TRAIT@Ch.60P.1", "code": "N-H4-FIXED-TRAIT", "para": 1, "summary": "木門 vs 玻璃門"}]
                },
            }, ensure_ascii=False) + "\n", "utf-8")

            # Case 1: Empty diagnostics with empty checked_items -> returned to refine queue
            resp_p.write_text(json.dumps({"request_id": "N-UNIFIED-Ch60-C1", "content_hash": "h1", "diagnostics": [], "checked_items": []}) + "\n", "utf-8")
            rep1 = verify_and_merge_ai_responses(lint_p, resp_p, ai_requests_path=req_p, refine_out_path=ref_p, strict_exclusion_check=True)
            self.assertEqual(rep1["hybrid_stats"]["refinement_requests_emitted"], 1)
            self.assertIn("N-H4-FIXED-TRAIT@Ch.60P.1", ref_p.read_text("utf-8"))

            # Case 2: Supplying checked_items with evidence -> accepted cleanly
            ref_p.unlink()
            resp_p.write_text(json.dumps({
                "request_id": "N-UNIFIED-Ch60-C1",
                "content_hash": "h1",
                "diagnostics": [],
                "checked_items": [{"id": "N-H4-FIXED-TRAIT@Ch.60P.1", "evidence": "Ch.30 P.1 烘焙坊後門火災重建"}],
            }, ensure_ascii=False) + "\n", "utf-8")
            rep2 = verify_and_merge_ai_responses(lint_p, resp_p, ai_requests_path=req_p, refine_out_path=ref_p, strict_exclusion_check=True)
            self.assertEqual(rep2["hybrid_stats"]["refinement_requests_emitted"], 0)

    def test_miss_diagnosis_classifier(self):
        gold = [
            {"id": "G1", "chapter": 60, "prior_chapter": 1, "keywords": ["木門", "玻璃"], "category": "fixed_trait"},
            {"id": "G2", "chapter": 61, "prior_chapter": 12, "keywords": ["黃銅鑰匙"], "category": "fixed_trait"},
            {"id": "G3", "chapter": 62, "prior_chapter": 5, "keywords": ["船票"], "category": "reltime"},
        ]
        reqs = [
            {"location": "Ch.60 P.1", "tool_context": {"chapter_seq": 60}, "span": "Ch.1 木門 vs Ch.60 玻璃"},
            {"location": "Ch.61 P.1", "tool_context": {"chapter_seq": 61}, "span": "Ch.12 黃銅鑰匙 vs Ch.61 銀鑰匙"},
            {"location": "Ch.62 P.1", "tool_context": {"chapter_seq": 62}, "span": "Ch.62 正文沒有附上前文"},
        ]
        preds = [
            {"location": "Ch.60 P.1", "quote_anchor": "玻璃後門", "message": "Ch.1 原為木門"},
        ]
        res = classify_misses(gold, reqs, preds)
        self.assertEqual(res["recall_str"], "1/3")
        self.assertEqual(res["precision_str"], "1/1")
        self.assertEqual(res["retrieved_but_misjudged_count"], 1)  # G2
        self.assertEqual(res["not_retrieved_count"], 1)  # G3

    def test_comic_and_anim_fixed_trait_checks(self):
        comic_spec = {
            "title": "測試條漫",
            "panels": [
                {"prompt": "烘焙坊的後門是木門，門板斑駁。"},
                {"prompt": "主角推開烘焙坊那扇玻璃後門。"},
            ],
        }
        _, c_reqs = check_cm_fixed_trait(comic_spec)
        self.assertTrue(any(r.check_code == "CM-FIXED-TRAIT" and "烘焙坊後門" in r.span for r in c_reqs))

        anim_spec = {
            "title": "測試動畫",
            "shots": [
                {"prompt": "沈烈抬起左手，左手掌心有一道舊疤痕。"},
                {"prompt": "沈烈伸出右手，右手掌心有一道舊疤痕。"},
            ],
        }
        _, a_reqs = check_an_fixed_trait(anim_spec)
        self.assertTrue(any(r.check_code == "AN-FIXED-TRAIT" and "left_right" in r.span for r in a_reqs))

        # State-change cancellation also works in anim
        anim_rebuilt = {
            "title": "測試動畫重建",
            "shots": [
                {"prompt": "烘焙坊的後門是木門。"},
                {"prompt": "大火把烘焙坊後門燒毀，眾人連夜重建。"},
                {"prompt": "主角推開烘焙坊那扇玻璃後門。"},
            ],
        }
        _, a_reqs2 = check_an_fixed_trait(anim_rebuilt)
        self.assertEqual(a_reqs2, [])

    def test_v13_field_bug_regressions(self):
        # Bug 1: unified version
        self.assertEqual(diaolong_pkg.__version__, "0.15.0-dev")

        # Bug 2: N-H6-WARN skips chapters with no rating/warnings header, and exempts forensic/xianxia
        ctx_no_hdr = NovelContext([_ch(1, ["停屍房裡躺著一具屍體，他一劍斬斷了鎖鏈。"])])
        self.assertEqual(check_h6_warn(ctx_no_hdr), [])
        ctx_forensic = NovelContext([_ch(1, ["仵作走進衙門驗屍，仔細檢視屍體。"], rating="普遍級")])
        self.assertEqual(check_h6_warn(ctx_forensic), [])

        # Bug 3: clause-level item destruction (封條 burned must NOT destroy 示警符)
        led_item = StoryLedger(work_id="t14-item")
        extract_chapter(led_item, {"seq": 1, "paragraphs": ["沈烈拿出示警符收進袖裡，門口的封條已經燒毀了。"]})
        self.assertNotEqual(led_item.items.get("示警符").status if "示警符" in led_item.items else "possessed", "destroyed")

        # Bug 4: realm attributed to clause actor (林清霜), not 主角
        led_realm = StoryLedger(work_id="t14-realm")
        extract_chapter(led_realm, {"seq": 1, "paragraphs": ["林清霜站在台階上，林清霜早已突破金丹初期。"]})
        self.assertIn("林清霜:cultivation:修為", led_realm.abilities)
        self.assertNotIn("主角:cultivation:修為", led_realm.abilities)

        # Bug 5: 倒抽一口冷氣 not flagged as modern air conditioner in ancient setting
        led_ac = StoryLedger(work_id="t14-ac", genre="純修仙", era="ancient")
        ch_ac = {"seq": 1, "paragraphs": ["眾人見狀紛紛倒抽一口冷氣，無人敢上前。"]}
        extract_chapter(led_ac, ch_ac)
        idx = ParagraphIndex("t14-ac", enable_vectors=False)
        idx.index_chapters([ch_ac])
        chk_res = run_continuity_checks(led_ac, [ch_ac], idx)
        self.assertFalse(any("冷氣" in r.get("span", "") for r in chk_res["ai_requests"]))

        # Bug 6: 退後一步 vs 三公尺 must NOT be flagged in check_logic_num
        ctx_num = NovelContext([_ch(1, ["林清霜在庭院裡退後一步，看著石階。", "林清霜在庭院裡量了石階，大約三公尺。"])])
        _, num_reqs = check_logic_num(ctx_num)
        self.assertEqual(num_reqs, [])

        # Bug 7: generic stop-words 安靜/發抖 in check_cont_firsttime must NOT match unrelated prior para
        ctx_ft = NovelContext([
            _ch(1, ["屋裡一片安靜，窗簾微微發抖。"]),
            _ch(2, ["這是他第一次覺得屋裡安靜得讓人發抖。"]),
        ], active_seqs={2})
        _, ft_reqs = check_cont_firsttime(ctx_ft)
        self.assertEqual(ft_reqs, [])

        # Bug 8: deterministic content_hash across reruns
        ctx_a = NovelContext([_ch(1, ["三月一日，早。烘焙坊的後門是木門。"]), _ch(2, ["三月二日，早。推開烘焙坊那扇玻璃後門。"])])
        ctx_b = NovelContext([_ch(1, ["三月一日，早。烘焙坊的後門是木門。"]), _ch(2, ["三月二日，早。推開烘焙坊那扇玻璃後門。"])])
        _, ra = check_h4_fixed_trait(ctx_a)
        _, rb = check_h4_fixed_trait(ctx_b)
        self.assertEqual(
            [content_hash(r.span) for r in ra],
            [content_hash(r.span) for r in rb],
        )

    def test_fetch_aimake_html_parser(self):
        sample_html = """<html><body><article>
        <h1>第1章　雨夜</h1>
        <p class="meta">作者 @demo · 2027-01-01</p>
        <nav><a class="prev" href="/novel/0">上一章</a><a class="next" href="/novel/2">下一章</a></nav>
        <p>第一段文字。<br/>換行後的句子。</p>
        <p>第二段文字。</p>
        </article></body></html>"""
        parsed = parse_chapter_html(sample_html)
        self.assertEqual(parsed["title"], "第1章　雨夜")
        self.assertEqual(len(parsed["paragraphs"]), 2)
        self.assertIn("換行後的句子。", parsed["paragraphs"][0])
        self.assertEqual(parsed["prev_url"], "/novel/0")
        self.assertEqual(parsed["next_url"], "/novel/2")


if __name__ == "__main__":
    unittest.main()
