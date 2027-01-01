import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from compose_subclaims import compose, first_wrong

RULES = [
    ({'shared': 'yes', 'active': 'yes', 'released': 'no'}, 'C', 'limit still active'),
    ({'released': 'yes', 'happened': 'yes'}, 'S', 'released and recorded'),
    ({'released': 'yes'}, 'U', 'released, occurrence not recorded'),
]

class ComposeTests(unittest.TestCase):
    def test_compose_contradiction(self):
        self.assertEqual(compose({'shared': 'yes', 'active': 'yes', 'released': 'no'}, RULES)[0], 'C')

    def test_compose_unknown_release_is_u(self):
        self.assertEqual(compose({'shared': 'yes', 'active': 'yes', 'released': 'unknown'}, RULES)[0], 'U')

    def test_compose_release_without_record_is_u_not_s(self):
        self.assertEqual(compose({'released': 'yes', 'happened': 'unknown'}, RULES)[0], 'U')

    def test_compose_supported(self):
        self.assertEqual(compose({'released': 'yes', 'happened': 'yes'}, RULES)[0], 'S')

    def test_first_wrong(self):
        self.assertEqual(first_wrong({'a': 'yes', 'b': 'no'}, {'a': 'yes', 'b': 'yes'}, ['a', 'b']), 'b')
        self.assertIsNone(first_wrong({'a': 'yes'}, {'a': 'yes'}, ['a']))

if __name__ == '__main__':
    unittest.main()
