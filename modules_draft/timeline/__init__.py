"""Draft cross-chapter timeline consistency module. See README.md."""
from .timeline import (  # noqa: F401
    Candidate,
    Chapter,
    Mention,
    TimelinePoint,
    WorkTimeline,
    analyze_directory,
    analyze_work,
    candidates_to_ai_requests,
    cn2int,
    extract_paragraph,
    group_chapter_dir,
    load_chapter_files,
    normalize_chapters,
)
