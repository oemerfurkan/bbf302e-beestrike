from flask import Blueprint

api_bp = Blueprint("stats_api", __name__)
views_bp = Blueprint("stats", __name__)

from . import api, views  # noqa: E402,F401
