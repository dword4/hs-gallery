"""Gallery access rules.

Visibility levels
-----------------
public   : listed on the home page, viewable by everyone.
password : listed on the home page, contents require the gallery password.
hidden   : not listed anywhere; anyone with the link may view it, and it is
           listed for the admin, the owner and the users on its access list.
"""
from functools import wraps

from flask import abort, session
from flask_login import current_user

from .models import Gallery


def _unlocked_galleries():
    return session.setdefault("unlocked_galleries", [])


def unlock_gallery(gallery):
    unlocked = _unlocked_galleries()
    if gallery.id not in unlocked:
        unlocked.append(gallery.id)
        session.modified = True


def is_unlocked(gallery):
    return gallery.id in _unlocked_galleries()


def is_admin(user=None):
    user = current_user if user is None else user
    return bool(getattr(user, "is_authenticated", False) and user.is_admin)


def is_approved(user=None):
    """A signed-in account an admin has approved (admins are always approved)."""
    user = current_user if user is None else user
    if not getattr(user, "is_authenticated", False):
        return False
    return bool(user.is_admin or user.is_approved)


def can_manage(gallery, user=None):
    """Edit the gallery, moderate and delete its photos."""
    user = current_user if user is None else user
    if is_admin(user):
        return True
    return bool(
        is_approved(user) and gallery.owner_id is not None and gallery.owner_id == user.id
    )


def on_access_list(gallery, user=None):
    user = current_user if user is None else user
    if not getattr(user, "is_authenticated", False):
        return False
    return any(u.id == user.id for u in gallery.allowed_users)


def can_view(gallery, user=None):
    user = current_user if user is None else user
    if can_manage(gallery, user) or on_access_list(gallery, user):
        return True
    if gallery.visibility == Gallery.PUBLIC:
        return True
    if gallery.visibility == Gallery.HIDDEN:
        # Knowing the link is enough.
        return True
    if gallery.visibility == Gallery.PASSWORD:
        return is_unlocked(gallery)
    return False


def needs_password(gallery, user=None):
    """True when the visitor must enter the gallery password to see it."""
    return gallery.visibility == Gallery.PASSWORD and not can_view(gallery, user)


def anonymous_uploads_accepted(gallery):
    """Anonymous uploads: allowed site-wide, or opted into by this gallery."""
    from .services import anonymous_uploads_allowed

    return bool(gallery.allow_anonymous_uploads or anonymous_uploads_allowed())


def can_upload(gallery, user=None):
    user = current_user if user is None else user
    if can_manage(gallery, user):
        return True
    if not can_view(gallery, user):
        return False
    if getattr(user, "is_authenticated", False):
        # An account awaiting approval may look, but not contribute.
        return is_approved(user)
    return anonymous_uploads_accepted(gallery)


def upload_needs_review(gallery, user=None):
    """True when an upload by this visitor must wait for admin approval."""
    from .services import requires_review

    user = current_user if user is None else user
    if can_manage(gallery, user):
        return False
    if not getattr(user, "is_authenticated", False) and gallery.allow_anonymous_uploads:
        # Per-gallery anonymous uploads are always reviewed.
        return True
    return requires_review()


def visible_galleries(user=None):
    """Galleries to list on the home page for this visitor."""
    user = current_user if user is None else user
    galleries = Gallery.query.order_by(Gallery.created_at.desc()).all()
    listed = []
    for gallery in galleries:
        if gallery.visibility in (Gallery.PUBLIC, Gallery.PASSWORD):
            listed.append(gallery)
        elif can_manage(gallery, user) or on_access_list(gallery, user) or is_unlocked(gallery):
            listed.append(gallery)
    return listed


def approved_required(view):
    """Block accounts that are still waiting for admin approval."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_approved():
            abort(403, "Your account is waiting for approval by an administrator.")
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_admin():
            abort(403)
        return view(*args, **kwargs)

    return wrapped
