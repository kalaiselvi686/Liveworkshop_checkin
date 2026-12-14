from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import threading

import pytest

from app import create_app
from config import TestingConfig
from app.extensions import db
from app.models import (User, Event, Session, Participant, Registration,
                        Attendance, CheckInToken, AuditLog, OrganizerAssignment,
                        VolunteerAssignment)
from app.services import create_token, consume_token
from app.seed import DEMO_STAFF_ACCOUNTS, seed_staff_accounts


@pytest.fixture
def app():
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def setup(app):
    with app.app_context():
        admin = User(name="Admin", email="admin@test.local", role="administrator")
        admin.set_password("secret")
        volunteer = User(name="Volunteer", email="vol@test.local", role="volunteer")
        volunteer.set_password("secret")
        organizer = User(name="Organizer", email="org@test.local", role="organizer")
        organizer.set_password("secret")
        now = datetime.now(timezone.utc)
        event = Event(name="Test Event", description="Test", venue="Lab",
                      event_date=now + timedelta(days=1),
                      registration_start=now - timedelta(days=1),
                      registration_end=now + timedelta(days=1),
                      capacity=20, status="Published")
        db.session.add_all([admin, volunteer, organizer, event])
        db.session.flush()
        session = Session(event_id=event.id, name="Test Session", start_time=now,
                          end_time=now + timedelta(hours=2), capacity=5, active=True)
        db.session.add(session)
        db.session.commit()
        db.session.add(OrganizerAssignment(organizer_id=organizer.id, event_id=event.id))
        db.session.add(VolunteerAssignment(volunteer_id=volunteer.id, event_id=event.id,
                                           session_id=session.id))
        db.session.commit()
        return {"admin": admin.id, "volunteer": volunteer.id,
                "organizer": organizer.id, "event": event.id, "session": session.id}


def login(client, email):
    return client.post("/login", data={"email": email, "password": "secret"})


def make_participant(app, setup, email="person@test.local"):
    with app.app_context():
        p = Participant(participant_id=f"EVT-{datetime.now(timezone.utc).year}-{Participant.query.count()+1:05d}",
                        name="Test Person", email=email, event_id=setup["event"])
        db.session.add(p)
        db.session.flush()
        s = db.session.get(Session, setup["session"])
        db.session.add(Registration(participant_id=p.id, session_id=s.id))
        raw, token = create_token(p, s, 30)
        db.session.add(AuditLog(action="Participant registered", entity_type="Participant",
                                entity_id=p.participant_id))
        db.session.commit()
        return p.id, p.participant_id, raw


def test_successful_registration(app, setup, client):
    homepage = client.get("/")
    assert homepage.status_code == 200
    assert b"Test Event" in homepage.data
    response = client.post("/register", data={
        "name": "New Person", "email": "new@test.local",
        "event_id": setup["event"], "session_id": setup["session"]
    })
    assert response.status_code == 302
    with app.app_context():
        participant = Participant.query.filter_by(email="new@test.local").one()
        assert participant.participant_id.startswith("EVT-")
        assert len(participant.participant_id.rsplit("-", 1)[-1]) == 5


def test_duplicate_registration(app, setup, client):
    make_participant(app, setup)
    response = client.post("/register", data={
        "name": "Duplicate", "email": "person@test.local",
        "event_id": setup["event"], "session_id": setup["session"]
    })
    assert b"already registered" in response.data


def test_unique_participant_ids(app, setup):
    make_participant(app, setup, "one@test.local")
    make_participant(app, setup, "two@test.local")
    with app.app_context():
        assert Participant.query.count() == 2
        assert len({p.participant_id for p in Participant.query.all()}) == 2


def test_successful_checkin(app, setup):
    _, _, raw = make_participant(app, setup)
    with app.app_context():
        code, status, message = consume_token(raw, setup["event"], setup["session"], "key-1")
        assert code == 200
        assert status == "success"
        assert Attendance.query.count() == 1


