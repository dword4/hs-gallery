"""Galleries, photos, uploads and media delivery."""
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required

from ..access import (
    anonymous_uploads_accepted,
    approved_required,
    can_manage,
    can_upload,
    can_view,
    needs_password,
    unlock_gallery,
    upload_needs_review,
    visible_galleries,
)
from ..models import Gallery, Photo, User, db
from ..services import delete_files, save_image, unique_slug

bp = Blueprint("galleries", __name__)


def _get_gallery(slug):
    gallery = Gallery.query.filter_by(slug=slug).first()
    if gallery is None:
        abort(404)
    return gallery


def _visible_photos(gallery):
    """Photos of a gallery the current visitor may see."""
    query = gallery.photos
    if not can_manage(gallery):
        query = query.filter(Photo.status == Photo.APPROVED)
    return query.order_by(Photo.uploaded_at.desc()).all()


@bp.route("/")
def index():
    galleries = visible_galleries()
    previews = {}
    counts = {}
    for gallery in galleries:
        counts[gallery.id] = gallery.photos.filter(Photo.status == Photo.APPROVED).count()
        if can_view(gallery):
            previews[gallery.id] = (
                gallery.photos.filter(Photo.status == Photo.APPROVED)
                .order_by(Photo.uploaded_at.desc())
                .first()
            )
    return render_template("index.html", galleries=galleries, previews=previews, counts=counts)


@bp.route("/g/<slug>")
def gallery(slug):
    gallery = _get_gallery(slug)
    if needs_password(gallery):
        return render_template("gallery_locked.html", gallery=gallery)
    if not can_view(gallery):
        abort(403)
    pending = 0
    if can_manage(gallery):
        pending = gallery.photos.filter(Photo.status == Photo.PENDING).count()
    return render_template(
        "gallery.html", gallery=gallery, photos=_visible_photos(gallery), pending=pending
    )


@bp.route("/g/<slug>/unlock", methods=["POST"])
def unlock(slug):
    gallery = _get_gallery(slug)
    if gallery.visibility != Gallery.PASSWORD:
        return redirect(url_for("galleries.gallery", slug=slug))
    if gallery.check_password(request.form.get("password", "")):
        unlock_gallery(gallery)
        return redirect(url_for("galleries.gallery", slug=slug))
    flash("Incorrect gallery password.", "error")
    return redirect(url_for("galleries.gallery", slug=slug))


@bp.route("/galleries/new", methods=["GET", "POST"])
@login_required
@approved_required
def create():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        visibility = request.form.get("visibility", Gallery.PUBLIC)
        password = request.form.get("password", "")
        if not name:
            flash("A gallery needs a name.", "error")
        elif visibility not in Gallery.VISIBILITIES:
            flash("Unknown visibility option.", "error")
        elif visibility == Gallery.PASSWORD and not password:
            flash("A password-protected gallery needs a password.", "error")
        else:
            gallery = Gallery(
                name=name,
                slug=unique_slug(Gallery),
                description=request.form.get("description", "").strip(),
                visibility=visibility,
                allow_anonymous_uploads=bool(request.form.get("allow_anonymous_uploads")),
                owner=current_user,
            )
            if visibility == Gallery.PASSWORD:
                gallery.set_password(password)
            db.session.add(gallery)
            db.session.commit()
            flash(f"Gallery '{gallery.name}' created.", "success")
            return redirect(url_for("galleries.gallery", slug=gallery.slug))
    return render_template("gallery_form.html", gallery=None)


@bp.route("/g/<slug>/edit", methods=["GET", "POST"])
@login_required
def edit(slug):
    gallery = _get_gallery(slug)
    if not can_manage(gallery):
        abort(403)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        visibility = request.form.get("visibility", gallery.visibility)
        password = request.form.get("password", "")
        if not name:
            flash("A gallery needs a name.", "error")
        elif visibility not in Gallery.VISIBILITIES:
            flash("Unknown visibility option.", "error")
        elif visibility == Gallery.PASSWORD and not password and not gallery.password_hash:
            flash("A password-protected gallery needs a password.", "error")
        else:
            # The slug is the share link: it stays the same when the gallery is renamed.
            gallery.name = name
            gallery.description = request.form.get("description", "").strip()
            gallery.visibility = visibility
            gallery.allow_anonymous_uploads = bool(request.form.get("allow_anonymous_uploads"))
            if visibility == Gallery.PASSWORD:
                if password:
                    gallery.set_password(password)
            else:
                gallery.set_password(None)
            db.session.commit()
            flash("Gallery updated.", "success")
            return redirect(url_for("galleries.gallery", slug=gallery.slug))
    users = User.query.order_by(User.username).all()
    return render_template("gallery_form.html", gallery=gallery, users=users)


@bp.route("/g/<slug>/delete", methods=["POST"])
@login_required
def delete(slug):
    gallery = _get_gallery(slug)
    if not can_manage(gallery):
        abort(403)
    for photo in gallery.photos:
        delete_files(photo.filename)
    name = gallery.name
    db.session.delete(gallery)
    db.session.commit()
    flash(f"Gallery '{name}' deleted.", "success")
    return redirect(url_for("galleries.index"))


