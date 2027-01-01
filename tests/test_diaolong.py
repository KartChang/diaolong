"""Synthetic unit test suite for 雕龍 (Diaolong) covering novel, comic, anim, and interleaved AI verification."""
import json
import tempfile
import unittest
from pathlib import Path

from diaolong_pkg import anim, comic, novel
from diaolong_pkg.cli import compute_incremental_seqs
from diaolong_pkg.core import list_rules,  run_hybrid_checks, verify_and_merge_ai_responses


class TestDiaolongNovel(unittest.TestCase):
    def test_novel_rules_comprehensive(self):
        # Craft synthetic chapters triggering each novel rule
        dup_para = "這是一段故意重複貼上的長段落，用來測試雕龍編譯器的貼稿事故偵測規則是否準確抓到。"
        ch1 = {
            "seq": 1, "chapter_no": 1, "chapter_title": "第一章〈古玉秘聞〉",
            "rating": "普遍級", "warnings": "",
            "paragraphs": [
                "林遠辰突破到金丹境界，心中大喜。他花了10銀買米，又花20銀買藥，一共50銀。來到這裡的第10天，他收到一封信，信上寫「我知道你來過，那條線讓他想起一件事」。",
                "一條魚，七銀收，十一銀賣。",
                "這是一個熱搜視頻，里面有这幾個簡體字,還混了半形標點。",
                "「這句引號故意不關",
                dup_para,
                dup_para,
                "他抽了一口香菸，鮮血噴湧而出。作為一個AI，以下是改寫後的段落。",
                "「青銅鑰匙」藏著一個奇怪的秘密，林遠辰盯著它問道：門後究竟是誰？",
            ],
        }
        ch2 = {
            "seq": 2, "chapter_no": 3, "chapter_title": "第三章〈毫無關聯的標題〉",  # H1 gap (1->3) + N-TITLE
            "rating": "普遍級", "warnings": "",
            "paragraphs": [
                "完全不同的場景在北境展開，沒有過渡詞也沒接上上章問句。",  # H2 seam
                "暴風雪呼嘯而過，營帳外一片漆黑。",
                "林遠辰已經是煉氣境界，來到這裡的第5天，林遠晨說道：沒事。",  # H4 realm regression + day regression + R4 variant name
            ],
        }
        # Repeat 林遠辰 >= 5 times so R4 detects 林遠晨 as 1-char variant
        for _ in range(5):
            ch1["paragraphs"].insert(0, "林遠辰說道：大家小心。")

        ctx = novel.NovelContext([ch1, ch2])
        res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox())
        codes = {d["code"] for d in res["diagnostics"]}
        # N-R1-POEM was disabled in round 4 (calibration: every hit was deliberate rhythm), so it is
        # expected to be registered but to emit nothing.
        for expected in ["N-H1-GAP", "N-H2-SEAM", "N-H3-POV", "N-H4-STATE", "N-H5-NUM", "N-H6-WARN", "N-H7-DUP", "N-R2-TERM", "N-R3-LEN", "N-R4-NAME", "N-ARTIFACT"]:
            self.assertIn(expected, codes, f"Missing expected rule {expected}; got {codes}")
        self.assertNotIn("N-R1-POEM", codes)
        self.assertIn("N-R1-POEM", list_rules("novel")["novel"])

    def test_interleaved_ai_verify_and_refine(self):
        ch1 = {
            "seq": 1, "chapter_no": 1, "chapter_title": "第一章",
            "paragraphs": ["陸青禾站在碼頭邊，海風吹過他的外套。"] * 10,
        }
        ch2 = {
            "seq": 2, "chapter_no": 2, "chapter_title": "第二章",
            "paragraphs": ["突然出現在另一個房間，手裡空無一物。"] * 10,
        }
        ctx = novel.NovelContext([ch1, ch2])
        tb = ctx.make_toolbox()

        # Simulate AI callback that hallucinates a fake quote on attempt 1, then fixes on attempt 2!
        attempts_seen = []
        def fake_ai(req, toolbox):
            attempts_seen.append((req.attempt, req.prior_contradiction))
            if req.attempt == 1:
                return [{
                    "code": "AI-TEST", "checklist_code": "H2", "severity": "warning",
                    "source": "ai", "module": "novel", "location": "Ch.1 P.1",
                    "quote_anchor": "這句原文根本不存在", "message": "假斷言",
                }]
            # Attempt 2 uses real quote after code contradiction!
            st = toolbox.chapter_stats(1)
            return [{
                "code": "AI-TEST", "checklist_code": "H2", "severity": "warning",
                "source": "ai", "module": "novel", "location": "Ch.1 P.1",
                "quote_anchor": st["first_para"][:10], "message": "修正後真實斷言",
            }]

        # Force an AI request by ending ch1 with cliffhanger
        ch1["paragraphs"][-1] = "他盯著黑影問：你是誰？"
        ctx = novel.NovelContext([ch1, ch2])
        tb = ctx.make_toolbox()

        with tempfile.TemporaryDirectory() as td:
            cache_p = Path(td) / "ai_cache.json"
            res = run_hybrid_checks("novel", ctx, toolbox=tb, ai_callback=fake_ai, cache_path=cache_p)
            self.assertEqual(len(attempts_seen), 2)
            self.assertIn("找不到引錨文字", attempts_seen[1][1])
            ai_diags = [d for d in res["diagnostics"] if d["source"] == "ai"]
            self.assertEqual(len(ai_diags), 1)
            self.assertTrue(ai_diags[0]["verified"])

            # Second run should hit cache (0 new AI calls!)
            attempts_seen.clear()
            res2 = run_hybrid_checks("novel", ctx, toolbox=tb, ai_callback=fake_ai, cache_path=cache_p)
            self.assertEqual(len(attempts_seen), 0)
            self.assertGreaterEqual(res2["hybrid_stats"]["cached_hits"], 1)

    def test_incremental_chapter_hashing(self):
        chaps = [{"seq": i, "id": f"id-{i}", "chapter_title": f"Ch{i}", "paragraphs": [f"body {i}"]} for i in range(1, 6)]
        with tempfile.TemporaryDirectory() as td:
            hf = Path(td) / ".hashes.json"
            active1, unch1 = compute_incremental_seqs(chaps, hf)
            self.assertEqual(active1, {1, 2, 3, 4, 5})
            self.assertEqual(unch1, 0)
            # Edit only ch3 -> active should be {2, 3, 4}
            chaps[2]["paragraphs"] = ["edited body 3"]
            active2, unch2 = compute_incremental_seqs(chaps, hf)
            self.assertEqual(active2, {2, 3, 4})
            self.assertEqual(unch2, 4)




    def test_round5_synonym_and_restate_candidates(self):
        ch1 = {
            "seq": 1, "chapter_no": 1, "chapter_title": "第一章",
            "paragraphs": [
                "林遠道了謝，謝過師叔的指點，轉身離開了大殿。",  # N-R3-SYNONYM
                "他走進石洞，抬頭看見洞頂垂著數十根青銅鐵鏈，每根鐵鏈末端都掛著一塊生鏽的鐵牌。",
                "洞裡非常安靜，只有滴水聲在遠處迴盪。",
                "林遠停下腳步抬頭看去，發現洞頂垂著許多青銅鐵鏈，鐵鏈末端全都掛著生鏽的鐵牌。",  # N-R3-RESTATE of P2
            ],
        }
        ctx = novel.NovelContext([ch1])
        res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=50000)
        syn = [r for r in res["pending_ai_requests"] if r["check_code"] == "N-R3-SYNONYM"]
        rst = [r for r in res["pending_ai_requests"] if r["check_code"] == "N-R3-RESTATE"]
        self.assertTrue(any(r["location"] == "Ch.1 P.1" for r in syn))
        self.assertTrue(any(r["location"] == "Ch.1 P.4" for r in rst))



    def test_round5_stat_notes_separation_and_prose_sweep(self):
        chaps = [
            {"seq": i, "chapter_no": i, "chapter_title": f"第{i}章", "paragraphs": ["這是一段普通敘述文字。" * 25]}
            for i in range(1, 11)
        ]
        ctx = novel.NovelContext(chaps, prose_sweep=True)
        res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=50000)
        # Statistical info notes (short chapter, CV, low dialog, template fatigue) must NOT be in reported_issues
        self.assertGreater(res["statistical_note_count"], 0)
        self.assertTrue(all(d["severity"] in ("error", "warning") for d in res["reported_issues"]))
        # CV note must NOT misleadingly say "全書統計" without range
        cv_notes = [d for d in res["statistical_notes"] if "變異係數" in d["message"]]
        self.assertTrue(len(cv_notes) == 1 and "共 10 章" in cv_notes[0]["location"])
        # Prose sweep requests emitted with priority == "sweep"
        sweeps = [r for r in res["pending_ai_requests"] if r["check_code"] == "N-R2-PROSE-SWEEP"]
        self.assertEqual(len(sweeps), 10)
        self.assertTrue(all(r["priority"] == "sweep" for r in sweeps))


