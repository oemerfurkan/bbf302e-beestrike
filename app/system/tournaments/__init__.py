"""Flask-free System package for tournament management and registrations.

Owner:  Muhammet Ahmet Saydam / Mehmet Raşit Arda
Tables: tournaments, registrations, tournament_status_history
Spec:   docs/tournaments.md (FR-001..FR-021)

Submodules:
  * tournaments.py   — Tournament CRUD and status transitions
  * registrations.py — Registration lifecycle (register, approve, reject, withdraw, seed)
"""
from .registrations import (
    approve_registration,
    list_registrations,
    register_team,
    reject_registration,
    update_seed,
    withdraw_registration,
)
from .tournaments import (
    cancel_tournament,
    close_registration,
    create_tournament,
    get_tournament,
    list_eligible_tournaments,
    list_tournaments,
    open_registration,
    start_tournament,
    update_tournament,
)

__all__ = [
    "approve_registration",
    "cancel_tournament",
    "close_registration",
    "create_tournament",
    "get_tournament",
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
]
