from flask import Blueprint

api_bp = Blueprint("users_api", __name__)
views_bp = Blueprint("users", __name__)

from . import api, views  # noqa: E402,F401
