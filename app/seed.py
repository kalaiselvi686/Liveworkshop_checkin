import os
import re
from datetime import datetime, timedelta, timezone
from flask import current_app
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

RENDER_DEMO_EVENTS = (
    (
        "AI & Python Workshop",
        "Learn practical Python programming and build a small AI-powered project.",
        "Innovation Lab",
        7,
        48,
        (("Python Foundations", 9, 12, 24), ("Applied AI Lab", 13, 16, 24)),
    ),
    (
        "Web Development Workshop",
        "Build responsive web pages and connect them to a simple application backend.",
        "Digital Studio",
        14,
        60,
        (("Frontend Fundamentals", 9, 12, 30), ("Build and Deploy", 13, 16, 30)),
    ),
    (
        "Data Science Workshop",
        "Explore data preparation, visualization, and introductory predictive modeling.",
        "Analytics Lab",
        21,
        50,
        (("Data Wrangling and Visualization", 9, 12, 25), ("Predictive Modeling Lab", 13, 16, 25)),
    ),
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


def seed_render_demo():
    admin_email = "admin@eventsync.local"
    admin = User.query.filter_by(email=admin_email).first()
    admin_created = False
    admin_password = os.getenv("DEMO_ADMIN_PASSWORD")
    events_created = 0
    sessions_created = 0
    now = datetime.now(timezone.utc)

    try:
        if admin is not None:
            admin.role = "administrator"
            admin.active = True
        elif admin_password:
            if len(admin_password) < 8:
                raise RuntimeError("DEMO_ADMIN_PASSWORD must contain at least 8 characters.")
            admin = User(
                name="EventSync Administrator",
                email=admin_email,
                role="administrator",
                active=True,
            )
            admin.set_password(admin_password)
            db.session.add(admin)
            admin_created = True

        for name, description, venue, days_ahead, capacity, session_specs in RENDER_DEMO_EVENTS:
            event_date = (now + timedelta(days=days_ahead)).replace(
                hour=9, minute=0, second=0, microsecond=0
            )
            event = Event.query.filter_by(name=name).order_by(Event.id).first()
            if event is None:
                event = Event(
                    name=name,
                    description=description,
                    venue=venue,
                    event_date=event_date,
                    registration_start=now - timedelta(minutes=5),
                    registration_end=event_date - timedelta(hours=1),
                    capacity=capacity,
                    status="Published",
                    active=True,
                )
                db.session.add(event)
                db.session.flush()
                events_created += 1
            else:
                event.status = "Published"
                event.active = True

            for session_name, start_hour, end_hour, session_capacity in session_specs:
                workshop_session = Session.query.filter_by(
                    event_id=event.id, name=session_name
                ).first()
                if workshop_session is None:
                    db.session.add(Session(
                        event_id=event.id,
                        name=session_name,
                        start_time=event_date.replace(hour=start_hour),
                        end_time=event_date.replace(hour=end_hour),
                        capacity=session_capacity,
                        active=True,
                    ))
                    sessions_created += 1
                else:
                    workshop_session.active = True

        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise

    print(
        f"Render demo seed complete: {events_created} events and "
        f"{sessions_created} sessions added."
    )
    if admin_created:
        print("Created the administrator account with a securely hashed password.")
    elif admin is not None:
        print("Existing admin password was preserved.")
    else:
        print(
            "Administrator was not created. Set DEMO_ADMIN_PASSWORD in the "
            "Render environment and redeploy."
        )


def repair_render_admin_login(password):
    if len(password) < 8:
        raise ValueError("The admin password must contain at least 8 characters.")

    email = "admin@eventsync.local"
    admin = User.query.filter_by(email=email).first()
    created = admin is None
    password_changed = created
    role_changed = False
    active_changed = False

    try:
        if admin is None:
            admin = User(
                name="EventSync Administrator",
                email=email,
                role="administrator",
                active=True,
            )
            db.session.add(admin)
        else:
            try:
                password_matches = admin.check_password(password)
            except ValueError:
                password_matches = False
            if not password_matches:
                admin.set_password(password)
                password_changed = True
            if admin.role != "administrator":
                admin.role = "administrator"
                role_changed = True
            if not admin.active:
                admin.active = True
                active_changed = True

        if created:
            admin.set_password(password)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise

    return {
        "created": created,
        "password_changed": password_changed,
        "role_changed": role_changed,
        "active_changed": active_changed,
    }


def verify_render_admin_login(password):
    with current_app.test_client() as client:
        base_url = "https://localhost"
        login_page = client.get("/login", base_url=base_url)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"',
            login_page.get_data(as_text=True),
        )
        if match is None:
            return False

        response = client.post(
            "/login",
            base_url=base_url,
            data={
                "csrf_token": match.group(1),
                "email": "admin@eventsync.local",
                "password": password,
            },
        )
        if response.status_code != 302 or response.headers.get("Location") != "/admin":
            return False

        dashboard = client.get("/admin", base_url=base_url)
        return (
            dashboard.status_code == 200
            and b"Admin Dashboard" in dashboard.data
            and b"Create event" in dashboard.data
        )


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
