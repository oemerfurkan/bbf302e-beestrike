"""Final placement calculation, prize distribution, and tournament completion.

Spec: docs/stats.md (BS-001 to BS-004, FR-001, FR-002)
"""
from __future__ import annotations

from decimal import ROUND_DOWN, Decimal
from typing import Any, Mapping, Sequence

import psycopg

from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    NotFoundError,
    ValidationError,
)
from app.system.core.guards import ensure_tournament_exists

from .types import RecordedPlacement, TournamentPlacementRow

_CENT = Decimal("0.01")
_MAX_NOTE_LENGTH = 300


def calculate_placements(
    matches: Sequence[Mapping[str, Any]],
    prize_pool: Decimal | int | str,
) -> list[RecordedPlacement]:
    """Compute final placements and prize amounts from completed non-bye matches.

    Implements BS-001, BS-002, and BS-003:
      * Champion = 1st (eliminated_round = None), final loser = 2nd,
        semi-final losers share 3rd, earlier losers share their round range.
      * Prize split:
          - 2-team tournament: 70% / 30%
          - 3+ team tournament: 50% / 30% / 20% (shared equally among 3rd place)
      * Indivisible amounts are rounded DOWN (ROUND_DOWN) to 2 decimal places so
        teams sharing 3rd receive identical amounts and total payout never
        exceeds ``prize_pool``.
    """
    final_matches = [m for m in matches if m["next_match_id"] is None]
    if len(final_matches) != 1:
        raise BusinessRuleError("Tournament must have exactly one final match.")

    final_match = final_matches[0]
    champion_id = final_match["winner_team_id"]
    if champion_id is None:
        raise BusinessRuleError("Final match does not have an official winner yet.")

    losers_by_round: dict[int, list[int]] = {}
    for m in matches:
        if m["winner_team_id"] is None:
            raise BusinessRuleError(
                "All non-bye matches must be completed before finishing."
            )
        loser_id = (
            m["team2_id"] if m["winner_team_id"] == m["team1_id"] else m["team1_id"]
        )
        if loser_id is not None:
            losers_by_round.setdefault(int(m["round_no"]), []).append(int(loser_id))

    total_teams = 1 + sum(len(ids) for ids in losers_by_round.values())
    pool = Decimal(str(prize_pool))
    if pool < Decimal("0.00"):
        raise ValidationError("Prize pool cannot be negative.")

    if total_teams == 2:
        first_prize = (pool * Decimal("0.70")).quantize(_CENT, rounding=ROUND_DOWN)
        second_prize = (pool * Decimal("0.30")).quantize(_CENT, rounding=ROUND_DOWN)
        third_pool = Decimal("0.00")
    else:
        first_prize = (pool * Decimal("0.50")).quantize(_CENT, rounding=ROUND_DOWN)
        second_prize = (pool * Decimal("0.30")).quantize(_CENT, rounding=ROUND_DOWN)
        third_pool = (pool * Decimal("0.20")).quantize(_CENT, rounding=ROUND_DOWN)

    rows: list[RecordedPlacement] = [
        {
            "team_id": int(champion_id),
            "place_from": 1,
            "place_to": 1,
            "eliminated_round": None,
            "prize_amount": first_prize,
        }
    ]

    next_place = 2
    for round_no in sorted(losers_by_round.keys(), reverse=True):
        losers = losers_by_round[round_no]
        place_from = next_place
        place_to = next_place + len(losers) - 1

        if place_from == 2:
            prize = second_prize
        elif place_from == 3:
            prize = (third_pool / Decimal(len(losers))).quantize(
                _CENT, rounding=ROUND_DOWN
            )
        else:
            prize = Decimal("0.00")

        for team_id in losers:
            rows.append(
                {
                    "team_id": team_id,
                    "place_from": place_from,
                    "place_to": place_to,
                    "eliminated_round": round_no,
                    "prize_amount": prize,
                }
            )

        next_place += len(losers)

    return rows


