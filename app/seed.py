from datetime import datetime, timedelta, timezone
from sqlalchemy.exc import SQLAlchemyError
from .extensions import db
from .models import (User, Event, Session, Participant, Registration,
                     CheckInToken, Attendance, AuditLog, OrganizerAssignment,
                     VolunteerAssignment)
from .services import create_token


DEMO_STAFF_ACCOUNTS = (
    ("EventSync Administrator", "admin@eventsync.local", "administrator", "Admin123!"),
    ("EventSync Organizer", "organizer@eventsync.local", "organizer", "Organize123!"),
    ("EventSync Volunteer", "volunteer1@eventsync.local", "volunteer", "Volunteer123!"),
    ("EventSync Volunteer 2", "volunteer2@eventsync.local", "volunteer", "Volunteer123!"),
)


def seed_staff_accounts():
    emails = [email for _, email, _, _ in DEMO_STAFF_ACCOUNTS]
    existing = {user.email: user for user in User.query.filter(User.email.in_(emails)).all()}
    expected_roles = {email: role for _, email, role, _ in DEMO_STAFF_ACCOUNTS}
    participant_conflicts = [email for email, user in existing.items()
                             if user.role == "participant"]
    role_conflicts = [email for email, user in existing.items()
                      if user.role != expected_roles[email] and user.role != "participant"]
    if participant_conflicts:
        raise RuntimeError(
            "Refusing to overwrite participant accounts using reserved demo staff emails."
        )
    if role_conflicts:
        raise RuntimeError(
            "Refusing to change existing accounts with unexpected roles: "
            + ", ".join(sorted(role_conflicts))
        )

    try:
        for name, email, role, password in DEMO_STAFF_ACCOUNTS:
            if email in existing:
                continue
            user = User(name=name, email=email, role=role)
            user.set_password(password)
            db.session.add(user)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise


def seed_demo():
    users = [
        ("Administrator", "admin@eventsync.local", "administrator", "Admin123!"),
        ("Asha Organizer", "organizer@eventsync.local", "organizer", "Organize123!"),
        ("Volunteer One", "volunteer1@eventsync.local", "volunteer", "Volunteer123!"),
        ("Volunteer Two", "volunteer2@eventsync.local", "volunteer", "Volunteer123!"),
    ]
    for name, email, role, password in users:
        user = User.query.filter_by(email=email).first()
        if not user:
            user = User(name=name, email=email, role=role)
            user.set_password(password)
            db.session.add(user)
    db.session.flush()

    event_specs = [
        ("AI & Python Workshop", "A practical introduction to Python and AI.", "Cybernaut Lab 1", 80),
        ("Cloud & DevOps Meetup", "Build and deploy modern cloud applications.", "Cybernaut Auditorium", 60),
    ]
    now = datetime.now(timezone.utc)
    for i, (name, description, venue, capacity) in enumerate(event_specs):
        event = Event.query.filter_by(name=name).first()
        if not event:
            event = Event(name=name, description=description, venue=venue,
                          event_date=now + timedelta(days=i + 3),
                          registration_start=now - timedelta(days=1),
                          registration_end=now + timedelta(days=2),
                          capacity=capacity, status="Published")
            db.session.add(event)
            db.session.flush()
            db.session.add(Session(event_id=event.id, name="Morning Session",
                                   start_time=now + timedelta(days=i + 3, hours=9),
                                   end_time=now + timedelta(days=i + 3, hours=12),
                                   capacity=max(20, capacity // 2), active=True))
            db.session.add(Session(event_id=event.id, name="Afternoon Session",
                                   start_time=now + timedelta(days=i + 3, hours=13),
                                   end_time=now + timedelta(days=i + 3, hours=16),
                                   capacity=max(20, capacity // 2), active=True))
            db.session.flush()
    db.session.commit()

    organizer = User.query.filter_by(email="organizer@eventsync.local").first()
    volunteers = [
        User.query.filter_by(email="volunteer1@eventsync.local").first(),
        User.query.filter_by(email="volunteer2@eventsync.local").first(),
    ]
    events = Event.query.filter(Event.name.in_([s[0] for s in event_specs])).all()
    if organizer:
        for event in events:
            if not OrganizerAssignment.query.filter_by(
                organizer_id=organizer.id, event_id=event.id
            ).first():
                db.session.add(OrganizerAssignment(
                    organizer_id=organizer.id, event_id=event.id
                ))
    for index, volunteer in enumerate(volunteers):
        if volunteer:
            event = events[min(index, len(events) - 1)]
            for session in event.sessions:
                if not VolunteerAssignment.query.filter_by(
                    volunteer_id=volunteer.id, event_id=event.id,
                    session_id=session.id
                ).first():
                    db.session.add(VolunteerAssignment(
                        volunteer_id=volunteer.id, event_id=event.id,
                        session_id=session.id
                    ))

    first_event = Event.query.filter_by(name=event_specs[0][0]).first()
    session = first_event.sessions[0]
    for i in range(1, 8):
        pid = f"EVT-{now.year}-{i:05d}"
        participant = Participant.query.filter_by(participant_id=pid).first()
        email = f"participant{i}@example.com"
        account = User.query.filter_by(email=email).first()
        if not account:
            account = User(name=f"Demo Participant {i}", email=email, role="participant")
            account.set_password("Participant123!")
            db.session.add(account)
            db.session.flush()
        if not participant:
            participant = Participant(participant_id=pid, name=f"Demo Participant {i}",
                                      email=email,
                                      phone=f"900000{i:04d}", organization="Cybernaut",
                                      event_id=first_event.id, user_id=account.id)
            db.session.add(participant)
            db.session.flush()
            db.session.add(Registration(participant_id=participant.id, session_id=session.id))
            create_token(participant, session, 30)
            if i <= 3:
                db.session.add(Attendance(participant_id=participant.id, session_id=session.id))
        elif participant.user_id is None:
            participant.user_id = account.id
    admin = User.query.filter_by(email="admin@eventsync.local").first()
    if AuditLog.query.count() == 0:
        db.session.add(AuditLog(user_id=admin.id if admin else None, action="Demo seed",
                                entity_type="System", new_values="Demo environment initialized"))
    db.session.commit()
