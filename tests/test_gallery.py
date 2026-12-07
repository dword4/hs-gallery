"""End-to-end tests over the Flask test client."""
import io
import os
import re
import shutil
import tempfile

import pytest
from PIL import Image

from app import create_app
from app.models import Gallery, Photo, User, db
from config import Config


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp()
    class TestConfig(Config):
        TESTING = True
        SECRET_KEY = "test"
        SQLALCHEMY_DATABASE_URI = "sqlite:///" + os.path.join(tmp, "test.db")
        UPLOAD_DIR = os.path.join(tmp, "uploads")
        THUMB_DIR = os.path.join(tmp, "thumbs")
        WTF_CSRF_ENABLED = False

    application = create_app(TestConfig)
    yield application
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture()
def client(app):
    return app.test_client()


def image_bytes(color="red"):
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(buf, format="PNG")
    buf.seek(0)
    return buf


def token(client, path="/login"):
    """Fetch a page so the session has a CSRF token, and return the token."""
    html = client.get(path, follow_redirects=True).get_data(as_text=True)
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, f"no csrf token on {path}"
    return match.group(1)


def login(client, username="admin", password="admin"):
    return client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": token(client)},
        follow_redirects=True,
    )


def make_gallery(client, name, visibility="public", password=""):
    csrf = token(client, "/galleries/new")
    resp = client.post(
        "/galleries/new",
        data={"name": name, "visibility": visibility, "password": password,
              "description": "", "csrf_token": csrf},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    return gallery_slug(resp)


def gallery_slug(resp):
    """The slug of the gallery page a create/edit request redirected to."""
    match = re.fullmatch(r"/g/([^/]+)", resp.request.path)
    assert match, resp.request.path
    return match.group(1)


def set_settings(client, upload_mode="open", approval_mode="auto", allow_registration="on",
                 require_account_approval="on"):
    """Post the admin settings form. Unset checkboxes are simply omitted."""
    data = {"upload_mode": upload_mode, "approval_mode": approval_mode,
            "site_title": "HS Gallery", "csrf_token": token(client, "/admin/settings")}
    if allow_registration:
        data["allow_registration"] = allow_registration
    if require_account_approval:
        data["require_account_approval"] = require_account_approval
    return client.post("/admin/settings", data=data, follow_redirects=True)


def register(client, username="newbie", password="pass"):
    return client.post(
        "/register",
        data={"username": username, "password": password, "confirm": password,
              "csrf_token": token(client, "/register")},
        follow_redirects=True,
    )


def approve(client, username):
    """As an admin: approve a pending account."""
    with client.application.app_context():
        uid = User.query.filter_by(username=username).first().id
    return client.post(f"/admin/users/{uid}/update",
                       data={"action": "approve", "csrf_token": token(client, "/admin/users")},
                       follow_redirects=True)


def logout(client):
    return client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)


def upload(client, slug, color="red", name="pic.png"):
    csrf = token(client, f"/g/{slug}/upload")
    return client.post(
        f"/g/{slug}/upload",
        data={"photos": (image_bytes(color), name), "csrf_token": csrf},
        content_type="multipart/form-data",
        follow_redirects=True,
    )


# --------------------------------------------------------------------------- #
def test_default_admin_exists(app):
    with app.app_context():
        admin = User.query.filter_by(username="admin").first()
        assert admin is not None and admin.is_admin
        assert admin.check_password("admin")


def test_csrf_required(client):
    assert client.post("/login", data={"username": "admin", "password": "admin"}).status_code == 400


def test_admin_login_and_settings(client, app):
    assert b"Signed in as admin" in login(client).data
    assert set_settings(client, "users_only", "review").status_code == 200
    with app.app_context():
        from app.services import get_setting
        assert get_setting("upload_mode") == "users_only"
        assert get_setting("approval_mode") == "review"


def test_anonymous_upload_open_mode(client, app):
    login(client)
    slug = make_gallery(client, "Open Gallery")
    set_settings(client, "open", "auto")
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    assert b"Uploaded 1 image" in upload(client, slug).data
    with app.app_context():
        photo = Photo.query.one()
        assert photo.status == Photo.APPROVED
        assert photo.uploader_id is None
    # The image and its thumbnail are served.
    assert client.get("/photo/1/file").status_code == 200
    assert client.get("/photo/1/thumb").status_code == 200


