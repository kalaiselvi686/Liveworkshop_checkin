from datetime import timedelta
import hashlib
import secrets
import json
from flask import request
from sqlalchemy.exc import IntegrityError
from .extensions import db
from .models import (
    Participant, Registration, CheckInToken, Attendance, AuditLog, Event,
    IdempotencyRecord, Session, utcnow, as_utc
)


def next_participant_id():
    year = utcnow().year
    prefix = f"EVT-{year}-"
    last = Participant.query.filter(Participant.participant_id.like(prefix + "%")).order_by(
        Participant.participant_id.desc()
    ).first()
    number = int(last.participant_id[-5:]) + 1 if last else 1
    return f"{prefix}{number:05d}"


def create_token(participant, session, minutes):
    raw = secrets.token_urlsafe(32)
    token = CheckInToken(
        participant_id=participant.id,
        event_id=participant.event_id,
        session_id=session.id,
        token_hash=hashlib.sha256(raw.encode()).hexdigest(),
        expires_at=utcnow() + timedelta(minutes=minutes),
    )
    db.session.add(token)
    return raw, token


def audit(action, entity_type, entity_id=None, old=None, new=None, user_id=None):
    db.session.add(AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        old_values=old,
        new_values=new,
        ip_address=request.remote_addr if request else None,
        user_agent=request.headers.get("User-Agent", "")[:300] if request else None,
    ))


def register_attendance(participant, session, user_id, method):
    session = Session.query.filter_by(id=session.id).with_for_update().first()
    if not session or not session.active:
        return 409, "inactive_session", "The selected session is inactive."
    registration = Registration.query.filter_by(
        participant_id=participant.id, session_id=session.id
    ).first()
    if not registration:
        return 409, "wrong_session", "Participant is not registered for this session."
    if Attendance.query.filter_by(
        participant_id=participant.id, session_id=session.id
    ).first():
        return 409, "duplicate", "Participant is already checked in."
    if Attendance.query.filter_by(session_id=session.id).count() >= session.capacity:
        return 409, "full", "The selected session is full."

    attendance = Attendance(
        participant_id=participant.id,
        session_id=session.id,
        checked_in_by_id=user_id,
        check_in_method=method,
    )
    db.session.add(attendance)
    db.session.flush()
    audit(
        "Check-in completed", "Attendance", attendance.id,
        new=f"participant_id={participant.participant_id};method={method}",
        user_id=user_id,
    )
    return 200, "success", "Check-in successful."


def consume_token(raw_token, event_id, session_id, idempotency_key=None, user_id=None):
    def finish(code, status, message):
        if idempotency_key:
            record = IdempotencyRecord.query.filter_by(key=idempotency_key).first()
            if not record:
                db.session.add(IdempotencyRecord(
                    key=idempotency_key,
                    response_code=str(code),
                    response_json=json.dumps({"status": status, "message": message}),
                ))
                db.session.commit()
        return code, status, message

    if not raw_token:
        return finish(400, "invalid", "Check-in token is required.")

    key = idempotency_key
    if key:
        record = IdempotencyRecord.query.filter_by(key=key).first()
        if record:
            payload = json.loads(record.response_json or "{}")
            return (int(record.response_code), payload.get("status", "idem"),
                    payload.get("message", "Retry completed."))

    digest = hashlib.sha256(raw_token.encode()).hexdigest()
    token = CheckInToken.query.filter_by(token_hash=digest).with_for_update().first()
    if not token:
        return finish(400, "invalid", "Invalid check-in token.")
    if token.revoked:
        audit("Check-in rejected", "Attendance", token.id,
              new="reason=revoked", user_id=user_id)
        db.session.commit()
        return finish(409, "revoked", "This check-in token has been revoked.")
    if as_utc(token.expires_at) <= utcnow():
        audit("Check-in rejected", "Attendance", token.id,
              new="reason=expired", user_id=user_id)
        db.session.commit()
        return finish(410, "expired", "This check-in token has expired.")
    if token.used:
        return finish(409, "already_used", "This token has already been used.")
    if token.event_id != event_id or token.session_id != session_id:
        return finish(409, "wrong_session", "Token is for a different event or session.")

    participant = db.session.get(Participant, token.participant_id)
    session = db.session.get(Session, session_id)
    event = db.session.get(Event, event_id)
    if not event or not event.active or event.status != "Published":
        return finish(409, "inactive_event", "The selected event is not active.")
    if not session or not session.active:
        return finish(409, "inactive_session", "The selected session is inactive.")

    try:
        code, result, message = register_attendance(participant, session, user_id, "token")
        if code != 200:
            db.session.rollback()
            return finish(code, result, message)
        token.used = True
        db.session.commit()
        return finish(code, result, message)
    except IntegrityError:
        db.session.rollback()
        return finish(409, "duplicate", "Participant is already checked in.")


def consume_participant_id(participant_id, event_id, session_id, user_id):
    participant = Participant.query.filter_by(participant_id=participant_id.strip()).first()
    if not participant:
        return 404, "not_found", "Participant ID was not found."
    if participant.event_id != event_id:
        return 409, "wrong_event", "Participant is registered for a different event."
    session = Session.query.filter_by(id=session_id, event_id=event_id).first()
    if not session:
        return 409, "wrong_session", "Selected session does not belong to this event."
    event = db.session.get(Event, event_id)
    if not event or not event.active or event.status != "Published":
        return 409, "inactive_event", "The selected event is not active."
    try:
        result = register_attendance(participant, session, user_id, "participant_id")
        if result[0] == 200:
            db.session.commit()
        else:
            db.session.rollback()
        return result
    except IntegrityError:
        db.session.rollback()
        return 409, "duplicate", "Participant is already checked in."