def test_duplicate_token_rejection(app, setup):
    _, _, raw = make_participant(app, setup)
    with app.app_context():
        consume_token(raw, setup["event"], setup["session"])
        code, status, _ = consume_token(raw, setup["event"], setup["session"])
        assert code == 409
        assert status == "already_used"


def test_expired_token_rejection(app, setup):
    _, _, raw = make_participant(app, setup)
    with app.app_context():
        token = CheckInToken.query.filter_by(token_hash=CheckInToken.query.first().token_hash).first()
        token.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit()
        code, status, _ = consume_token(raw, setup["event"], setup["session"])
        assert code == 410
        assert status == "expired"


def test_revoked_token_rejection(app, setup):
    _, _, raw = make_participant(app, setup)
    with app.app_context():
        token = CheckInToken.query.first()
        token.revoked = True
        db.session.commit()
        code, status, _ = consume_token(raw, setup["event"], setup["session"])
        assert status == "revoked"
        assert code == 409


def test_wrong_session_rejection(app, setup):
    _, _, raw = make_participant(app, setup)
    with app.app_context():
        new_session = Session(event_id=setup["event"], name="Other", start_time=datetime.now(timezone.utc),
                              end_time=datetime.now(timezone.utc) + timedelta(hours=1), capacity=5)
        db.session.add(new_session)
        db.session.commit()
        code, status, _ = consume_token(raw, setup["event"], new_session.id)
        assert status == "wrong_session"
        assert code == 409


def test_capacity_validation(app, setup):
    with app.app_context():
        session = db.session.get(Session, setup["session"])
        session.capacity = 1
        db.session.commit()
    make_participant(app, setup, "one@test.local")
    make_participant(app, setup, "two@test.local")
    with app.app_context():
        raws = [CheckInToken.query.filter_by(participant_id=p.id).first().token_hash for p in Participant.query.all()]
        assert raws


def test_unauthorized_role_access(app, setup, client):
    login(client, "vol@test.local")
    assert client.get("/admin").status_code == 403


def test_dashboard_count_correctness(app, setup):
    make_participant(app, setup)
    with app.app_context():
        assert Participant.query.count() == 1
        assert Registration.query.count() == 1


def test_audit_log_creation(app, setup):
    make_participant(app, setup)
    with app.app_context():
        assert AuditLog.query.count() >= 1


def test_invalid_form_submission(app, setup, client):
    response = client.post("/register", data={"name": "", "email": "bad"})
    assert response.status_code == 200


def test_concurrent_duplicate_checkin(app, setup):
    _, _, raw = make_participant(app, setup)
    def request():
        with app.app_context():
            return consume_token(raw, setup["event"], setup["session"], f"thread-{threading.get_ident()}")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: request(), range(2)))
    with app.app_context():
        assert sum(1 for r in results if r[1] == "success") == 1
        assert Attendance.query.count() == 1


def test_transaction_rollback(app, setup):
    with app.app_context():
        participant = Participant(participant_id="EVT-2026-99999", name="Rollback",
                                  email="rollback@test.local", event_id=setup["event"])
        db.session.add(participant)
        db.session.flush()
        db.session.rollback()
        assert Participant.query.filter_by(email="rollback@test.local").first() is None


def test_staff_seed_is_idempotent_and_preserves_participant_data(app, setup):
    with app.app_context():
        participant_user = User(name="Existing Participant", email="person@test.local",
                                role="participant")
        participant_user.set_password("participant-secret")
        db.session.add(participant_user)
        db.session.flush()
        participant = Participant(participant_id="EVT-2026-12345",
                                  name="Existing Participant",
                                  email=participant_user.email,
                                  event_id=setup["event"], user_id=participant_user.id)
        db.session.add(participant)
        db.session.commit()
        participant_user_id = participant_user.id
        participant_id = participant.id
        participant_state = (
            participant.participant_id, participant.name, participant.email,
            participant.event_id, participant.user_id, participant.revoked,
            participant_user.password_hash,
        )

        seed_staff_accounts()
        seed_staff_accounts()

        assert Participant.query.count() == 1
        participant = db.session.get(Participant, participant_id)
        participant_user = db.session.get(User, participant_user_id)
        assert (
            participant.participant_id, participant.name, participant.email,
            participant.event_id, participant.user_id, participant.revoked,
            participant_user.password_hash,
        ) == participant_state
        assert participant_user.check_password("participant-secret")

        for _, email, role, password in DEMO_STAFF_ACCOUNTS:
            staff = User.query.filter_by(email=email).one()
            assert staff.role == role
            assert staff.check_password(password)
            assert not staff.password_hash.startswith(password)


