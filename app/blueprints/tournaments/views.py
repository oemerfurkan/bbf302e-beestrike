"""HTML views for tournaments and registrations.

Owner:  Muhammet Ahmet Saydam / Mehmet Raşit Arda
Prefix: /tournaments (registered in app/__init__.py)
Core:   app.system.tournaments (Flask-free domain + raw SQL layer)
Spec:   docs/tournaments.md, docs/endpoints.md
"""
from __future__ import annotations

from flask import render_template

from . import views_bp


@views_bp.route("")
@views_bp.route("/")
def index():
    return render_template("tournaments/index.html")


@views_bp.route("/<int:tournament_id>")
def detail(tournament_id: int):
    return render_template("tournaments/detail.html", tournament_id=tournament_id)


@views_bp.route("/<int:tournament_id>/registrations")
def registrations(tournament_id: int):
    return render_template(
        "tournaments/registrations.html", tournament_id=tournament_id
    )
