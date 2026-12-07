"""Application configuration.

Values may be overridden with environment variables of the same name.
Runtime-configurable options (upload mode, approval mode, ...) live in the
database instead and are editable by the admin in the web UI -- the defaults
for those are in DEFAULT_SETTINGS below.
"""
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", "sqlite:///" + os.path.join(BASE_DIR, "instance", "gallery.db")
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(BASE_DIR, "instance", "uploads"))
    THUMB_DIR = os.environ.get("THUMB_DIR", os.path.join(BASE_DIR, "instance", "thumbs"))

    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_UPLOAD_MB", "25")) * 1024 * 1024
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}
    THUMB_SIZE = (400, 400)

    # Default admin account, created on first start if it does not exist.
    DEFAULT_ADMIN_USERNAME = os.environ.get("DEFAULT_ADMIN_USERNAME", "admin")
    DEFAULT_ADMIN_PASSWORD = os.environ.get("DEFAULT_ADMIN_PASSWORD", "admin")

    # Defaults for the admin-editable settings stored in the database.
    DEFAULT_SETTINGS = {
        "site_title": "HS Gallery",
        # open        -> anyone may upload
        # users_only  -> only logged-in users may upload
        "upload_mode": "open",
        # auto   -> uploads are visible immediately
        # review -> uploads wait for admin approval
        "approval_mode": "auto",
        # allow visitors to create their own accounts
        "allow_registration": "1",
        # new self-registered accounts stay disabled until an admin approves them
        "require_account_approval": "1",
    }
