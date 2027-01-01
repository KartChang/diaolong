"""雕龍 Next-Gen Cross-Chapter Story-State Ledger (設定帳本) module."""
from .checkers import MAX_PACKET_CHARS, run_continuity_checks
from .extractor import build_ledger, detect_genre_and_era, extract_chapter
from .judge import export_ai_requests, load_ai_responses, verify_and_merge, verify_quote_in_chapters
from .ledger import check_continuity, check_h4_ledger, run_ledger_check
from .retrieval import MODEL_REPO, MODEL_REVISION, ParagraphIndex, PassageHit
from .schema import (
    AbilityStatState,
    CharacterState,
    ForeshadowingItem,
    ItemState,
    LocationEdge,
    StoryLedger,
    WorldRule,
)

__all__ = [
    "StoryLedger",
    "CharacterState",
    "ItemState",
    "AbilityStatState",
    "LocationEdge",
    "WorldRule",
    "ForeshadowingItem",
    "ParagraphIndex",
    "PassageHit",
    "MODEL_REPO",
    "MODEL_REVISION",
    "build_ledger",
    "extract_chapter",
    "detect_genre_and_era",
    "run_continuity_checks",
    "run_ledger_check",
    "check_h4_ledger",
    "check_continuity",
    "export_ai_requests",
    "load_ai_responses",
    "verify_and_merge",
    "verify_quote_in_chapters",
    "MAX_PACKET_CHARS",
]
