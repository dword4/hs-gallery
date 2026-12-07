"""Database models."""
from datetime import datetime, timezone

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def utcnow():
    return datetime.now(timezone.utc)


# Users granted access to a hidden/private gallery.
gallery_access = db.Table(
    "gallery_access",
    db.Column("gallery_id", db.Integer, db.ForeignKey("gallery.id"), primary_key=True),
    db.Column("user_id", db.Integer, db.ForeignKey("user.id"), primary_key=True),
)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    # Self-registered accounts start unapproved and cannot sign in until an
    # admin approves them (see the require_account_approval setting).
    is_approved = db.Column(db.Boolean, default=False, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    galleries = db.relationship("Gallery", back_populates="owner", lazy="dynamic")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.username}>"


class Gallery(db.Model):
    PUBLIC = "public"
    PASSWORD = "password"
    HIDDEN = "hidden"
    VISIBILITIES = (PUBLIC, PASSWORD, HIDDEN)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    slug = db.Column(db.String(140), unique=True, nullable=False, index=True)
    description = db.Column(db.Text, default="")
    visibility = db.Column(db.String(16), default=PUBLIC, nullable=False)
    password_hash = db.Column(db.String(256))
    # Accept uploads from visitors without an account even when the site-wide
    # upload mode is users_only. Such uploads always wait for admin review.
    allow_anonymous_uploads = db.Column(db.Boolean, default=False, nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    owner = db.relationship("User", back_populates="galleries")
    photos = db.relationship(
        "Photo", back_populates="gallery", cascade="all, delete-orphan", lazy="dynamic"
    )
    allowed_users = db.relationship(
        "User", secondary=gallery_access, backref=db.backref("shared_galleries", lazy="dynamic")
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password) if password else None

    def check_password(self, password):
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    @property
    def visibility_label(self):
        return {
            self.PUBLIC: "Public",
            self.PASSWORD: "Password protected",
            self.HIDDEN: "Hidden (link only)",
        }.get(self.visibility, self.visibility)

    def __repr__(self):
        return f"<Gallery {self.slug}>"


class Photo(db.Model):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"

    id = db.Column(db.Integer, primary_key=True)
    gallery_id = db.Column(db.Integer, db.ForeignKey("gallery.id"), nullable=False, index=True)
    filename = db.Column(db.String(255), nullable=False)
    thumb_filename = db.Column(db.String(255), nullable=False)
    original_name = db.Column(db.String(255))
    title = db.Column(db.String(200), default="")
    description = db.Column(db.Text, default="")
    status = db.Column(db.String(16), default=APPROVED, nullable=False, index=True)
    uploader_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    uploader_name = db.Column(db.String(64))  # label for anonymous uploads
    uploaded_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    gallery = db.relationship("Gallery", back_populates="photos")
    uploader = db.relationship("User")

    @property
    def credit(self):
        if self.uploader:
            return self.uploader.username
        return self.uploader_name or "anonymous"

    def __repr__(self):
        return f"<Photo {self.id} {self.status}>"


class Setting(db.Model):
    """Simple key/value store for admin-editable application settings."""

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text)
