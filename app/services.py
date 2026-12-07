"""Settings store, slug helpers and image handling."""
import os
import secrets
import string
import uuid

from flask import current_app, session
from PIL import Image, ImageOps

from .models import Setting, db


# --------------------------------------------------------------------------- #
# Admin-editable settings
# --------------------------------------------------------------------------- #
def get_setting(key, default=None):
    row = db.session.get(Setting, key)
    if row is not None:
        return row.value
    if default is not None:
        return default
    return current_app.config["DEFAULT_SETTINGS"].get(key)


def set_setting(key, value):
    row = db.session.get(Setting, key)
    if row is None:
        row = Setting(key=key)
        db.session.add(row)
    row.value = str(value)


def all_settings():
    values = dict(current_app.config["DEFAULT_SETTINGS"])
    for row in Setting.query.all():
        values[row.key] = row.value
    return values


def seed_settings():
    """Insert any settings missing from the database with their defaults."""
    for key, value in current_app.config["DEFAULT_SETTINGS"].items():
        if db.session.get(Setting, key) is None:
            db.session.add(Setting(key=key, value=value))
    db.session.commit()


def registration_open():
    return get_setting("allow_registration") == "1"


def requires_review():
    return get_setting("approval_mode") == "review"


def anonymous_uploads_allowed():
    return get_setting("upload_mode") == "open"


def require_account_approval():
    return get_setting("require_account_approval") == "1"


# --------------------------------------------------------------------------- #
# CSRF
# --------------------------------------------------------------------------- #
def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def csrf_valid(submitted):
    expected = session.get("_csrf_token")
    return bool(expected) and bool(submitted) and secrets.compare_digest(expected, submitted)


# --------------------------------------------------------------------------- #
# Slugs
# --------------------------------------------------------------------------- #
SLUG_ALPHABET = string.ascii_lowercase + string.digits
SLUG_LENGTH = 12


def unique_slug(model):
    """A random, unused slug for a share link.

    The slug is independent of the gallery's name, so renaming a gallery never
    changes its link, and links to hidden galleries cannot be guessed from the
    name.
    """
    while True:
        slug = "".join(secrets.choice(SLUG_ALPHABET) for _ in range(SLUG_LENGTH))
        if model.query.filter_by(slug=slug).first() is None:
            return slug


# --------------------------------------------------------------------------- #
# Images
# --------------------------------------------------------------------------- #
def allowed_file(filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in current_app.config["ALLOWED_EXTENSIONS"]


def ensure_dirs():
    for key in ("UPLOAD_DIR", "THUMB_DIR"):
        os.makedirs(current_app.config[key], exist_ok=True)


def save_image(file_storage):
    """Validate and store an uploaded image.

    Returns (filename, thumb_filename). Raises ValueError if the upload is not
    a usable image.
    """
    if not file_storage or not file_storage.filename:
        raise ValueError("No file was selected.")
    if not allowed_file(file_storage.filename):
        allowed = ", ".join(sorted(current_app.config["ALLOWED_EXTENSIONS"]))
        raise ValueError(f"Unsupported file type. Allowed types: {allowed}.")

    ensure_dirs()
    ext = file_storage.filename.rsplit(".", 1)[-1].lower()
    name = f"{uuid.uuid4().hex}.{ext}"
    path = os.path.join(current_app.config["UPLOAD_DIR"], name)
    thumb_path = os.path.join(current_app.config["THUMB_DIR"], name)

    file_storage.save(path)
    try:
        # Verify the bytes really are an image, then build the thumbnail.
        with Image.open(path) as probe:
            probe.verify()
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA", "L"):
                img = img.convert("RGB")
            img.thumbnail(current_app.config["THUMB_SIZE"])
            img.save(thumb_path)
    except Exception as exc:  # noqa: BLE001 - any decode failure means reject
        delete_files(name)
        raise ValueError("That file could not be read as an image.") from exc

    return name, name


def delete_files(filename):
    for key in ("UPLOAD_DIR", "THUMB_DIR"):
        path = os.path.join(current_app.config[key], filename)
        if os.path.exists(path):
            os.remove(path)
