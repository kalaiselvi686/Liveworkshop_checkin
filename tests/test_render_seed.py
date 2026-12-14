from datetime import datetime, timedelta, timezone
from html import unescape

import pytest

from app import create_app
from app.extensions import db
from app.models import Attendance, Event, Participant, Session, User
from app.seed import repair_render_admin_login, verify_render_admin_login


class RenderSeedTestConfig:
    TESTING = True
    SECRET_KEY = "render-seed-test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"check_same_thread": False}
    }
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = False
    TOKEN_EXPIRY_MINUTES = 30
    RATELIMIT_STORAGE_URI = "memory://"


@pytest.fixture
def app():
    application = create_app(RenderSeedTestConfig)
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def run_render_seed(app):
    result = app.test_cli_runner().invoke(args=["seed-render-demo"])
    assert result.exit_code == 0, result.output
    return result.output


def test_render_seed_creates_login_events_sessions_and_is_idempotent(app, monkeypatch):
    monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "test-admin-password")

    run_render_seed(app)

    with app.app_context():
        admin = User.query.filter_by(email="admin@eventsync.local").one()
        assert admin.role == "administrator"
        assert admin.active is True
        assert admin.check_password("test-admin-password")
        assert admin.password_hash != "test-admin-password"
        assert Event.query.count() == 3
        assert Session.query.count() == 6
        assert Participant.query.count() == 0
        assert Attendance.query.count() == 0
        events = Event.query.order_by(Event.name).all()
        assert all(event.status == "Published" and event.active for event in events)

    client = app.test_client()
    home = client.get("/")
    registration = client.get("/register")
    for event_name in (
        "AI & Python Workshop",
        "Web Development Workshop",
        "Data Science Workshop",
    ):
        assert event_name in unescape(home.get_data(as_text=True))
        assert event_name in unescape(registration.get_data(as_text=True))

    with app.app_context():
        event_ids = [event.id for event in Event.query.order_by(Event.id).all()]
    for event_id in event_ids:
        response = client.get(f"/api/sessions/{event_id}")
        assert response.status_code == 200
        assert len(response.get_json()) == 2

    login = client.post(
        "/login",
        data={"email": "admin@eventsync.local", "password": "test-admin-password"},
    )
    assert login.status_code == 302
    assert login.headers["Location"].endswith("/admin")
    dashboard = client.get("/admin")
    assert dashboard.status_code == 200
    assert b"Events &amp; sessions" in dashboard.data or b"Events & sessions" in dashboard.data
    assert b"Save event" in dashboard.data
    assert b"New session" in dashboard.data

    with app.app_context():
        admin = User.query.filter_by(email="admin@eventsync.local").one()
        admin.set_password("changed-admin-password")
        db.session.commit()
        original_hash = admin.password_hash

    run_render_seed(app)

    with app.app_context():
        admin = User.query.filter_by(email="admin@eventsync.local").one()
        assert admin.password_hash == original_hash
        assert admin.check_password("changed-admin-password")
        assert Event.query.count() == 3
        assert Session.query.count() == 6


def test_render_seed_preserves_existing_records_and_admin_password(app, monkeypatch):
    monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "unused-new-password")
    with app.app_context():
        admin = User(name="Existing admin", email="admin@eventsync.local",
                     role="participant", active=False)
        admin.set_password("preserve-this-password")
        event = Event(
            name="Existing event", description="Keep this event", venue="Existing venue",
            event_date=datetime.now(timezone.utc) + timedelta(days=30),
            registration_start=datetime.now(timezone.utc) - timedelta(days=1),
            registration_end=datetime.now(timezone.utc) + timedelta(days=29),
            capacity=10, status="Published",
        )
        participant_user = User(name="Existing participant", email="participant@example.test",
                                role="participant")
        participant_user.set_password("participant-password")
        db.session.add_all([admin, event, participant_user])
        db.session.flush()
        session = Session(
            event_id=event.id, name="Existing session",
            start_time=event.event_date, end_time=event.event_date + timedelta(hours=2),
            capacity=10, active=True,
        )
        db.session.add(session)
        db.session.flush()
        participant = Participant(
            participant_id="EXISTING-001", name="Existing participant",
            email="participant@example.test", event_id=event.id,
            user_id=participant_user.id, revoked=False,
        )
        db.session.add(participant)
        db.session.flush()
        attendance = Attendance(participant_id=participant.id, session_id=session.id)
        db.session.add(attendance)
        db.session.commit()
        admin_hash = admin.password_hash
        event_id = event.id
        participant_id = participant.id
        attendance_id = attendance.id

    run_render_seed(app)

    with app.app_context():
        admin = User.query.filter_by(email="admin@eventsync.local").one()
        assert admin.password_hash == admin_hash
        assert admin.check_password("preserve-this-password")
        assert admin.role == "administrator"
        assert admin.active is True
        assert admin.name == "Existing admin"
        assert db.session.get(Event, event_id).description == "Keep this event"
        assert db.session.get(Participant, participant_id) is not None
        assert db.session.get(Attendance, attendance_id) is not None
        assert Participant.query.count() == 1
        assert Attendance.query.count() == 1


def test_admin_repair_updates_only_target_and_verifies_login(app):
    with app.app_context():
        admin = User(name="Existing admin", email="admin@eventsync.local",
                     role="participant", active=False)
        admin.set_password("old-admin-password")
        db.session.add(admin)
        db.session.commit()

        result = repair_render_admin_login("new-admin-password")

        assert result == {
            "created": False,
            "password_changed": True,
            "role_changed": True,
            "active_changed": True,
        }
        assert verify_render_admin_login("new-admin-password")
        assert admin.check_password("new-admin-password")
        assert admin.role == "administrator"
        assert admin.active is True
        assert User.query.count() == 1

        original_hash = admin.password_hash
        result = repair_render_admin_login("new-admin-password")
        assert result["password_changed"] is False
        assert admin.password_hash == original_hash


def test_admin_repair_command_refuses_sqlite(app):
    result = app.test_cli_runner().invoke(args=["repair-demo-admin-login"])

    assert result.exit_code != 0
    assert "must run against PostgreSQL" in result.output
    with app.app_context():
        assert User.query.count() == 0


def test_admin_repair_command_can_use_render_environment_secret(app, monkeypatch):
    with app.app_context():
        monkeypatch.setattr(db.engine.dialect, "name", "postgresql")

    password = "env-admin-password"
    result = app.test_cli_runner().invoke(
        args=["repair-demo-admin-login", "--from-env"],
        env={"DEMO_ADMIN_PASSWORD": password},
    )

    assert result.exit_code == 0, result.output
    assert "Created the admin account" in result.output
    assert "Verified login and Events & sessions dashboard against PostgreSQL." in result.output
    assert password not in result.output
    with app.app_context():
        admin = User.query.filter_by(email="admin@eventsync.local").one()
        assert admin.check_password(password)
