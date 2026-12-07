"""Sign in, sign out and self-service registration."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..models import User, db
from ..services import registration_open, require_account_approval

bp = Blueprint("auth", __name__)


def _safe_next(target):
    """Only allow redirects back into this site."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("galleries.index")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("galleries.index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            if not (user.is_admin or user.is_approved):
                flash(
                    "This account is waiting for approval by an administrator. "
                    "Please contact the site admin to have it approved.",
                    "error",
                )
                return render_template("login.html", next=request.form.get("next", ""))
            login_user(user, remember=bool(request.form.get("remember")))
            flash(f"Signed in as {user.username}.", "success")
            return redirect(_safe_next(request.form.get("next")))
        flash("Incorrect username or password.", "error")
    return render_template("login.html", next=request.args.get("next", ""))


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("Signed out.", "success")
    return redirect(url_for("galleries.index"))


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("galleries.index"))
    if not registration_open():
        flash("Account registration is disabled on this site.", "error")
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        errors = []
        if len(username) < 3:
            errors.append("Username must be at least 3 characters.")
        if not username.replace("_", "").replace("-", "").isalnum():
            errors.append("Username may only contain letters, numbers, '-' and '_'.")
        if len(password) < 4:
            errors.append("Password must be at least 4 characters.")
        if password != confirm:
            errors.append("Passwords do not match.")
        if User.query.filter_by(username=username).first():
            errors.append("That username is already taken.")

        if errors:
            for error in errors:
                flash(error, "error")
        else:
            needs_approval = require_account_approval()
            user = User(username=username, is_approved=not needs_approval)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            if needs_approval:
                # No session: the account cannot be used until an admin approves it.
                return render_template("registered.html", username=user.username)
            login_user(user)
            flash("Welcome! Your account has been created.", "success")
            return redirect(url_for("galleries.index"))

    return render_template("register.html")


@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm", "")
        if not current_user.check_password(current):
            flash("Current password is incorrect.", "error")
        elif len(new) < 4:
            flash("New password must be at least 4 characters.", "error")
        elif new != confirm:
            flash("New passwords do not match.", "error")
        else:
            current_user.set_password(new)
            db.session.commit()
            flash("Password updated.", "success")
            return redirect(url_for("auth.account"))
    return render_template("account.html")
