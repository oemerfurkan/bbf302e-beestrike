from flask import Blueprint

api_bp = Blueprint("teams_api", __name__)
views_bp = Blueprint("teams", __name__)

from . import api, views  # noqa: E402,F401

# Backward-compat alias
bp = views_bp
