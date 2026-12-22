"""Pure unit tests for placement and prize calculation (docs/stats.md BS-001..BS-003)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.system.core.errors import BusinessRuleError, ValidationError
from app.system.stats import calculate_placements


@pytest.mark.unit
def test_two_team_tournament_splits_70_30_with_round_down():
    matches = [
        {
            "round_no": 1,
            "team1_id": 10,
            "team2_id": 20,
            "winner_team_id": 10,
            "next_match_id": None,
        }
    ]
    rows = calculate_placements(matches, Decimal("100.01"))
    assert rows == [
        {
            "team_id": 10,
            "place_from": 1,
            "place_to": 1,
            "eliminated_round": None,
            "prize_amount": Decimal("70.00"),
        },
        {
            "team_id": 20,
            "place_from": 2,
            "place_to": 2,
            "eliminated_round": 1,
            "prize_amount": Decimal("30.00"),
        },
    ]
    assert sum(r["prize_amount"] for r in rows) <= Decimal("100.01")


@pytest.mark.unit
def test_three_team_tournament_gives_full_20_percent_to_sole_third_place():
    # Team 1 had a round-1 bye; Team 2 beat Team 3 in round 1; Team 1 beat Team 2 in final.
    matches = [
        {
            "round_no": 2,
            "team1_id": 1,
            "team2_id": 2,
            "winner_team_id": 1,
            "next_match_id": None,
        },
        {
            "round_no": 1,
            "team1_id": 2,
            "team2_id": 3,
            "winner_team_id": 2,
            "next_match_id": 99,
        },
    ]
    rows = calculate_placements(matches, Decimal("1000.00"))
    assert [
        (
            r["team_id"],
            r["place_from"],
            r["place_to"],
            r["eliminated_round"],
            r["prize_amount"],
        )
        for r in rows
    ] == [
        (1, 1, 1, None, Decimal("500.00")),
        (2, 2, 2, 2, Decimal("300.00")),
        (3, 3, 3, 1, Decimal("200.00")),
    ]


@pytest.mark.unit
def test_four_team_tournament_shares_third_equally_and_rounds_down():
    matches = [
        {
            "round_no": 2,
            "team1_id": 1,
            "team2_id": 2,
            "winner_team_id": 1,
            "next_match_id": None,
        },
        {
            "round_no": 1,
            "team1_id": 1,
            "team2_id": 3,
            "winner_team_id": 1,
            "next_match_id": 10,
        },
        {
            "round_no": 1,
            "team1_id": 2,
            "team2_id": 4,
            "winner_team_id": 2,
            "next_match_id": 10,
        },
    ]
    rows = calculate_placements(matches, Decimal("25.05"))
    # 50% -> 12.525 -> 12.52; 30% -> 7.515 -> 7.51; 20% -> 5.01 / 2 -> 2.505 -> 2.50 each
    assert [
        (r["team_id"], r["place_from"], r["place_to"], r["prize_amount"]) for r in rows
    ] == [
        (1, 1, 1, Decimal("12.52")),
        (2, 2, 2, Decimal("7.51")),
        (3, 3, 4, Decimal("2.50")),
        (4, 3, 4, Decimal("2.50")),
    ]
    assert sum(r["prize_amount"] for r in rows) <= Decimal("25.05")


@pytest.mark.unit
def test_eight_team_tournament_places_5th_to_8th_with_zero_prize():
    matches = [
        {
            "round_no": 3,
            "team1_id": 1,
            "team2_id": 2,
            "winner_team_id": 1,
            "next_match_id": None,
        },
        {
            "round_no": 2,
            "team1_id": 1,
            "team2_id": 3,
            "winner_team_id": 1,
            "next_match_id": 7,
        },
        {
            "round_no": 2,
            "team1_id": 2,
            "team2_id": 4,
            "winner_team_id": 2,
            "next_match_id": 7,
        },
        {
            "round_no": 1,
            "team1_id": 1,
            "team2_id": 5,
            "winner_team_id": 1,
            "next_match_id": 5,
        },
        {
            "round_no": 1,
            "team1_id": 3,
            "team2_id": 6,
            "winner_team_id": 3,
            "next_match_id": 5,
        },
        {
            "round_no": 1,
            "team1_id": 2,
            "team2_id": 7,
            "winner_team_id": 2,
            "next_match_id": 6,
        },
        {
            "round_no": 1,
            "team1_id": 4,
            "team2_id": 8,
            "winner_team_id": 4,
            "next_match_id": 6,
        },
    ]
    rows = calculate_placements(matches, Decimal("500.00"))
    by_team = {r["team_id"]: r for r in rows}

    assert by_team[1]["place_from"] == 1 and by_team[1]["prize_amount"] == Decimal(
        "250.00"
    )
    assert by_team[2]["place_from"] == 2 and by_team[2]["prize_amount"] == Decimal(
        "150.00"
    )
    for tid in (3, 4):
        assert (by_team[tid]["place_from"], by_team[tid]["place_to"]) == (3, 4)
        assert by_team[tid]["eliminated_round"] == 2
        assert by_team[tid]["prize_amount"] == Decimal("50.00")
    for tid in (5, 6, 7, 8):
        assert (by_team[tid]["place_from"], by_team[tid]["place_to"]) == (5, 8)
        assert by_team[tid]["eliminated_round"] == 1
        assert by_team[tid]["prize_amount"] == Decimal("0.00")


@pytest.mark.unit
def test_zero_prize_pool_gives_all_zero_prizes():
    matches = [
        {
            "round_no": 1,
            "team1_id": 1,
            "team2_id": 2,
            "winner_team_id": 2,
            "next_match_id": None,
        }
    ]
    rows = calculate_placements(matches, Decimal("0.00"))
    assert all(r["prize_amount"] == Decimal("0.00") for r in rows)


@pytest.mark.unit
def test_calculate_placements_rejects_invalid_inputs():
    with pytest.raises(BusinessRuleError, match="exactly one final"):
        calculate_placements([], Decimal("100.00"))

    with pytest.raises(BusinessRuleError, match="official winner"):
        calculate_placements(
            [
                {
                    "round_no": 1,
                    "team1_id": 1,
                    "team2_id": 2,
                    "winner_team_id": None,
                    "next_match_id": None,
                }
            ],
            Decimal("100.00"),
        )

    with pytest.raises(BusinessRuleError, match="completed"):
        calculate_placements(
            [
                {
                    "round_no": 2,
                    "team1_id": 1,
                    "team2_id": 2,
                    "winner_team_id": 1,
                    "next_match_id": None,
                },
                {
                    "round_no": 1,
                    "team1_id": 1,
                    "team2_id": 3,
                    "winner_team_id": None,
                    "next_match_id": 9,
                },
            ],
            Decimal("100.00"),
        )

    with pytest.raises(ValidationError, match="negative"):
        calculate_placements(
            [
                {
                    "round_no": 1,
                    "team1_id": 1,
                    "team2_id": 2,
                    "winner_team_id": 1,
                    "next_match_id": None,
                }
            ],
            Decimal("-1.00"),
        )
