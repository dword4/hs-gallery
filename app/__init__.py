"""Application factory."""
import os

from flask import Flask, abort, flash, redirect, request, url_for
from flask_login import LoginManager

from config import Config
from .models import Gallery, Photo, User, db
from .services import all_settings, csrf_token, csrf_valid, ensure_dirs, seed_settings

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Please sign in to continue."


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_class)

    os.makedirs(os.path.dirname(app.config["SQLALCHEMY_DATABASE_URI"].replace("sqlite:///", "")),
                exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)

    from .views import auth, admin, galleries

    app.register_blueprint(auth.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(galleries.bp)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.before_request
    def drop_unapproved_sessions():
        """End the session of an account whose approval was revoked."""
        from flask_login import current_user, logout_user

        if current_user.is_authenticated and not (
            current_user.is_admin or current_user.is_approved
        ):
            logout_user()
            flash("Your account is waiting for approval by an administrator.", "error")

    @app.before_request
    def check_csrf():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if not csrf_valid(request.form.get("csrf_token")):
                abort(400, "Invalid or missing CSRF token. Please try again.")

    @app.context_processor
    def template_globals():
        from .access import can_manage, can_upload, is_admin, is_approved

        return {
            "csrf_token": csrf_token,
            "settings": all_settings(),
            "can_manage": can_manage,
            "can_upload": can_upload,
            "is_admin": is_admin,
            "is_approved": is_approved,
            "Gallery": Gallery,
            "Photo": Photo,
        }

    @app.errorhandler(413)
    def too_large(_error):
        limit = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        flash(f"That file is too large (limit {limit} MB).", "error")
        return redirect(url_for("galleries.index")), 302

    register_error_pages(app)

    with app.app_context():
        ensure_dirs()
        db.create_all()
        upgrade_schema()
        seed_settings()
        create_default_admin(app)

    return app


def create_default_admin(app):
    """Create the configured default admin account if it is missing."""
    username = app.config["DEFAULT_ADMIN_USERNAME"]
    if User.query.filter_by(username=username).first():
        return
    admin = User(username=username, is_admin=True, is_approved=True)
    admin.set_password(app.config["DEFAULT_ADMIN_PASSWORD"])
    db.session.add(admin)
    db.session.commit()
    app.logger.info("Created default admin account '%s'.", username)


def register_error_pages(app):
    from flask import render_template
    from werkzeug.exceptions import HTTPException

    def handler(error):
        if not isinstance(error, HTTPException):
            raise error
        return (
            render_template(
                "error.html", code=error.code, name=error.name, description=error.description
            ),
            error.code,
        )

    for code in (400, 403, 404, 405, 500):
        app.register_error_handler(code, handler)


def upgrade_schema():
    """Add columns introduced after a database was first created.

    Small stand-in for a migration tool: SQLite only gains columns here, never
    loses them, so it is safe to run on every start.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    additions = {
        "user": {"is_approved": "BOOLEAN NOT NULL DEFAULT 1"},
        "gallery": {"allow_anonymous_uploads": "BOOLEAN NOT NULL DEFAULT 0"},
    }
    for table, columns in additions.items():
        if not inspector.has_table(table):
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        for name, ddl in columns.items():
            if name not in existing:
                db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
    db.session.commit()