def test_users_only_mode_blocks_anonymous_upload(client):
    login(client)
    slug = make_gallery(client, "Members Gallery")
    set_settings(client, "users_only", "auto")
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    resp = client.get(f"/g/{slug}/upload", follow_redirects=True)
    assert b"only accepts uploads from signed-in users" in resp.data
    # And the POST is refused too.
    csrf = token(client, "/login")
    resp = client.post(f"/g/{slug}/upload",
                       data={"photos": (image_bytes(), "x.png"), "csrf_token": csrf},
                       content_type="multipart/form-data", follow_redirects=True)
    assert b"only accepts uploads from signed-in users" in resp.data


def test_review_mode_hides_until_approved(client, app):
    login(client)
    slug = make_gallery(client, "Reviewed")
    set_settings(client, "open", "review")
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    assert b"once an admin approves" in upload(client, slug).data
    with app.app_context():
        assert Photo.query.one().status == Photo.PENDING
    # Anonymous visitors see neither the photo nor its file.
    assert b"No photos in this gallery" in client.get(f"/g/{slug}").data
    assert client.get("/photo/1/file").status_code == 404

    login(client)
    assert b"1" in client.get("/admin/review").data
    client.post("/admin/review/bulk",
                data={"photo_ids": ["1"], "decision": "approve",
                      "csrf_token": token(client, "/admin/review")},
                follow_redirects=True)
    with app.app_context():
        assert Photo.query.one().status == Photo.APPROVED
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)
    assert client.get("/photo/1/file").status_code == 200


def test_owner_upload_skips_review(client, app):
    login(client)
    slug = make_gallery(client, "Owner Gallery")
    set_settings(client, "open", "review")
    upload(client, slug)
    with app.app_context():
        assert Photo.query.one().status == Photo.APPROVED


def test_password_gallery(client):
    login(client)
    slug = make_gallery(client, "Secret", visibility="password", password="hunter2")
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    # Listed on the home page, but the contents need the password.
    assert b"Secret" in client.get("/").data
    assert b"password protected" in client.get(f"/g/{slug}").data

    csrf = token(client, f"/g/{slug}")
    assert b"Incorrect gallery password" in client.post(
        f"/g/{slug}/unlock", data={"password": "nope", "csrf_token": csrf}, follow_redirects=True
    ).data
    resp = client.post(f"/g/{slug}/unlock", data={"password": "hunter2", "csrf_token": csrf},
                       follow_redirects=True)
    assert b"No photos in this gallery" in resp.data


def test_hidden_gallery_unlisted_but_reachable_by_link(client, app):
    login(client)
    slug = make_gallery(client, "Hidden One", visibility="hidden")
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    assert b"Hidden One" not in client.get("/").data          # unlisted
    assert client.get(f"/g/{slug}").status_code == 200      # link works

    # A user on the access list sees it listed; another user does not.
    with app.app_context():
        for name in ("friend", "stranger"):
            user = User(username=name, is_approved=True)
            user.set_password("pw")
            db.session.add(user)
        db.session.commit()
        gallery = Gallery.query.filter_by(slug=slug).first()
        gallery.allowed_users.append(User.query.filter_by(username="friend").first())
        db.session.commit()

    login(client, "friend", "pw")
    assert b"Hidden One" in client.get("/").data
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    login(client, "stranger", "pw")
    assert b"Hidden One" not in client.get("/").data


def test_access_list_bypasses_gallery_password(client, app):
    login(client)
    slug = make_gallery(client, "Locked", visibility="password", password="pw")
    with app.app_context():
        user = User(username="guest", is_approved=True)
        user.set_password("pw")
        db.session.add(user)
        db.session.commit()
    client.post(f"/g/{slug}/access",
                data={"action": "add", "username": "guest",
                      "csrf_token": token(client, f"/g/{slug}/edit")},
                follow_redirects=True)
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    login(client, "guest", "pw")
    assert b"password protected" not in client.get(f"/g/{slug}").data


