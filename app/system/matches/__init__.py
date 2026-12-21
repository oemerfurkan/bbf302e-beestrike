"""Flask-free System package for match management, brackets, and result reports.

Owner:  Muhammet Ahmet Saydam
Tables: matches, result_reports
Spec:   docs/matches.md (FR-002..FR-009)

Submodules:
  * bracket.py  — Bracket generation, scheduling, format changes
  * results.py  — Result entry, captain reports, confirm/reject
"""
from .bracket import (
    generate_bracket,
    get_bracket,
    get_team_path,
    get_upcoming_matches,
    schedule_match,
    set_round_format,
)
from .results import (
    confirm_report,
    enter_result,
    get_matches_needing_review,
    list_reports,
    reject_report,
    submit_report,
)

__all__ = [
    "confirm_report",
    "enter_result",
    "generate_bracket",
    "get_bracket",
    "get_matches_needing_review",
    "get_team_path",
    "get_upcoming_matches",
    "list_reports",
    "reject_report",
    "schedule_match",
    "set_round_format",
    "submit_report",
]
