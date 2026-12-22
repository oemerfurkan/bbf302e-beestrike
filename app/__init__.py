import os

import psycopg
from flask import Flask, render_template, send_from_directory
from psycopg.rows import dict_row

from config import Config

from . import db


def _sync_bootstrap_admins(app: Flask) -> None:
    """Create/activate any bootstrap admins declared in Config.ADMINS on startup."""
    admins = app.config.get("ADMINS") or []
    db_url = app.config.get("DATABASE_URL")
    if app.config.get("TESTING") or not admins or not db_url:
        return
    try:
        from .system.users import ensure_bootstrap_admins

        with psycopg.connect(db_url, row_factory=dict_row, connect_timeout=2) as conn:
            ensure_bootstrap_admins(conn, admins)
            conn.commit()
    except psycopg.Error:
        # Allow commands like `flask routes` or startup before schema init without crashing.
        pass


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)

    # One blueprint area per team member (NFR-14).
    from .blueprints.matches import api_bp as matches_api_bp
    from .blueprints.matches import views_bp as matches_views_bp
    from .blueprints.stats import api_bp as stats_api_bp
    from .blueprints.stats import views_bp as stats_views_bp
    from .blueprints.teams import api_bp as teams_api_bp
    from .blueprints.teams import views_bp as teams_views_bp
    from .blueprints.tournaments import api_bp as tournaments_api_bp
    from .blueprints.tournaments import views_bp as tournaments_views_bp
    from .blueprints.users import api_bp as users_api_bp
    from .blueprints.users import views_bp as users_views_bp

    app.register_blueprint(users_views_bp)
    app.register_blueprint(users_api_bp, url_prefix="/api")
    app.register_blueprint(teams_views_bp, url_prefix="/teams")
    app.register_blueprint(teams_api_bp, url_prefix="/api/teams")
    app.register_blueprint(tournaments_views_bp, url_prefix="/tournaments")
    app.register_blueprint(tournaments_api_bp, url_prefix="/api/tournaments")
    app.register_blueprint(matches_views_bp, url_prefix="/matches")
    app.register_blueprint(matches_api_bp, url_prefix="/api/matches")
    app.register_blueprint(stats_views_bp, url_prefix="/stats")
    app.register_blueprint(stats_api_bp, url_prefix="/api/stats")

    from .blueprints.users.routes import get_current_user

    @app.context_processor
    def inject_current_user():
        return {"current_user": get_current_user()}

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/favicon.ico")
    def favicon():
        return send_from_directory(
            os.path.join(app.root_path, "static", "icons"),
            "favicon.ico",
            mimetype="image/vnd.microsoft.icon",
        )

    _sync_bootstrap_admins(app)

    return app
