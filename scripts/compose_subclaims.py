"""Compose a C/S/U verdict from explicit sub-answers. No score maximisation, voting or products.

Each case is a list of steps. A step has an id, a question, and an answer in {yes, no, unknown}.
The rule is a small decision list evaluated in order; the first matching clause decides.
Clauses are (conditions, verdict, explanation). conditions map step id -> required answer.
A required step answered "unknown" makes that clause not match; if no clause matches the verdict is U.
"""
from typing import Dict, List, Tuple

def compose(answers: Dict[str, str], clauses: List[Tuple[Dict[str, str], str, str]]) -> Tuple[str, str, str]:
    for cond, verdict, why in clauses:
        if all(answers.get(k) == v for k, v in cond.items()):
            return verdict, why, 'matched'
    return 'U', '沒有任何組合規則成立，前提不足', 'default_u'

def first_wrong(answers: Dict[str, str], expected: Dict[str, str], order: List[str]):
    for k in order:
        if answers.get(k) != expected.get(k):
            return k
    return None