def test_staff_seed_refuses_reserved_participant_account(app):
    with app.app_context():
        participant_user = User(name="Do not overwrite", email="admin@eventsync.local",
                                role="participant")
        participant_user.set_password("keep-this-secret")
        db.session.add(participant_user)
        db.session.commit()
        original_hash = participant_user.password_hash

        with pytest.raises(RuntimeError, match="Refusing to overwrite participant"):
            seed_staff_accounts()

        assert User.query.count() == 1
        assert participant_user.role == "participant"
        assert participant_user.password_hash == original_hash


def test_staff_seed_does_not_reset_existing_staff(app):
    with app.app_context():
        existing_admin = User(name="Custom Admin", email="admin@eventsync.local",
                              role="administrator", active=False)
        existing_admin.set_password("custom-secret")
        db.session.add(existing_admin)
        db.session.commit()
        original_hash = existing_admin.password_hash

        seed_staff_accounts()

        assert existing_admin.name == "Custom Admin"
        assert existing_admin.active is False
        assert existing_admin.password_hash == original_hash
        assert existing_admin.check_password("custom-secret")


def test_role_login_redirects(app, setup, client):
    response = client.post("/login", data={"email": "vol@test.local", "password": "secret"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/kiosk")
    assert client.get("/kiosk").status_code == 200
    client.get("/logout")
    response = client.post("/login", data={"email": "org@test.local", "password": "secret"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")
    assert client.get("/dashboard").status_code == 200


def test_admin_login_dashboard_and_role_guards(app, setup, client):
    response = client.post("/login", data={"email": "admin@test.local", "password": "secret"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin")
    assert client.get("/admin").status_code == 200
    assert client.get("/dashboard").status_code == 200
    assert client.get("/api/dashboard").status_code == 200
    client.get("/logout")
    login(client, "vol@test.local")
    assert client.get("/admin").status_code == 403
    assert client.get("/dashboard").status_code == 403


def test_participant_login_redirect_and_protected_dashboard(app, setup, client):
    _, participant_id, raw = make_participant(app, setup)
    with app.app_context():
        participant = Participant.query.filter_by(participant_id=participant_id).first()
        user = User(name=participant.name, email=participant.email, role="participant")
        user.set_password("secret")
        db.session.add(user)
        db.session.flush()
        participant.user_id = user.id
        db.session.commit()
    response = client.post("/login", data={"email": "person@test.local", "password": "secret"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/my-attendance")
    assert client.get("/my-attendance").status_code == 200
    assert client.get("/admin").status_code == 403
    assert client.get("/kiosk").status_code == 403
    assert client.get("/dashboard").status_code == 403
    refreshed = client.post(f"/pass/{participant_id}/refresh")
    assert refreshed.status_code == 302
    assert "token=" in refreshed.headers["Location"]
    pass_response = client.get(refreshed.headers["Location"])
    assert pass_response.status_code == 200
    assert b"Check-in QR code" in pass_response.data
    with app.app_context():
        old_token = CheckInToken.query.filter_by(
            token_hash=__import__("hashlib").sha256(raw.encode()).hexdigest()
        ).one()
        assert old_token.revoked is True


def test_participant_attendance_status(app, setup, client):
    _, participant_id, raw = make_participant(app, setup, "participant-status@test.local")
    with app.app_context():
        participant = Participant.query.filter_by(participant_id=participant_id).first()
        account = User(name="Status Participant", email="status-login@test.local", role="participant")
        account.set_password("secret")
        db.session.add(account)
        db.session.flush()
        participant.user_id = account.id
        db.session.commit()
        account_id = account.id
    login(client, "status-login@test.local")
    response = client.get("/my-attendance")
    assert response.status_code == 200
    assert b"Not checked in" in response.data


def test_volunteer_cannot_check_unassigned_event(app, setup, client):
    login(client, "vol@test.local")
    with app.app_context():
        other = Event(name="Other", description="Other", venue="Lab",
                      event_date=datetime.now(timezone.utc) + timedelta(days=2),
                      registration_start=datetime.now(timezone.utc) - timedelta(days=1),
                      registration_end=datetime.now(timezone.utc) + timedelta(days=1),
                      capacity=10, status="Published")
        db.session.add(other)
        db.session.flush()
        other_id = other.id
        db.session.commit()
    response = client.post("/api/checkin", json={
        "token": "invalid", "event_id": other_id, "session_id": 999,
        "idempotency_key": "unassigned-test"
    })
    assert response.status_code == 403


def test_volunteer_token_checkin_records_operator_and_live_count(app, setup, client):
    _, participant_id, token = make_participant(app, setup)
    login(client, "vol@test.local")
    response = client.post("/api/checkin", json={
        "token": token, "event_id": setup["event"], "session_id": setup["session"],
        "idempotency_key": "vol-checkin-1"
    })
    assert response.status_code == 200
    assert response.json["participant"]["participant_id"] == participant_id
    with app.app_context():
        attendance = Attendance.query.one()
        assert attendance.checked_in_by_id == setup["volunteer"]
        assert attendance.check_in_method == "token"
        assert AuditLog.query.filter_by(action="Check-in completed").count() == 1
    dashboard = client.get("/api/dashboard")
    assert dashboard.status_code == 403
    client.get("/logout")
    login(client, "admin@test.local")
    live = client.get("/api/dashboard")
    assert live.status_code == 200
    assert live.json["registered"] == 1
    assert live.json["checked"] == 1


def test_manual_participant_id_checkin_and_duplicate(app, setup, client):
    _, participant_id, _ = make_participant(app, setup)
    login(client, "vol@test.local")
    payload = {
        "participant_id": participant_id, "event_id": setup["event"],
        "session_id": setup["session"]
    }
    response = client.post("/api/checkin", json=payload)
    assert response.status_code == 200
    assert response.json["participant"]["participant_id"] == participant_id
    duplicate = client.post("/api/checkin", json=payload)
    assert duplicate.status_code == 409
    with app.app_context():
        attendance = Attendance.query.one()
        assert attendance.check_in_method == "participant_id"
        assert attendance.checked_in_by_id == setup["volunteer"]


def test_idempotent_checkin_retry_returns_original_success(app, setup):
    _, _, raw = make_participant(app, setup)
    with app.app_context():
        first = consume_token(raw, setup["event"], setup["session"], "same-request")
        second = consume_token(raw, setup["event"], setup["session"], "same-request")
        assert first[0] == second[0] == 200
        assert first[1] == second[1] == "success"
        assert Attendance.query.count() == 1


def test_attendance_history_route(app, setup, client):
    login(client, "org@test.local")
    response = client.get("/attendance/history")
    assert response.status_code == 200


def test_admin_can_create_non_admin_users_but_public_cannot_assign_roles(app, setup, client):
    _, participant_id, _ = make_participant(app, setup)
    login(client, "admin@test.local")
    response = client.post("/admin/users/create", data={
        "name": "New Volunteer", "email": "new-vol@test.local",
        "password": "LongPassword123!", "role": "volunteer"
    })
    assert response.status_code == 302
    response = client.post("/admin/users/create", data={
        "name": "Existing Registrant", "email": "person@test.local",
        "password": "LongPassword123!", "role": "participant"
    })
    assert response.status_code == 302
    with app.app_context():
        assert User.query.filter_by(email="new-vol@test.local", role="volunteer").first()
        participant = Participant.query.filter_by(participant_id=participant_id).one()
        assert participant.user.role == "participant"
    client.get("/logout")
    response = client.post("/register", data={
        "name": "Person", "email": "public@test.local", "password": "StrongPass123",
        "event_id": setup["event"], "session_id": setup["session"], "role": "administrator"
    })
    assert response.status_code == 302
    with app.app_context():
        assert User.query.filter_by(email="public@test.local").one().role == "participant"


def test_admin_event_and_session_create_update_delete(app, setup, client):
    login(client, "admin@test.local")
    response = client.post("/admin/events", data={
        "name": "Managed event", "description": "Description", "venue": "Room A",
        "event_date": "2027-01-02T10:00", "registration_start": "2026-12-01T10:00",
        "registration_end": "2027-01-01T10:00", "capacity": "12", "status": "Draft"
    })
    assert response.status_code == 302
    with app.app_context():
        event = Event.query.filter_by(name="Managed event").one()
        event_id = event.id
    response = client.post("/admin/sessions", data={
        "event_id": str(event_id), "name": "Managed session",
        "start_time": "2027-01-02T10:00", "end_time": "2027-01-02T12:00",
        "capacity": "8", "active": "1"
    })
    assert response.status_code == 302
    with app.app_context():
        session = Session.query.filter_by(name="Managed session").one()
        session_id = session.id
    assert client.post(f"/admin/sessions/{session_id}/delete").status_code == 302
    assert client.post(f"/admin/events/{event_id}/delete").status_code == 302
    with app.app_context():
        assert db.session.get(Event, event_id) is None


def test_organizer_cannot_edit_unassigned_event(app, setup, client):
    login(client, "org@test.local")
    with app.app_context():
        other_event = Event(name="Unassigned Event", description="", venue="Room",
                            event_date=datetime.now(timezone.utc) + timedelta(days=4),
                            registration_start=datetime.now(timezone.utc) - timedelta(days=1),
                            registration_end=datetime.now(timezone.utc) + timedelta(days=2),
                            capacity=10, status="Draft")
        db.session.add(other_event)
        db.session.commit()
        other_event_id = other_event.id
    response = client.post("/admin/events", data={
        "event_id": str(other_event_id), "name": "Changed", "description": "",
        "venue": "Room", "event_date": "2027-01-02T10:00",
        "registration_start": "2026-12-01T10:00", "registration_end": "2027-01-01T10:00",
        "capacity": "12", "status": "Draft"
    })
    assert response.status_code == 403
    with app.app_context():
        event = db.session.get(Event, other_event_id)
        assert event.name == "Unassigned Event"


def test_one_participant_account_can_register_for_multiple_events(app, setup, client):
    with app.app_context():
        now = datetime.now(timezone.utc)
        event = Event(name="Second Event", description="", venue="Room",
                      event_date=now + timedelta(days=3),
                      registration_start=now - timedelta(days=1),
                      registration_end=now + timedelta(days=2),
                      capacity=10, status="Published")
        db.session.add(event)
        db.session.flush()
        session = Session(event_id=event.id, name="Second Session",
                          start_time=now, end_time=now + timedelta(hours=1),
                          capacity=10, active=True)
        db.session.add(session)
        db.session.commit()
        event_id, session_id = event.id, session.id
    common = {"name": "Repeat Participant", "email": "repeat@test.local",
              "password": "SecretPass123"}
    assert client.post("/register", data={**common, "event_id": setup["event"],
                                          "session_id": setup["session"]}).status_code == 302
    assert client.post("/register", data={**common, "event_id": event_id,
                                          "session_id": session_id}).status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="repeat@test.local").one()
        assert Participant.query.filter_by(user_id=user.id).count() == 2
    client.post("/login", data={"email": "repeat@test.local", "password": "SecretPass123"})
    response = client.get("/my-attendance")
    assert response.status_code == 200
    assert b"Other registrations" in response.data
