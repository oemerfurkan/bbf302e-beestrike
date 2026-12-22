"""Flask-free System package for tournament management and registrations.

Owner:  Mehmet Raşit Arda
Tables: tournaments, registrations
Spec:   docs/tournaments.md (BS-001..BS-011, FR-001..FR-012)

Submodules:
  * types.py         — TypedDict return shapes
  * tournaments.py   — Tournament CRUD, eligibility, and lifecycle transitions
  * registrations.py — Registration lifecycle (register, withdraw, approve, reject, seed, FR-012)
"""

from .registrations import (
    approve_registration,
    get_approved_registrations,
    get_team_registration,
    list_registrations,
    register_team,
    reject_registration,
    update_seed,
    withdraw_registration,
    withdraw_team_prestart_registrations,
)
from .tournaments import (
    cancel_tournament,
    close_registration,
    create_tournament,
    get_tournament,
    get_tournament_for_update,
    list_eligible_tournaments,
    list_tournaments,
    open_registration,
    start_tournament,
    update_tournament,
)
from .types import (
    EligibleTournamentRow,
    RegistrationCounts,
    RegistrationRow,
    TournamentRegistrationsOverview,
    TournamentRow,
)

__all__ = [
    "EligibleTournamentRow",
    "RegistrationCounts",
    "RegistrationRow",
    "TournamentRegistrationsOverview",
    "TournamentRow",
    "approve_registration",
    "cancel_tournament",
    "close_registration",
    "create_tournament",
    "get_approved_registrations",
    "get_team_registration",
    "get_tournament",
    "get_tournament_for_update",
    "list_eligible_tournaments",
    "list_registrations",
    "list_tournaments",
    "open_registration",
    "register_team",
    "reject_registration",
    "start_tournament",
    "update_seed",
    "update_tournament",
    "withdraw_registration",
    "withdraw_team_prestart_registrations",
]