def finish_tournament_and_record_placements(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
    note: str | None = None,
) -> list[RecordedPlacement]:
    """Transition an ongoing tournament to 'finished' and freeze all placements (FR-001)."""
    clean_note: str | None = None
    if note is not None:
        clean_note = note.strip() or None
        if clean_note is not None and len(clean_note) > _MAX_NOTE_LENGTH:
            raise ValidationError(
                f"Note must be at most {_MAX_NOTE_LENGTH} characters."
            )

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT tournament_id, organizer_id, status, prize_pool
            FROM tournaments
            WHERE tournament_id = %s
            FOR UPDATE
            """,
            (tournament_id,),
        )
        tournament = cur.fetchone()
        if tournament is None:
            raise NotFoundError(f"Tournament {tournament_id} does not exist.")
        if tournament["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can finish this tournament."
            )
        if tournament["status"] != "ongoing":
            raise BusinessRuleError(
                f"Tournament {tournament_id} cannot be finished from status "
                f"'{tournament['status']}' (must be 'ongoing')."
            )

        cur.execute(
            """
            SELECT match_id, round_no, match_no, team1_id, team2_id,
                   winner_team_id, status, next_match_id
            FROM matches
            WHERE tournament_id = %s
              AND status <> 'bye'
            ORDER BY round_no DESC, match_no ASC
            """,
            (tournament_id,),
        )
        matches = cur.fetchall()
        if not matches:
            raise BusinessRuleError(
                f"Tournament {tournament_id} has no played matches."
            )

        incomplete = [m["match_id"] for m in matches if m["status"] != "completed"]
        if incomplete:
            raise BusinessRuleError(
                f"Tournament {tournament_id} still has incomplete matches: {incomplete}"
            )

        placement_rows = calculate_placements(matches, tournament["prize_pool"])

        cur.execute(
            """
            UPDATE tournaments
            SET status = 'finished'
            WHERE tournament_id = %s
            """,
            (tournament_id,),
        )

        cur.execute(
            """
            INSERT INTO tournament_status_history
                (tournament_id, old_status, new_status, changed_by, note)
            VALUES (%s, %s, 'finished', %s, %s)
            """,
            (tournament_id, tournament["status"], actor_user_id, clean_note),
        )

        seen_tiers: dict[int, tuple[int, int, int, int | None, Decimal]] = {}
        for row in placement_rows:
            pf = row["place_from"]
            if pf not in seen_tiers:
                seen_tiers[pf] = (
                    tournament_id,
                    pf,
                    row["place_to"],
                    row["eliminated_round"],
                    row["prize_amount"],
                )

        cur.executemany(
            """
            INSERT INTO placement_tiers
                (tournament_id, place_from, place_to, eliminated_round, prize_amount)
            VALUES (%s, %s, %s, %s, %s)
            """,
            list(seen_tiers.values()),
        )

        cur.executemany(
            """
            INSERT INTO placements (tournament_id, team_id, place_from)
            VALUES (%s, %s, %s)
            """,
            [
                (
                    tournament_id,
                    row["team_id"],
                    row["place_from"],
                )
                for row in placement_rows
            ],
        )

    return placement_rows


def get_tournament_placements(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> list[TournamentPlacementRow]:
    """Return recorded final placements and prizes for a tournament (FR-002)."""
    ensure_tournament_exists(conn, tournament_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT p.tournament_id,
                   p.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   p.place_from,
                   pt.place_to,
                   pt.eliminated_round,
                   pt.prize_amount,
                   p.recorded_at
            FROM placements p
            JOIN placement_tiers pt
              ON pt.tournament_id = p.tournament_id
             AND pt.place_from = p.place_from
            JOIN teams t ON t.team_id = p.team_id
            WHERE p.tournament_id = %s
            ORDER BY p.place_from ASC, t.name ASC
            """,
            (tournament_id,),
        )
        return cur.fetchall()
