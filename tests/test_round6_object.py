"""Object-state tests. Synthetic sentences only."""
import unittest

from diaolong_pkg.object_state import object_proposals


def rows_of(texts, scene="ch01"):
    return [{"sid": f"C01.S{i+1:02d}", "scene": scene, "para": str(i+1), "text": t} for i, t in enumerate(texts)]


class ObjectState(unittest.TestCase):
    def test_hand_then_back_conflicts(self):
        rows = rows_of(["她拎起空竹籃，往溪邊走。", "婦人迎面撞見背著竹籃的她。"])
        props = object_proposals(rows)
        self.assertEqual([p["sid"] for p in props], ["C01.S02"])
        self.assertEqual(props[0]["ranked"], [["C01.S01"]])

    def test_putting_down_refutes(self):
        rows = rows_of(["她拎起空竹籃，往溪邊走。", "她把竹籃放下。", "婦人迎面撞見背著竹籃的她。"])
        self.assertEqual(object_proposals(rows), [])

    def test_closed_then_opened_is_normal(self):
        rows = rows_of(["她把帳本合上。", "他翻開帳本，寫下幾行字。"])
        self.assertEqual(object_proposals(rows), [])

    def test_person_word_is_not_object(self):
        rows = rows_of(["他把裝備收進背包。", "另一名劍士提著鐵劍湊近。"])
        self.assertEqual(object_proposals(rows), [])

    def test_other_chapter_does_not_carry_state(self):
        rows = rows_of(["她拎起空竹籃。"]) + [{"sid": "C02.S01", "scene": "ch02", "para": "1", "text": "婦人看見背著竹籃的她。"}]
        self.assertEqual(object_proposals(rows), [])


if __name__ == "__main__":
    unittest.main()