class TestDiaolongComicAndAnim(unittest.TestCase):
    def test_comic_rules(self):
        spec = {
            "chapter_no": 2,
            "style": {"palette": ["#1A2B3C", "BADHEX"], "aspect": {"comic_panel": "9:16"}},
            "characters": [
                {"id": "c1", "name": "阿明", "appearance": "黑短髮", "negative": ["金髮"], "outfits": [{"id": "def"}]},
                {"id": "c2", "name": "小美"},
            ],
            "spoiler_gates": [{"until_chapter": 10, "hidden": "幕後黑手是店長"}],
            "forbidden": ["現代槍械"],
            "panels": [
                {
                    "characters": ["c1", "路人甲"], "prompt": "金髮男子拿現代槍械，幕後黑手是店長",
                    "palette": ["#FFFFFF"], "aspect": "16:9", "location": "廚房", "time": "白天", "costume": "圍裙",
                    "dialogues": [{"text": "這是一句非常非常非常非常非常非常非常非常非常長到爆出手機氣泡上限的台詞"}, {"text": "二"}, {"text": "三"}],
                    "is_hook": True,
                },
                {"characters": ["c1"], "prompt": "正常畫面", "location": "街頭", "time": "夜晚", "costume": "西裝", "is_hook": True},
                {"characters": ["c1"], "prompt": "小美出現", "is_hook": True},
            ],
            "_novel_text": "阿明在廚房煮湯。",
        }
        res = run_hybrid_checks("comic", spec)
        codes = {d["code"] for d in res["diagnostics"]}
        for expected in ["CM-CHAR", "CM-APP", "CM-PAL", "CM-ASPECT", "CM-SPOILER", "CM-FORBID", "CM-PACE", "CM-BALLOON", "CM-CONT", "CM-FIDELITY"]:
            self.assertIn(expected, codes, f"Missing comic rule {expected}; got {codes}")

    def test_anim_rules(self):
        spec = {
            "chapter_no": 1,
            "style": {"palette": ["#112233", "NOTHEX"], "aspect": {"video": "9:16"}},
            "characters": [{"id": "a1", "name": "蘇念晴", "negative": ["紅眼"]}],
            "spoiler_gates": [{"until_chapter": 5, "hidden": "秘密真相"}],
            "forbidden": ["血腥特寫"],
            "shots": [
                {
                    "segment": 1, "characters": ["a1"], "prompt": "蘇念晴紅眼血腥特寫秘密真相",
                    "palette": ["#999999"], "aspect": "16:9", "location": "便利商店", "light_dir": "左",
                    "timing": {"mouth_open_delay": 0.35, "mouth_close_delay": 0.4, "subtitle_early": 0.1, "subtitle_tail": 0.5},
                    "static_sec": 4.2, "action_gap_sec": 2.5,
                    "bridge_end": {"orientation": "左", "prop_pos": "桌上", "light_dir": "左", "shot_size": "近景"},
                },
                {
                    "segment": 2, "characters": ["a1"], "prompt": "路人乙出現",
                    "location": "街道", "light_dir": "右",
                    "bridge_start": {"orientation": "右", "prop_pos": "桌上", "light_dir": "左"},
                },
            ],
            "_novel_text": "便利商店的燈亮著。",
        }
        res = run_hybrid_checks("anim", spec)
        codes = {d["code"] for d in res["diagnostics"]}
        for expected in ["AN-CHAR", "AN-APP", "AN-PAL", "AN-ASPECT", "AN-SPOILER", "AN-FORBID", "AN-SYNC", "AN-PACE", "AN-BRIDGE", "AN-CONT", "AN-FIDELITY"]:
            self.assertIn(expected, codes, f"Missing anim rule {expected}; got {codes}")




