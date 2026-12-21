from flask import Blueprint

# New architecture: separate API and views blueprints
api_bp = Blueprint("matches_api", __name__)
views_bp = Blueprint("matches", __name__)

from . import api, views  # noqa: E402,F401

# Backward-compat alias kept for any teammate code that imports `bp`
bp = views_bp
