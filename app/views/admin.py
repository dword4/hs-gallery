"""Admin console: site settings, moderation queue and user management."""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..access import admin_required
from ..models import Gallery, Photo, User, db
from ..services import all_settings, delete_files, set_setting

bp = Blueprint("admin", __name__, url_prefix="/admin")

UPLOAD_MODES = {"open": "Anyone may upload (no account needed)",
                "users_only": "Only signed-in users may upload"}
APPROVAL_MODES = {"auto": "Publish uploads immediately",
                  "review": "Hold uploads for admin review"}


@bp.route("/")
@login_required
@admin_required
def dashboard():
    return render_template(
        "admin/dashboard.html",
        pending=Photo.query.filter_by(status=Photo.PENDING).count(),
        pending_users=User.query.filter_by(is_approved=False, is_admin=False).count(),
        photo_count=Photo.query.count(),
        gallery_count=Gallery.query.count(),
        user_count=User.query.count(),
    )


@bp.route("/settings", methods=["GET", "POST"])
@login_required
@admin_required
def settings():
    if request.method == "POST":
        upload_mode = request.form.get("upload_mode")
        approval_mode = request.form.get("approval_mode")
        site_title = request.form.get("site_title", "").strip()
        if upload_mode not in UPLOAD_MODES or approval_mode not in APPROVAL_MODES:
            flash("Unknown setting value.", "error")
        else:
            set_setting("upload_mode", upload_mode)
            set_setting("approval_mode", approval_mode)
            set_setting("allow_registration", "1" if request.form.get("allow_registration") else "0")
            set_setting(
                "require_account_approval",
                "1" if request.form.get("require_account_approval") else "0",
            )
            if site_title:
                set_setting("site_title", site_title)
            db.session.commit()
            flash("Settings saved.", "success")
            return redirect(url_for("admin.settings"))
    return render_template(
        "admin/settings.html",
        current=all_settings(),
        upload_modes=UPLOAD_MODES,
        approval_modes=APPROVAL_MODES,
    )


@bp.route("/review")
@login_required
@admin_required
def review():
    photos = (
        Photo.query.filter_by(status=Photo.PENDING).order_by(Photo.uploaded_at.asc()).all()
    )
    return render_template("admin/review.html", photos=photos)


@bp.route("/review/bulk", methods=["POST"])
@login_required
@admin_required
def review_bulk():
    ids = [int(i) for i in request.form.getlist("photo_ids") if i.isdigit()]
    decision = request.form.get("decision")
    photos = Photo.query.filter(Photo.id.in_(ids)).all() if ids else []
    if decision == "approve":
        for photo in photos:
            photo.status = Photo.APPROVED
    elif decision == "reject":
        for photo in photos:
            photo.status = Photo.REJECTED
    elif decision == "delete":
        for photo in photos:
            delete_files(photo.filename)
            db.session.delete(photo)
    else:
        abort(400)
    db.session.commit()
    flash(f"{len(photos)} photo(s) {decision}d.", "success")
    return redirect(url_for("admin.review"))


@bp.route("/galleries")
@login_required
@admin_required
def galleries():
    return render_template(
        "admin/galleries.html", galleries=Gallery.query.order_by(Gallery.name).all()
    )


@bp.route("/users")
@login_required
@admin_required
def users():
    return render_template(
        "admin/users.html",
        users=User.query.order_by(User.username).all(),
        pending_users=User.query.filter_by(is_approved=False, is_admin=False)
        .order_by(User.created_at)
        .all(),
    )


@bp.route("/users/new", methods=["POST"])
@login_required
@admin_required
def user_create():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if len(username) < 3 or len(password) < 4:
        flash("Username needs 3+ characters and password 4+ characters.", "error")
    elif User.query.filter_by(username=username).first():
        flash("That username is already taken.", "error")
    else:
        user = User(
            username=username,
            is_admin=bool(request.form.get("is_admin")),
            is_approved=True,  # an account the admin creates needs no approval
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash(f"Created user '{username}'.", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/update", methods=["POST"])
@login_required
@admin_required
def user_update(user_id):
    user = db.session.get(User, user_id) or abort(404)
    action = request.form.get("action")
    if action == "password":
        password = request.form.get("password", "")
        if len(password) < 4:
            flash("Password must be at least 4 characters.", "error")
        else:
            user.set_password(password)
            db.session.commit()
            flash(f"Password reset for '{user.username}'.", "success")
    elif action == "approve":
        user.is_approved = True
        db.session.commit()
        flash(f"Approved '{user.username}'. They can sign in now.", "success")
    elif action == "revoke":
        if user.id == current_user.id:
            flash("You cannot revoke your own account.", "error")
        else:
            user.is_approved = False
            db.session.commit()
            flash(f"'{user.username}' can no longer sign in until approved again.", "success")
    elif action == "toggle_admin":
        if user.id == current_user.id:
            flash("You cannot remove your own admin rights.", "error")
        else:
            user.is_admin = not user.is_admin
            db.session.commit()
            flash(f"'{user.username}' is {'now' if user.is_admin else 'no longer'} an admin.",
                  "success")
    elif action == "delete":
        if user.id == current_user.id:
            flash("You cannot delete your own account.", "error")
        elif user.is_admin and User.query.filter_by(is_admin=True).count() == 1:
            flash("Cannot delete the last admin account.", "error")
        else:
            # Keep their galleries and photos, but detach the ownership.
            for gallery in user.galleries:
                gallery.owner_id = None
            for photo in Photo.query.filter_by(uploader_id=user.id):
                photo.uploader_id = None
                photo.uploader_name = user.username
            db.session.delete(user)
            db.session.commit()
            flash("User deleted.", "success")
    else:
        abort(400)
    return redirect(url_for("admin.users"))
