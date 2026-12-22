"""Flask-free System package for match management, brackets, and result reports.

Owner:  Muhammet Ahmet Saydam
Tables: matches, result_reports
Spec:   docs/matches.md (BS-001..BS-011, FR-001..FR-010)

Submodules:
  * types.py    — TypedDict return shapes
  * bracket.py  — Bracket generation, readiness verification, scheduling, round format changes
  * results.py  — Result entry/correction, captain reports, review queue, confirm/reject
"""

from .bracket import (
    generate_bracket,
    get_bracket,
    get_team_path,
    get_upcoming_matches,
    schedule_match,
    set_round_format,
    verify_bracket_ready_for_start,
)
from .results import (
    confirm_report,
    enter_result,
    get_captain_pending_match_ids,
    get_matches_needing_review,
    list_reports,
    reject_report,
    submit_report,
)
from .types import (
    BracketMatchRow,
    MatchReportRow,
    NeedsReviewMatchRow,
    TeamPathRow,
    UpcomingMatchRow,
)

__all__ = [
    "BracketMatchRow",
    "MatchReportRow",
    "NeedsReviewMatchRow",
    "TeamPathRow",
    "UpcomingMatchRow",
    "confirm_report",
    "enter_result",
    "generate_bracket",
    "get_bracket",
    "get_captain_pending_match_ids",
    "get_matches_needing_review",
    "get_team_path",
    "get_upcoming_matches",
    "list_reports",
    "reject_report",
    "schedule_match",
    "set_round_format",
    "submit_report",
    "verify_bracket_ready_for_start",
]