def test_non_owner_cannot_manage_gallery(client, app):
    login(client)
    slug = make_gallery(client, "Mine")
    with app.app_context():
        user = User(username="other", is_approved=True)
        user.set_password("pw")
        db.session.add(user)
        db.session.commit()
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    login(client, "other", "pw")
    assert client.get(f"/g/{slug}/edit").status_code == 403
    assert client.get("/admin/settings").status_code == 403


def test_registration_can_be_disabled(client):
    login(client)
    set_settings(client, allow_registration=None)
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)
    resp = client.get("/register", follow_redirects=True)
    assert b"registration is disabled" in resp.data


def test_registration_and_user_upload(client, app):
    """Approval turned off: a new account can sign in and upload right away."""
    login(client)
    slug = make_gallery(client, "Community")
    set_settings(client, "users_only", "auto", require_account_approval=None)
    logout(client)

    assert b"your account has been created" in register(client).data.lower()
    with app.app_context():
        assert User.query.filter_by(username="newbie").one().is_approved
    assert b"Uploaded 1 image" in upload(client, slug).data
    with app.app_context():
        assert Photo.query.one().uploader.username == "newbie"


def test_non_image_upload_is_rejected(client, app):
    login(client)
    slug = make_gallery(client, "Strict")
    csrf = token(client, f"/g/{slug}/upload")
    resp = client.post(f"/g/{slug}/upload",
                       data={"photos": (io.BytesIO(b"not an image"), "evil.png"),
                             "csrf_token": csrf},
                       content_type="multipart/form-data", follow_redirects=True)
    assert b"could not be read as an image" in resp.data
    with app.app_context():
        assert Photo.query.count() == 0


def test_photo_and_gallery_deletion_removes_files(client, app):
    login(client)
    slug = make_gallery(client, "Temp")
    upload(client, slug)
    with app.app_context():
        photo = Photo.query.one()
        path = os.path.join(app.config["UPLOAD_DIR"], photo.filename)
        assert os.path.exists(path)
    client.post("/photo/1/delete", data={"csrf_token": token(client, "/")}, follow_redirects=True)
    assert not os.path.exists(path)

    upload(client, slug)
    with app.app_context():
        path = os.path.join(app.config["UPLOAD_DIR"], Photo.query.one().filename)
    client.post(f"/g/{slug}/delete", data={"csrf_token": token(client, "/")}, follow_redirects=True)
    assert not os.path.exists(path)
    with app.app_context():
        assert Gallery.query.count() == 0 and Photo.query.count() == 0


def test_admin_user_management(client, app):
    login(client)
    client.post("/admin/users/new",
                data={"username": "mod", "password": "modpass", "is_admin": "on",
                      "csrf_token": token(client, "/admin/users")},
                follow_redirects=True)
    with app.app_context():
        user = User.query.filter_by(username="mod").first()
        assert user.is_admin
        uid = user.id
    client.post(f"/admin/users/{uid}/update",
                data={"action": "toggle_admin", "csrf_token": token(client, "/admin/users")},
                follow_redirects=True)
    with app.app_context():
        assert not db.session.get(User, uid).is_admin
    client.post(f"/admin/users/{uid}/update",
                data={"action": "delete", "csrf_token": token(client, "/admin/users")},
                follow_redirects=True)
    with app.app_context():
        assert db.session.get(User, uid) is None


def test_last_admin_protected(client, app):
    login(client)
    with app.app_context():
        uid = User.query.filter_by(username="admin").first().id
    resp = client.post(f"/admin/users/{uid}/update",
                       data={"action": "delete", "csrf_token": token(client, "/admin/users")},
                       follow_redirects=True)
    assert b"cannot delete your own account" in resp.data
    with app.app_context():
        assert db.session.get(User, uid) is not None