class TestDiaolongRound6(unittest.TestCase):

    def test_coverage_guarantee_under_tight_budget(self):
        """Even with a tiny token budget, every evaluated chapter must receive >=1 judging pass; never silently skipped."""
        chaps = [
            {
                "seq": i, "chapter_no": i, "chapter_title": f"第{i}章",
                "paragraphs": [f"第{i}章第{p}段，林遠辰沿著河岸往前走了幾步，聽見遠處傳來木船靠岸的聲響。" * 2 for p in range(1, 12)],
            }
            for i in range(1, 6)
        ]
        ctx = novel.NovelContext(chaps, active_seqs={1, 2, 3, 4, 5}, packet_mode="unified", work_id="test-cov")
        # Deliberately tiny budget (500 tokens) that cannot fit 5 full chapters
        res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=500, packet_mode="unified")
        cov = res["hybrid_stats"]["coverage_report"]
        self.assertEqual(cov["evaluated_chapters"], [1, 2, 3, 4, 5])
        self.assertEqual(cov["covered_chapters"], [1, 2, 3, 4, 5])
        self.assertEqual(cov["uncovered_chapters"], [])
        self.assertIn(cov["depth_mode"], ("compressed", "flagged_only"))
        self.assertGreater(len(cov["uncovered_spans"]), 0, "Compressed/omitted spans must be reported explicitly")

    def test_style_module_all_four_categories_and_exemptions(self):
        """N-R2-STYLE must catch AI slop, mainland terms, buzzwords, compressed text, while exempting valid contexts."""
        from diaolong_pkg.style import scan_style_paragraph
        # 1. AI slop
        h_slop = scan_style_paragraph("他眼中閃過一絲冷意，嘴角勾起一抹笑，空氣中瀰漫著緊張，這不僅是試探，更是宣戰。")
        self.assertTrue(any(h["category"] == "ai_slop" for h in h_slop))
        # 2. Mainland terms
        h_ml = scan_style_paragraph("他搭出租車去地鐵站，途中滑手機看視頻，覺得這套軟件很靠譜。")
        ml_terms = {h["term"] for h in h_ml if h["category"] == "mainland_term"}
        for t in ("出租車", "地鐵", "視頻", "軟件", "靠譜"):
            self.assertIn(t, ml_terms)
        # 2b. Exemptions: physical mass (質量) and mainland-accent dialogue
        h_phys = scan_style_paragraph("根據物理質量守恆定律，這個天體質量約為太陽的兩倍。")
        self.assertFalse(any(h["term"] == "質量" for h in h_phys))
        h_accent = scan_style_paragraph("那個帶北京口音的旅人笑著說：「咱們打車去小區門口吃方便麵吧！」")
        self.assertFalse(any(h["category"] == "mainland_term" for h in h_accent))
        # 3. Buzzwords
        h_bw = scan_style_paragraph("這套做法能直擊客戶痛點，形成完整閉環並賦能團隊對齊底層邏輯。")
        bw_terms = {h["term"] for h in h_bw if h["category"] == "buzzword"}
        for t in ("痛點", "閉環", "賦能", "對齊", "底層邏輯"):
            self.assertIn(t, bw_terms)
        # 4. Compressed / telegraphic text (and UI panel exemption)
        h_comp = scan_style_paragraph("出門 -> 搭車 -> 到站，看門/問路/進屋/關燈。")
        self.assertTrue(any(h["category"] == "compressed_text" for h in h_comp))
        h_ui = scan_style_paragraph("【系統提示】等級：Lv.4 -> Lv.5")
        self.assertFalse(any(h["category"] == "compressed_text" for h in h_ui))

    def test_taxonomy_synthetic_injections(self):
        """Synthetic injection test covering every editor-level taxonomy category in Round 6 unified pipeline."""
        ch1 = {
            "seq": 1, "chapter_no": 1, "chapter_title": "第一章〈古宗門規〉",
            "paragraphs": [
                "大魏歷三年三月五日傍晚，青雲宗規矩寫明：外門弟子絕不可私自下山。",
                "顧清風如今是煉氣三層，素來寡言少語，說話一向簡短古拙。他身上只有一顆回春丹，已經在剛才救師弟時吃完了。",
                "師父臨行前答應三日後交給他鎮山玉牌。螢幕般的玉簡閃著倒數：【10 日 12 時 00 分 00 秒】。",
            ],
        }
        ch2 = {
            "seq": 2, "chapter_no": 2, "chapter_title": "第二章〈突變〉",
            "paragraphs": [
                "三月四日晚上九點，顧清風突然已是金丹後期，他從袖裡又掏出那顆回春丹，順手滑開手機看視頻。",
                "玉簡上的倒數仍是：【10 日 11 時 55 分 00 秒】。我明知道他心裡正在盤算明天要背叛宗門。",
                "一向寡言的顧清風突然大笑：「這波操作太牛逼了，直接打通底層邏輯解決痛點！」",
                "進門 -> 坐下 -> 倒茶，他眼中閃過一絲異色，嘴角勾起一抹笑。",
                "他走進偏廳，看見梁上掛著三盞銅燈，燈油已經見底。",
                "他停下腳步抬頭望去，發現偏廳梁上懸著三盞銅燈，裡頭的燈油都快燒乾了。",
            ],
        }
        ctx = novel.NovelContext([ch1, ch2], active_seqs={2}, packet_mode="unified", work_id="taxonomy-synth")
        res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=50000, packet_mode="unified")
        # Rule layer catches date-order regression (N-H1-ORDER)
        rule_codes = {d["code"] for d in res["diagnostics"]}
        self.assertIn("N-H1-ORDER", rule_codes)
        # Unified packet carries merged cues from style + restate + timeline/ledger/retrieval & covers Ch.2
        reqs = res["pending_ai_requests"]
        self.assertEqual(len(reqs), 1)
        merged_codes = set(reqs[0]["tool_context"]["merged_rule_codes"])
        self.assertIn("N-R2-STYLE", merged_codes)
        self.assertIn("N-R3-RESTATE", merged_codes)
        self.assertEqual(res["hybrid_stats"]["coverage_report"]["uncovered_chapters"], [])


if __name__ == "__main__":
    unittest.main()