@bp.route("/g/<slug>/access", methods=["POST"])
@login_required
def access(slug):
    """Add or remove a user on the gallery's access list."""
    gallery = _get_gallery(slug)
    if not can_manage(gallery):
        abort(403)
    action = request.form.get("action", "add")
    username = request.form.get("username", "").strip()
    user = User.query.filter_by(username=username).first()
    if user is None:
        flash(f"No user named '{username}'.", "error")
    elif action == "remove":
        if user in gallery.allowed_users:
            gallery.allowed_users.remove(user)
            db.session.commit()
        flash(f"Removed {user.username} from the access list.", "success")
    else:
        if user in gallery.allowed_users:
            flash(f"{user.username} already has access.", "error")
        else:
            gallery.allowed_users.append(user)
            db.session.commit()
            flash(f"{user.username} can now access this gallery.", "success")
    return redirect(url_for("galleries.edit", slug=gallery.slug))


@bp.route("/g/<slug>/upload", methods=["GET", "POST"])
def upload(slug):
    gallery = _get_gallery(slug)
    if needs_password(gallery):
        return render_template("gallery_locked.html", gallery=gallery)
    if not can_view(gallery):
        abort(403)
    if not can_upload(gallery):
        if not current_user.is_authenticated and not anonymous_uploads_accepted(gallery):
            flash("This site only accepts uploads from signed-in users.", "error")
            return redirect(url_for("auth.login", next=request.path))
        if current_user.is_authenticated:
            abort(403, "Your account is waiting for approval by an administrator.")
        abort(403)

    if request.method == "POST":
        files = [f for f in request.files.getlist("photos") if f and f.filename]
        if not files:
            flash("Choose at least one image to upload.", "error")
            return redirect(request.url)

        review = upload_needs_review(gallery)
        saved = 0
        for file_storage in files:
            try:
                filename, thumb = save_image(file_storage)
            except ValueError as exc:
                flash(f"{file_storage.filename}: {exc}", "error")
                continue
            photo = Photo(
                gallery=gallery,
                filename=filename,
                thumb_filename=thumb,
                original_name=file_storage.filename,
                title=request.form.get("title", "").strip() if len(files) == 1 else "",
                description=request.form.get("description", "").strip() if len(files) == 1 else "",
                status=Photo.PENDING if review else Photo.APPROVED,
                uploader=current_user if current_user.is_authenticated else None,
                uploader_name=(
                    None
                    if current_user.is_authenticated
                    else (request.form.get("uploader_name", "").strip() or None)
                ),
            )
            db.session.add(photo)
            saved += 1
        db.session.commit()

        if saved and review:
            flash(
                f"Uploaded {saved} image(s). They will appear once an admin approves them.",
                "success",
            )
        elif saved:
            flash(f"Uploaded {saved} image(s).", "success")
        return redirect(url_for("galleries.gallery", slug=gallery.slug))

    return render_template("upload.html", gallery=gallery, review=upload_needs_review(gallery))


# --------------------------------------------------------------------------- #
# Photos
# --------------------------------------------------------------------------- #
def _get_photo(photo_id, manage=False):
    photo = db.session.get(Photo, photo_id)
    if photo is None:
        abort(404)
    if manage:
        if not can_manage(photo.gallery):
            abort(403)
    else:
        if not can_view(photo.gallery):
            abort(403)
        if photo.status != Photo.APPROVED and not can_manage(photo.gallery):
            abort(404)
    return photo


@bp.route("/photo/<int:photo_id>")
def photo(photo_id):
    photo = _get_photo(photo_id)
    siblings = _visible_photos(photo.gallery)
    index = siblings.index(photo) if photo in siblings else 0
    return render_template(
        "photo.html",
        photo=photo,
        prev=siblings[index - 1] if index > 0 else None,
        next=siblings[index + 1] if index + 1 < len(siblings) else None,
    )


@bp.route("/photo/<int:photo_id>/file")
def photo_file(photo_id):
    photo = _get_photo(photo_id)
    return send_from_directory(current_app.config["UPLOAD_DIR"], photo.filename)


@bp.route("/photo/<int:photo_id>/thumb")
def photo_thumb(photo_id):
    photo = _get_photo(photo_id)
    return send_from_directory(current_app.config["THUMB_DIR"], photo.thumb_filename)


@bp.route("/photo/<int:photo_id>/delete", methods=["POST"])
@login_required
def photo_delete(photo_id):
    photo = _get_photo(photo_id, manage=True)
    slug = photo.gallery.slug
    delete_files(photo.filename)
    db.session.delete(photo)
    db.session.commit()
    flash("Photo deleted.", "success")
    return redirect(request.form.get("next") or url_for("galleries.gallery", slug=slug))


@bp.route("/photo/<int:photo_id>/moderate", methods=["POST"])
@login_required
def photo_moderate(photo_id):
    photo = _get_photo(photo_id, manage=True)
    decision = request.form.get("decision")
    if decision == "approve":
        photo.status = Photo.APPROVED
        flash("Photo approved.", "success")
    elif decision == "reject":
        photo.status = Photo.REJECTED
        flash("Photo rejected; it stays hidden.", "success")
    else:
        abort(400)
    db.session.commit()
    return redirect(
        request.form.get("next") or url_for("galleries.gallery", slug=photo.gallery.slug)
    )
