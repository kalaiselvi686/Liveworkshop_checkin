from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import UniqueConstraint, Index
from .extensions import db, login_manager


def utcnow():
    return datetime.now(timezone.utc)


def as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="participant", index=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_active(self):
        return self.active


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class Event(db.Model):
    __tablename__ = "event"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    venue = db.Column(db.String(180), nullable=False)
    event_date = db.Column(db.DateTime(timezone=True), nullable=False)
    registration_start = db.Column(db.DateTime(timezone=True), nullable=False)
    registration_end = db.Column(db.DateTime(timezone=True), nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="Draft")
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    sessions = db.relationship("Session", back_populates="event", cascade="all, delete-orphan")
    participants = db.relationship("Participant", back_populates="event")


class Session(db.Model):
    __tablename__ = "session"
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False, index=True)
    name = db.Column(db.String(180), nullable=False)
    start_time = db.Column(db.DateTime(timezone=True), nullable=False)
    end_time = db.Column(db.DateTime(timezone=True), nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    event = db.relationship("Event", back_populates="sessions")
    registrations = db.relationship("Registration", back_populates="session")


class Participant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)
    participant_id = db.Column(db.String(30), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), nullable=False, index=True)
    phone = db.Column(db.String(30))
    organization = db.Column(db.String(180))
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    revoked = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    event = db.relationship("Event", back_populates="participants")
    registration = db.relationship("Registration", back_populates="participant", uselist=False)
    user = db.relationship("User", foreign_keys=[user_id])

    __table_args__ = (UniqueConstraint("event_id", "email", name="uq_participant_event_email"),)


class Registration(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    participant_id = db.Column(db.Integer, db.ForeignKey("participant.id"), unique=True, nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("session.id"), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False, default="Registered")
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    participant = db.relationship("Participant", back_populates="registration")
    session = db.relationship("Session", back_populates="registrations")

    __table_args__ = (
        UniqueConstraint("participant_id", "session_id", name="uq_registration_participant_session"),
        Index("ix_registration_status", "status"),
    )


class CheckInToken(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    participant_id = db.Column(db.Integer, db.ForeignKey("participant.id"), nullable=False, index=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("session.id"), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    revoked = db.Column(db.Boolean, nullable=False, default=False)
    used = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)


class Attendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    participant_id = db.Column(db.Integer, db.ForeignKey("participant.id"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("session.id"), nullable=False)
    checked_in_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)
    checked_in_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    check_in_method = db.Column(db.String(20), nullable=False, default="token")
    participant = db.relationship("Participant")
    session = db.relationship("Session")
    checked_in_by = db.relationship("User")

    __table_args__ = (
        UniqueConstraint("participant_id", "session_id", name="uq_attendance_participant_session"),
        Index("ix_attendance_session", "session_id"),
    )


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    action = db.Column(db.String(80), nullable=False)
    entity_type = db.Column(db.String(80), nullable=False)
    entity_id = db.Column(db.String(80))
    old_values = db.Column(db.Text)
    new_values = db.Column(db.Text)
    ip_address = db.Column(db.String(45))
    user_agent = db.Column(db.String(300))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    actor = db.relationship("User", foreign_keys=[user_id])


class IdempotencyRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(128), unique=True, nullable=False)
    response_code = db.Column(db.String(30), nullable=False)
    response_json = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)


class OrganizerAssignment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    organizer_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        UniqueConstraint("organizer_id", "event_id", name="uq_organizer_event"),
    )


class VolunteerAssignment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    volunteer_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False, index=True)
    session_id = db.Column(db.Integer, db.ForeignKey("session.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        UniqueConstraint("volunteer_id", "event_id", "session_id", name="uq_volunteer_event_session"),
    )
