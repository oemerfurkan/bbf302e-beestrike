"""HTML views for matches and brackets.

Owner:  Muhammet Ahmet Saydam
Prefix: /matches (registered in app/__init__.py)
Core:   app.system.matches (Flask-free domain + raw SQL layer)
Spec:   docs/matches.md, docs/endpoints.md
"""
from __future__ import annotations

from flask import render_template

from . import views_bp


@views_bp.route("")
@views_bp.route("/")
def index():
    return render_template("matches/index.html")


@views_bp.route("/tournaments/<int:tournament_id>")
def bracket(tournament_id: int):
    return render_template("matches/bracket.html", tournament_id=tournament_id)


@views_bp.route("/upcoming")
def upcoming():
    return render_template("matches/upcoming.html")