def test_multiple_images_in_one_upload(client, app):
    login(client)
    slug = make_gallery(client, "Batch")
    csrf = token(client, f"/g/{slug}/upload")
    resp = client.post(
        f"/g/{slug}/upload",
        data={
            "photos": [
                (image_bytes("red"), "one.png"),
                (image_bytes("green"), "two.png"),
                (image_bytes("blue"), "three.png"),
            ],
            "csrf_token": csrf,
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Uploaded 3 image" in resp.data
    with app.app_context():
        photos = Photo.query.all()
        assert len(photos) == 3
        assert {p.original_name for p in photos} == {"one.png", "two.png", "three.png"}
        # Each photo got its own stored file and thumbnail.
        assert len({p.filename for p in photos}) == 3
        for photo in photos:
            assert os.path.exists(os.path.join(app.config["UPLOAD_DIR"], photo.filename))
            assert os.path.exists(os.path.join(app.config["THUMB_DIR"], photo.thumb_filename))


def test_batch_upload_keeps_good_files_when_one_is_bad(client, app):
    login(client)
    slug = make_gallery(client, "Mixed")
    csrf = token(client, f"/g/{slug}/upload")
    resp = client.post(
        f"/g/{slug}/upload",
        data={
            "photos": [
                (image_bytes("red"), "good.png"),
                (io.BytesIO(b"junk"), "bad.png"),
                (image_bytes("blue"), "also-good.png"),
            ],
            "csrf_token": csrf,
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"bad.png" in resp.data and b"could not be read as an image" in resp.data
    assert b"Uploaded 2 image" in resp.data
    with app.app_context():
        assert {p.original_name for p in Photo.query.all()} == {"good.png", "also-good.png"}


def test_batch_upload_respects_review_mode(client, app):
    login(client)
    slug = make_gallery(client, "Queue")
    set_settings(client, "open", "review")
    client.post("/logout", data={"csrf_token": token(client, "/")}, follow_redirects=True)

    csrf = token(client, f"/g/{slug}/upload")
    resp = client.post(
        f"/g/{slug}/upload",
        data={"photos": [(image_bytes("red"), "a.png"), (image_bytes("blue"), "b.png")],
              "csrf_token": csrf},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Uploaded 2 image" in resp.data and b"once an admin approves" in resp.data
    with app.app_context():
        assert {p.status for p in Photo.query.all()} == {Photo.PENDING}


# --------------------------------------------------------------------------- #
# Account approval
# --------------------------------------------------------------------------- #
def test_new_account_is_pending_and_cannot_sign_in(client, app):
    resp = register(client)
    assert b"administrator has to approve it" in resp.data
    assert b"newbie" in resp.data          # the name to quote to the admin
    with app.app_context():
        user = User.query.filter_by(username="newbie").one()
        assert not user.is_approved
    # No session was created by registering.
    assert b"Sign in" in client.get("/").data

    resp = login(client, "newbie", "pass")
    assert b"waiting for approval by an administrator" in resp.data
    assert b"Signed in as" not in resp.data


def test_admin_approval_lets_the_account_in(client, app):
    register(client)
    login(client)
    assert b"Waiting for approval" in client.get("/admin/users").data
    assert b"1</span> accounts awaiting approval" in client.get("/admin/").data
    assert b"They can sign in now" in approve(client, "newbie").data
    logout(client)

    assert b"Signed in as newbie" in login(client, "newbie", "pass").data
    with app.app_context():
        assert User.query.filter_by(username="newbie").one().is_approved


def test_pending_account_cannot_upload_or_create(client, app):
    """Belt and braces: a pending session is refused even if one exists."""
    login(client)
    slug = make_gallery(client, "Members Only")
    set_settings(client, "users_only", "auto")
    logout(client)
    register(client)

    # Force a session for the pending account, bypassing the login form.
    with app.app_context():
        uid = User.query.filter_by(username="newbie").one().id
    with client.session_transaction() as session:
        session["_user_id"] = str(uid)
        session["_fresh"] = True

    # The request-level guard ends the session and nothing can be uploaded.
    resp = client.get("/galleries/new", follow_redirects=True)
    assert b"waiting for approval by an administrator" in resp.data
    resp = upload(client, slug)
    assert b"Uploaded" not in resp.data
    with app.app_context():
        assert Photo.query.count() == 0
        assert Gallery.query.count() == 1


def test_admin_created_accounts_are_approved(client, app):
    login(client)
    client.post("/admin/users/new",
                data={"username": "trusted", "password": "trustme",
                      "csrf_token": token(client, "/admin/users")},
                follow_redirects=True)
    with app.app_context():
        assert User.query.filter_by(username="trusted").one().is_approved
    logout(client)
    assert b"Signed in as trusted" in login(client, "trusted", "trustme").data


def test_revoking_approval_blocks_a_user_again(client, app):
    login(client)
    set_settings(client)
    with app.app_context():
        user = User(username="member", is_approved=True)
        user.set_password("pw12")
        db.session.add(user)
        db.session.commit()
        uid = user.id
    client.post(f"/admin/users/{uid}/update",
                data={"action": "revoke", "csrf_token": token(client, "/admin/users")},
                follow_redirects=True)
    logout(client)
    assert b"waiting for approval" in login(client, "member", "pw12").data


def test_admin_cannot_revoke_own_account(client, app):
    login(client)
    with app.app_context():
        uid = User.query.filter_by(username="admin").one().id
    resp = client.post(f"/admin/users/{uid}/update",
                       data={"action": "revoke", "csrf_token": token(client, "/admin/users")},
                       follow_redirects=True)
    assert b"cannot revoke your own account" in resp.data
    with app.app_context():
        assert User.query.filter_by(username="admin").one().is_approved


# --------------------------------------------------------------------------- #
# Per-gallery guest uploads
# --------------------------------------------------------------------------- #
def make_guest_gallery(client, name="Guestbook", visibility="public"):
    csrf = token(client, "/galleries/new")
    return gallery_slug(client.post("/galleries/new",
                       data={"name": name, "visibility": visibility, "password": "",
                             "description": "", "allow_anonymous_uploads": "on",
                             "csrf_token": csrf},
                       follow_redirects=True))


def test_gallery_guest_uploads_work_in_users_only_mode(client, app):
    login(client)
    slug = make_guest_gallery(client)
    set_settings(client, "users_only", "auto")   # site-wide: accounts required
    logout(client)

    resp = upload(client, slug)
    assert b"Uploaded 1 image" in resp.data
    # ... and they are held for review even though approval_mode is "auto".
    assert b"once an admin approves" in resp.data
    with app.app_context():
        photo = Photo.query.one()
        assert photo.status == Photo.PENDING and photo.uploader_id is None
    assert b"No photos in this gallery" in client.get(f"/g/{slug}").data
    assert client.get("/photo/1/file").status_code == 404

    login(client)
    client.post("/admin/review/bulk",
                data={"photo_ids": ["1"], "decision": "approve",
                      "csrf_token": token(client, "/admin/review")},
                follow_redirects=True)
    logout(client)
    assert client.get("/photo/1/file").status_code == 200


def test_gallery_without_guest_uploads_still_refuses_in_users_only_mode(client, app):
    login(client)
    slug = make_gallery(client, "Closed")
    set_settings(client, "users_only", "auto")
    logout(client)
    resp = upload(client, slug)
    assert b"only accepts uploads from signed-in users" in resp.data
    with app.app_context():
        assert Photo.query.count() == 0


def test_guest_uploads_reviewed_even_when_site_is_open(client, app):
    login(client)
    slug = make_guest_gallery(client, "Open Guestbook")
    set_settings(client, "open", "auto")
    logout(client)
    assert b"once an admin approves" in upload(client, slug).data
    with app.app_context():
        assert Photo.query.one().status == Photo.PENDING


def test_signed_in_uploads_unaffected_by_guest_setting(client, app):
    """An approved member's upload to a guest gallery follows the site setting."""
    login(client)
    slug = make_guest_gallery(client, "Shared")
    set_settings(client, "open", "auto")
    with app.app_context():
        user = User(username="member", is_approved=True)
        user.set_password("pw12")
        db.session.add(user)
        db.session.commit()
    logout(client)

    login(client, "member", "pw12")
    resp = upload(client, slug)
    assert b"Uploaded 1 image" in resp.data and b"once an admin approves" not in resp.data
    with app.app_context():
        assert Photo.query.one().status == Photo.APPROVED


def test_guest_upload_flag_is_editable(client, app):
    login(client)
    slug = make_gallery(client, "Toggle Me")
    with app.app_context():
        assert not Gallery.query.filter_by(slug=slug).one().allow_anonymous_uploads
    client.post(f"/g/{slug}/edit",
                data={"name": "Toggle Me", "visibility": "public", "password": "",
                      "description": "", "allow_anonymous_uploads": "on",
                      "csrf_token": token(client, f"/g/{slug}/edit")},
                follow_redirects=True)
    with app.app_context():
        assert Gallery.query.filter_by(slug=slug).one().allow_anonymous_uploads
    client.post(f"/g/{slug}/edit",
                data={"name": "Toggle Me", "visibility": "public", "password": "",
                      "description": "", "csrf_token": token(client, f"/g/{slug}/edit")},
                follow_redirects=True)
    with app.app_context():
        assert not Gallery.query.filter_by(slug=slug).one().allow_anonymous_uploads


def test_share_link_is_random_and_not_derived_from_name(client, app):
    login(client)
    first = make_gallery(client, "Family Holiday", visibility="hidden")
    second = make_gallery(client, "Family Holiday", visibility="hidden")
    assert first != second
    for slug in (first, second):
        assert "family" not in slug and "holiday" not in slug
        assert re.fullmatch(r"[a-z0-9]{12}", slug)
    assert client.get("/g/family-holiday").status_code == 404


def test_renaming_a_gallery_keeps_its_share_link(client, app):
    login(client)
    slug = make_gallery(client, "Before")
    resp = client.post(f"/g/{slug}/edit",
                       data={"name": "After", "visibility": "public", "password": "",
                             "description": "", "csrf_token": token(client, f"/g/{slug}/edit")},
                       follow_redirects=True)
    assert gallery_slug(resp) == slug
    with app.app_context():
        assert Gallery.query.filter_by(slug=slug).one().name == "After"
    logout(client)
    resp = client.get(f"/g/{slug}")
    assert resp.status_code == 200 and b"After" in resp.data


def test_schema_upgrade_on_an_older_database(tmp_path):
    """A database created before these columns existed gains them on start,
    and its existing accounts stay usable (approved)."""
    import sqlite3

    db_path = tmp_path / "legacy.db"
    con = sqlite3.connect(db_path)
    con.executescript(
        """
        CREATE TABLE user (
            id INTEGER PRIMARY KEY,
            username VARCHAR(64) NOT NULL UNIQUE,
            password_hash VARCHAR(256) NOT NULL,
            is_admin BOOLEAN NOT NULL,
            created_at DATETIME NOT NULL
        );
        CREATE TABLE gallery (
            id INTEGER PRIMARY KEY,
            name VARCHAR(120) NOT NULL,
            slug VARCHAR(140) NOT NULL UNIQUE,
            description TEXT,
            visibility VARCHAR(16) NOT NULL,
            password_hash VARCHAR(256),
            owner_id INTEGER,
            created_at DATETIME NOT NULL
        );
        INSERT INTO user (username, password_hash, is_admin, created_at)
             VALUES ('oldtimer', 'x', 0, '2024-01-01 00:00:00');
        INSERT INTO gallery (name, slug, description, visibility, created_at)
             VALUES ('Old', 'old', '', 'public', '2024-01-01 00:00:00');
        """
    )
    con.commit()
    con.close()

    class LegacyConfig(Config):
        TESTING = True
        SECRET_KEY = "test"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
        UPLOAD_DIR = str(tmp_path / "uploads")
        THUMB_DIR = str(tmp_path / "thumbs")

    application = create_app(LegacyConfig)
    with application.app_context():
        assert User.query.filter_by(username="oldtimer").one().is_approved
        assert Gallery.query.filter_by(slug="old").one().allow_anonymous_uploads is False
        # Starting again over the upgraded database is a no-op.
    create_app(LegacyConfig)
