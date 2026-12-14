# Requirements Checklist

| PDF requirement | Implementation | Verification |
|---|---|---|
| Flask application factory | `app/__init__.py`, `app.py` | pytest app fixture |
| Role authorization | `app/routes.py` role decorator | unauthorized role test |
| Event/session CRUD | `app/routes.py`, `app/templates/admin.html`, `app/templates/dashboard.html` | admin create/update/delete test |
| Registration and validation | `app/routes.py`, `app/models.py` | successful/invalid/duplicate tests |
| Unique permanent participant IDs | `app/services.py` | unique ID test |
| Secure hashed short-lived tokens | `app/models.py`, `app/services.py` | expiry/revoke tests |
| Smart QR pass | `app/templates/pass.html` | pass route |
| Kiosk check-in | `app/templates/kiosk.html`, `app/routes.py` | check-in tests |
| Atomic duplicate prevention | `app/services.py`, Attendance unique constraint | concurrent and manual duplicate tests |
| Live dashboard | `app/templates/admin.html`, `app/templates/dashboard.html`, `app/static/js/app.js` | live count API test |
| Participant search/filter/pagination | `main.participants` | implementation |
| Immutable audit records | `AuditLog`, audit blueprint | audit test |
| CSV export | `main.export_attendance` | implementation |
| Seed demo data | `app/seed.py`, `flask seed` | idempotent seed |
| Security controls | CSRF, password hashing, login, rate limiter | login/role tests |
| Automated tests | `tests/test_app.py` | `pytest -q` |
| Render deployment | `Procfile`, `.env.example`, README | configuration review |
| FR-01 role-based login | `app/routes.py`, `app/models.py` | role redirect and role-access tests |
| FR-02 admin attendance dashboard | `app/templates/admin.html`, dashboard API | admin dashboard and live count tests |
| FR-03 volunteer check-in | `app/templates/kiosk.html`, `app/routes.py`, `app/services.py` | token and manual-ID check-in tests |
| FR-04 secure QR/token verification | `app/services.py`, `app/templates/pass.html`, `app/static/js/app.js` | token expiry, revoke and wrong-session tests |
| FR-05 duplicate prevention | Attendance unique constraint, `consume_token` | concurrent duplicate test |
| FR-06 live attendance updates | dashboard polling, `/api/dashboard` | dashboard polling implementation |
| FR-07 participant attendance status | `app/templates/my_attendance.html` | participant status test |
| FR-08 attendance history and audit | `app/templates/attendance_history.html`, `AuditLog` | audit and history route tests |
| Attendance operator identity | `Attendance.checked_in_by_id`, `migrations/versions/8a4c91f20d6e_add_attendance_operator.py` | check-in operator persistence test |
| Multiple event registrations on one participant account and legacy account linking | `Participant.user_id`, migrations `c51f3b2a94d8` and `d92f6a31c847` | multi-event registration and account-linking tests |
