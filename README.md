# EventSync - Live Workshop Check-In

EventSync is a production-oriented Flask application for workshop registration, secure QR/pass check-in, live capacity monitoring, role-based management, attendance exports and audit history.

## Local setup

```bat
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
copy .env.example .env
python -m flask --app app.py db upgrade
python -m flask --app app.py seed
python -m flask --app app.py run
```

Open `http://127.0.0.1:5000`. Demo credentials are:

| Role | Email | Password |
|---|---|---|
| Administrator | admin@eventsync.local | Admin123! |
| Organizer | organizer@eventsync.local | Organize123! |
| Volunteer | volunteer1@eventsync.local | Volunteer123! |
| Participant | participant1@example.com | Participant123! |

Demo credentials must only be used locally. `flask seed` is idempotent but also creates sample events and participants. Use `python -m flask --app app.py seed-staff` to create only missing demo staff accounts; it refuses reserved participant emails and does not reset existing users or modify participant data.

| Role | Demo email | Demo password | Dashboard URL |
|---|---|---|---|
| Admin | `admin@eventsync.local` | `Admin123!` | `/admin` |
| Organizer | `organizer@eventsync.local` | `Organize123!` | `/dashboard` |
| Volunteer | `volunteer1@eventsync.local` | `Volunteer123!` | `/kiosk` |
| Volunteer 2 | `volunteer2@eventsync.local` | `Volunteer123!` | `/kiosk` |
| Participant | `participant1@example.com` | `Participant123!` | `/my-attendance` |

Login starts at `/login`; successful login redirects to the dashboard mapped to that account's saved role.

The public registration page remains at `/register`. A registrant who creates a password can sign in to `/my-attendance` with their email. A participant account can be linked to registrations for multiple events.
The migration links existing participant-role accounts by matching email. For legacy registrations without a matching account, an administrator can create a participant user with the same email to link the existing registrations.

## Database design

The normalized schema contains User, Event, Session, Participant, Registration, CheckInToken, Attendance, AuditLog and IdempotencyRecord. Registrations and attendance use database unique constraints. Counts are derived from Registration and Attendance records.

## Roles

- Administrator: users, events, sessions, attendance, revocation, export and audit.
- Organizer: assigned event workflows, participants, dashboard and reports.
- Volunteer: assigned kiosk check-in only.
- Participant: public/registration pages and own pass.
- Admin users can create organizer/volunteer/participant accounts, assign roles, and assign staff to event/session scopes. Registration does not accept a role field.
- Organizers can manage only their assigned events. Volunteers can check in only for their assigned event/session.

## API and live endpoints

- `GET /health` health check
- `GET /api/dashboard` live organizer/admin metrics
- `GET /api/sessions/<event_id>` session capacity
- `POST /api/checkin` secure atomic token check-in
- `GET /admin` administrator dashboard and event/session/user management
- `GET /dashboard` organizer live dashboard and assigned event management
- `GET /kiosk` volunteer check-in and operator history
- `GET /my-attendance` participant registration and check-in status/history
- `GET /attendance/history` scoped attendance report for admins and organizers

The dashboard polls every five seconds and exposes last-updated and stale/disconnected status.

## Testing

```bat
python -m pytest -q
```

Tests cover registration, duplicate prevention, unique IDs, check-in statuses, capacities, permissions, dashboard counts, audit creation, invalid forms, concurrent check-in and rollback.

## Render deployment

1. Push the repository, including `render.yaml`, to GitHub and create a Blueprint in Render from that repository.
2. The Blueprint defines the Python Web Service, PostgreSQL database, generated `SECRET_KEY`, and `DATABASE_URL` connection. It installs `requirements.txt` and uses `python -m flask --app app.py db upgrade && exec gunicorn 'app:create_app()'` to migrate the database before starting the Flask app factory.
3. Choose a persistent PostgreSQL plan when applying the Blueprint. Render's free PostgreSQL databases expire; check the selected service and database plans for any charges.
4. The database migration creates/updates the PostgreSQL schema. It does not copy data from your local SQLite database, which remains untouched. Do not run the demo seed in production.
5. Set `RATELIMIT_STORAGE_URI` to your Render Key Value Redis URL for shared rate limits across workers; `memory://` is for local development only.

Do not expose demo credentials in production. Gunicorn is the production server; `python app.py` / Flask development server is for local use only.
