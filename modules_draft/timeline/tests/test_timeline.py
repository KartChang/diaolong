"""Synthetic regression tests for the timeline draft module.

Each case is a fixed synthetic work with an expected outcome. Run:
    python3 -m unittest discover -s tests -v
from the timeline/ directory.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import timeline as T  # noqa: E402


def kinds(chapters):
    r = T.analyze_work(chapters)
    return [c.kind for c in r.candidates], r


class TestNumbers(unittest.TestCase):
    def test_cn_numbers(self):
        self.assertEqual(T.cn2int("二十三"), 23)
        self.assertEqual(T.cn2int("十一"), 11)
        self.assertEqual(T.cn2int("兩"), 2)
        self.assertEqual(T.cn2int("十二"), 12)
        self.assertEqual(T.cn2int("３"), 3)
        self.assertEqual(T.cn2int("廿八"), 28)


class TestExtraction(unittest.TestCase):
    def mentions(self, text):
        return T.extract_paragraph(T.Paragraph("P1", 1, text), 1)


    def test_clock_and_not_abit(self):
        ms = self.mentions("二月二日，晚上九點。她把紙攤平。")
        c = [m for m in ms if m.kind == "clock"][0]
        self.assertEqual(c.minute, 21 * 60)
        ms = self.mentions("他低一點頭，有一點靦腆，燈籠兩口。")
        self.assertEqual([m for m in ms if m.kind == "clock"], [])
        ms = self.mentions("除以零點零零七，是六百多。")
        self.assertEqual([m for m in ms if m.kind == "clock"], [])

    def test_countdown_formats(self):
        ms = self.mentions("【29 日 23 時 59 分 58 秒】")
        c = [m for m in ms if m.kind == "countdown"][0]
        self.assertEqual(c.seconds, 29 * 86400 + 23 * 3600 + 59 * 60 + 58)
        ms = self.mentions("【倒數：50:12:09】")
        c = [m for m in ms if m.kind == "countdown"][0]
        self.assertEqual(c.seconds, 50 * 3600 + 12 * 60 + 9)


    def test_weekday(self):
        ms = self.mentions("星期四晚上九點，他上線。")
        self.assertTrue(any(m.kind == "weekday" for m in ms))


class TestCandidates(unittest.TestCase):
    def test_countdown_vs_clock_mismatch(self):
        chs = [
            "[P1] 三月三日，傍晚。\n\n[P2] 他回到家，桌上多了一封信。",
            "[P1] 他拆開信。\n\n[P2] 倒數開始跑：\n\n[P3] 【29 日 23 時 59 分 58 秒】",
            "[P1] 三月三日，晚上九點。她開始念信。\n\n[P2] 他看著倒數。\n\n[P3] 【29 日 23 時 52 分 10 秒】",
        ]
        ks, r = kinds(chs)
        self.assertIn("countdown_vs_clock", ks)
        c = [c for c in r.candidates if c.kind == "countdown_vs_clock"][0]
        self.assertEqual(c.detail["countdown_elapsed_sec"], 7 * 60 + 48)

    def test_countdown_consistent(self):
        chs = [
            "[P1] 三月三日，晚上八點。\n\n[P2] 【倒數：10:00:00】",
            "[P1] 三月三日，晚上十點。\n\n[P2] 【倒數：08:00:30】",
        ]
        ks, _ = kinds(chs)
        self.assertNotIn("countdown_vs_clock", ks)

    def test_time_goes_backwards(self):
        chs = ["[P1] 晚上九點，他出門。\n\n[P2] 下午三點，他坐在河邊。\n\n[P3] 他看著水。"]
        ks, _ = kinds(chs)
        self.assertIn("time_backwards", ks)

    def test_flashback_not_flagged(self):
        chs = ["[P1] 晚上九點，他出門。\n\n[P2] 他想起三年前的下午三點，他也坐在河邊。\n\n[P3] 回憶裡，陽光很好。"]
        ks, _ = kinds(chs)
        self.assertNotIn("time_backwards", ks)




    def test_packets_compact(self):
        chs = [
            "[P1] 三月三日，傍晚。\n\n[P2] 他回到家。",
            "[P1] 【29 日 23 時 59 分 58 秒】",
            "[P1] 三月三日，晚上九點。\n\n[P2] 【29 日 23 時 52 分 10 秒】",
        ]
        r = T.analyze_work(chs)
        self.assertTrue(r.candidates)
        for c in r.candidates:
            self.assertLessEqual(len(c.packet), T.PACKET_LIMIT)

    def test_ai_request_shape(self):
        chs = [
            "[P1] 三月三日，傍晚。",
            "[P1] 【29 日 23 時 59 分 58 秒】",
            "[P1] 三月三日，晚上九點。\n\n[P2] 【29 日 23 時 52 分 10 秒】",
        ]
        reqs = T.candidates_to_ai_requests(T.analyze_work(chs, "demo"))
        self.assertTrue(reqs)
        for k in ("request_id", "check_code", "checklist_code", "span", "question"):
            self.assertIn(k, reqs[0])


if __name__ == "__main__":
    unittest.main()
