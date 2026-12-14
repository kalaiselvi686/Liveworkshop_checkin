from datetime import datetime, timezone
from io import BytesIO
from functools import wraps
import csv

from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, jsonify, abort, Response, send_file, current_app)
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from .extensions import db, limiter
from .models import (User, Event, Session, Participant, Registration,
                     CheckInToken, Attendance, AuditLog, OrganizerAssignment,
                     VolunteerAssignment, as_utc)
from .services import (
    next_participant_id, create_token, audit, consume_token,
    consume_participant_id,
)

auth_bp = Blueprint("auth", __name__)
main_bp = Blueprint("main", __name__)
admin_bp = Blueprint("admin", __name__)
kiosk_bp = Blueprint("kiosk", __name__)


def roles(*allowed):
    def decorator(fn):
        @wraps(fn)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in allowed:
                abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return decorator


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def login():
    if request.method == "POST":
        user = User.query.filter_by(email=request.form.get("email", "").strip().lower()).first()
        if user and user.active and user.check_password(request.form.get("password", "")):
            login_user(user)
            destinations = {
                "administrator": "admin.admin_dashboard",
                "organizer": "main.dashboard",
                "volunteer": "kiosk.kiosk",
                "participant": "main.my_attendance",
            }
            return redirect(url_for(destinations[user.role]))
        flash("Invalid email or password.", "danger")
    return render_template("login.html")


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


@main_bp.route("/")
def index():
    events = Event.query.filter_by(status="Published", active=True).order_by(Event.event_date).all()
    return render_template("index.html", events=events)


@main_bp.route("/health")
def health():
    return jsonify(status="ok", live=True)


@main_bp.route("/register", methods=["GET", "POST"])
def register():
    events = Event.query.filter_by(status="Published", active=True).all()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        organization = request.form.get("organization", "").strip()
        password = request.form.get("password", "").strip()
        event_id = request.form.get("event_id", type=int)
        session_id = request.form.get("session_id", type=int)
        if not name or len(name) < 2 or "@" not in email:
            flash("Enter a valid name and email address.", "danger")
            return render_template("register.html", events=events)
        event = db.session.get(Event, event_id)
        session = db.session.get(Session, session_id)
        if not event or event.status != "Published" or not event.active:
            flash("This event is not open for registration.", "danger")
            return render_template("register.html", events=events)
        now = datetime.now(timezone.utc)
        if now < as_utc(event.registration_start) or now > as_utc(event.registration_end):
            flash("Registration is outside the allowed dates.", "danger")
            return render_template("register.html", events=events)
        if not session or session.event_id != event.id or not session.active:
            flash("Please select a valid active session.", "danger")
            return render_template("register.html", events=events)
        try:
            event_count = Registration.query.join(Participant).filter(
                Participant.event_id == event.id
            ).count()
            session_count = Registration.query.filter_by(session_id=session.id).count()
            if event_count >= event.capacity:
                flash("This event is full.", "danger")
                return render_template("register.html", events=events)
            if session_count >= session.capacity:
                flash("This session is full.", "danger")
                return render_template("register.html", events=events)
            if Participant.query.filter_by(event_id=event.id, email=email).first():
                flash("This email is already registered for the event.", "danger")
                return render_template("register.html", events=events)
            account = User.query.filter_by(email=email).first()
            if account and account.role != "participant":
                flash("This email belongs to an existing staff account.", "danger")
                return render_template("register.html", events=events)
            if not account:
                account = User(name=name, email=email, role="participant")
                account.set_password(password or __import__("secrets").token_urlsafe(12))
                db.session.add(account)
                db.session.flush()
            participant = Participant(
                participant_id=next_participant_id(), name=name, email=email,
                phone=phone, organization=organization, event_id=event.id,
                user_id=account.id
            )
            db.session.add(participant)
            db.session.flush()
            db.session.add(Registration(participant_id=participant.id, session_id=session.id))
            raw, token = create_token(participant, session, current_app.config["TOKEN_EXPIRY_MINUTES"])
            audit("Participant registered", "Participant", participant.participant_id,
                  new=f"event={event.id};session={session.id}")
            db.session.commit()
            return redirect(url_for("main.confirmation", participant_id=participant.participant_id, token=raw))
        except IntegrityError:
            db.session.rollback()
            flash("A duplicate registration was detected.", "danger")
    return render_template("register.html", events=events)


@main_bp.route("/confirmation")
def confirmation():
    participant_id = request.args.get("participant_id")
    raw = request.args.get("token")
    participant = Participant.query.filter_by(participant_id=participant_id).first_or_404()
    return render_template("confirmation.html", participant=participant,
                           registration=participant.registration, token=raw)


@main_bp.route("/pass/<participant_id>")
def participant_pass(participant_id):
    participant = Participant.query.filter_by(participant_id=participant_id).first_or_404()
    import qrcode
    token = CheckInToken.query.filter_by(participant_id=participant.id).order_by(CheckInToken.id.desc()).first()
    raw_token = request.args.get("token")
    qr = ""
    if raw_token:
        code = qrcode.make(raw_token)
        output = BytesIO()
        code.save(output, format="PNG")
        output.seek(0)
        import base64
        qr = "data:image/png;base64," + base64.b64encode(output.read()).decode()
    return render_template("pass.html", participant=participant,
                           registration=participant.registration, token=token, qr=qr)


@main_bp.route("/pass/<participant_id>/refresh", methods=["POST"])
@roles("participant")
def refresh_participant_pass(participant_id):
    participant = Participant.query.filter_by(
        participant_id=participant_id, user_id=current_user.id
    ).first_or_404()
    for existing in CheckInToken.query.filter_by(
        participant_id=participant.id, revoked=False, used=False
    ).all():
        existing.revoked = True
    raw_token, token = create_token(
        participant, participant.registration.session,
        current_app.config["TOKEN_EXPIRY_MINUTES"]
    )
    audit("Participant pass refreshed", "Participant", participant.participant_id,
          new=f"token_expires={token.expires_at.isoformat()}", user_id=current_user.id)
    db.session.commit()
    return redirect(url_for("main.participant_pass",
                            participant_id=participant.participant_id, token=raw_token))


@main_bp.route("/pass/<participant_id>/pdf")
def participant_pass_pdf(participant_id):
    participant = Participant.query.filter_by(participant_id=participant_id).first_or_404()
    raw_token = request.args.get("token", "")
    token = CheckInToken.query.filter_by(participant_id=participant.id).order_by(CheckInToken.id.desc()).first()

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib.colors import HexColor

    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4)
    pdf.setFillColor(HexColor("#0d1b3e"))
    pdf.rect(0, 760, 595, 82, fill=1, stroke=0)
    pdf.setFillColor(HexColor("#ffffff"))
    pdf.setFont("Helvetica-Bold", 22)
    pdf.drawString(50, 800, "EventSync")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(50, 780, "Smart Workshop Check-In Pass")

    pdf.setFillColor(HexColor("#17223b"))
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(50, 720, participant.name)
    pdf.setFont("Helvetica-Bold", 13)
    pdf.setFillColor(HexColor("#1d63e9"))
    pdf.drawString(50, 692, participant.participant_id)

    pdf.setFillColor(HexColor("#17223b"))
    pdf.setFont("Helvetica", 12)
    pdf.drawString(50, 650, f"Event: {participant.event.name}")
    pdf.drawString(50, 625, f"Session: {participant.registration.session.name}")
    if token:
        pdf.drawString(50, 600, f"Token expires: {token.expires_at.strftime('%d %b %Y, %I:%M %p')}")
    pdf.setFillColor(HexColor("#667085"))
    pdf.drawString(50, 560, "Present this pass or its QR token at the EventSync kiosk.")

    if raw_token:
        import qrcode
        qr_output = BytesIO()
        qrcode.make(raw_token).save(qr_output, format="PNG")
        qr_output.seek(0)
        pdf.drawImage(__import__("reportlab.lib.utils", fromlist=["ImageReader"]).ImageReader(qr_output),
                      220, 330, width=155, height=155)

    pdf.showPage()
    pdf.save()
    output.seek(0)
    return send_file(output, mimetype="application/pdf", as_attachment=True,
                     download_name=f"{participant.participant_id}-EventSync-Pass.pdf")


@main_bp.route("/dashboard")
@roles("administrator", "organizer")
def dashboard():
    events = Event.query.order_by(Event.event_date).all()
    if current_user.role == "organizer":
        event_ids = [a.event_id for a in OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id
        ).all()]
        events = [event for event in events if event.id in event_ids]
    sessions = Session.query.filter(Session.event_id.in_([e.id for e in events])).all() if events else []
    return render_template("dashboard.html", events=events, sessions=sessions)


@main_bp.route("/api/dashboard")
@roles("administrator", "organizer")
def dashboard_api():
    events = Event.query.all()
    sessions = Session.query.all()
    if current_user.role == "organizer":
        event_ids = [a.event_id for a in OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id
        ).all()]
        events = [e for e in events if e.id in event_ids]
        sessions = [s for s in sessions if s.event_id in event_ids]
    event_ids = [event.id for event in events]
    session_ids = [session.id for session in sessions]
    registered = Participant.query.filter(Participant.event_id.in_(event_ids)).count() if event_ids else 0
    checked = Attendance.query.filter(Attendance.session_id.in_(session_ids)).count() if session_ids else 0
    event_summary = []
    session_summary = []
    for event in events:
        event_registered = Participant.query.filter_by(event_id=event.id).count()
        event_checked = db.session.query(Attendance).join(Session).filter(Session.event_id == event.id).count()
        event_summary.append({"name": event.name, "registered": event_registered, "checked": event_checked})
    for session in sessions:
        session_summary.append({
            "name": session.name,
            "registered": Registration.query.filter_by(session_id=session.id).count(),
            "checked": Attendance.query.filter_by(session_id=session.id).count()
        })
    seat_remaining = sum(max(0, s.capacity - Attendance.query.filter_by(session_id=s.id).count()) for s in sessions)
    return jsonify({
        "events": len(events),
        "registered": registered,
        "checked": checked,
        "remaining": seat_remaining,
        "percentage": round((checked / registered * 100) if registered else 0, 1),
        "active_sessions": sum(1 for s in sessions if s.active),
        "recent": [{
            "name": (db.session.get(Participant, a.participant_id).participant_id
                     if db.session.get(Participant, a.participant_id) else str(a.participant_id)),
            "time": a.checked_in_at.isoformat()
        } for a in Attendance.query.filter(
            Attendance.session_id.in_(session_ids)
        ).order_by(Attendance.checked_in_at.desc()).limit(8)] if session_ids else [],
        "events_summary": event_summary,
        "sessions_summary": session_summary,
        "updated": datetime.now(timezone.utc).isoformat()
    })


@main_bp.route("/participants")
@roles("administrator", "organizer")
def participants():
    query = request.args.get("q", "").strip()
    event_id = request.args.get("event_id", type=int)
    session_id = request.args.get("session_id", type=int)
    attendance = request.args.get("attendance", "")
    page = request.args.get("page", 1, type=int)
    participants = Participant.query
    if current_user.role == "organizer":
        event_ids = [a.event_id for a in OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id
        ).all()]
        participants = participants.filter(Participant.event_id.in_(event_ids))
    if query:
        participants = participants.filter(or_(Participant.name.ilike(f"%{query}%"),
                                              Participant.email.ilike(f"%{query}%"),
                                              Participant.participant_id.ilike(f"%{query}%")))
    if event_id:
        participants = participants.filter_by(event_id=event_id)
    if session_id:
        participants = participants.join(Registration).filter(Registration.session_id == session_id)
    if attendance == "checked":
        participants = participants.join(Attendance)
    elif attendance == "not_checked":
        participants = participants.filter(~Participant.id.in_(db.session.query(Attendance.participant_id)))
    pagination = participants.order_by(Participant.created_at.desc()).paginate(page=page, per_page=10)
    return render_template("participants.html", pagination=pagination,
                           events=Event.query.all(), sessions=Session.query.all())


@main_bp.route("/participants/<participant_id>")
@roles("administrator", "organizer")
def participant_detail(participant_id):
    participant = Participant.query.filter_by(participant_id=participant_id).first_or_404()
    if current_user.role == "organizer":
        assigned = OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id, event_id=participant.event_id
        ).first()
        if not assigned:
            abort(403)
    return render_template("participant_detail.html", participant=participant)


@main_bp.route("/my-attendance")
@roles("participant")
def my_attendance():
    participant_records = Participant.query.filter_by(user_id=current_user.id).order_by(
        Participant.created_at.desc()
    ).all()
    if not participant_records:
        flash("No participant registration is linked to this account.", "warning")
        return render_template("my_attendance.html", participant=None,
                               registration=None, attendances=[], history=[],
                               participant_records=[])
    participant = participant_records[0]
    participant_record_ids = [record.id for record in participant_records]
    attendances = Attendance.query.filter(
        Attendance.participant_id.in_(participant_record_ids)
    ).order_by(Attendance.checked_in_at.desc()).all()
    history = AuditLog.query.filter(
        AuditLog.entity_type.in_(["Participant", "Attendance"]),
        AuditLog.entity_id.in_(
            [record.participant_id for record in participant_records]
            + [str(a.id) for a in attendances]
        )
    ).order_by(AuditLog.created_at.desc()).limit(50).all()
    return render_template("my_attendance.html", participant=participant,
                           registration=participant.registration,
                           attendances=attendances, history=history,
                           participant_records=participant_records,
                           attended_participant_ids={a.participant_id for a in attendances})


@main_bp.route("/attendance/history")
@roles("administrator", "organizer")
def attendance_history():
    event_id = request.args.get("event_id", type=int)
    session_id = request.args.get("session_id", type=int)
    page = request.args.get("page", 1, type=int)
    query = Attendance.query.join(Session)
    if current_user.role == "organizer":
        event_ids = [a.event_id for a in OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id
        ).all()]
        query = query.filter(Session.event_id.in_(event_ids))
    if event_id:
        query = query.filter(Session.event_id == event_id)
    if session_id:
        query = query.filter(Attendance.session_id == session_id)
    pagination = query.order_by(Attendance.checked_in_at.desc()).paginate(page=page, per_page=20)
    records = []
    for attendance in pagination.items:
        participant = db.session.get(Participant, attendance.participant_id)
        session = db.session.get(Session, attendance.session_id)
        records.append({
            "participant_id": participant.participant_id if participant else "-",
            "name": participant.name if participant else "-",
            "event": session.event.name if session else "-",
            "session": session.name if session else "-",
            "checked_in_at": attendance.checked_in_at,
            "method": attendance.check_in_method,
            "operator": attendance.checked_in_by.name if attendance.checked_in_by else "System",
        })
    return render_template("attendance_history.html", pagination=pagination,
                           attendance_records=records,
                           events=Event.query.all(), sessions=Session.query.all())


@main_bp.route("/participants/<participant_id>/revoke", methods=["POST"])
@roles("administrator")
def revoke_token(participant_id):
    participant = Participant.query.filter_by(participant_id=participant_id).first_or_404()
    tokens = CheckInToken.query.filter_by(participant_id=participant.id, revoked=False).all()
    for token in tokens:
        token.revoked = True
    participant.revoked = True
    audit("Token revoked", "Participant", participant.participant_id,
          user_id=current_user.id)
    db.session.commit()
    flash("Participant token revoked.", "success")
    return redirect(request.referrer or url_for("main.participant_detail", participant_id=participant_id))


@kiosk_bp.route("/kiosk")
@roles("administrator", "volunteer", "organizer")
def kiosk():
    events = Event.query.filter_by(status="Published", active=True)
    if current_user.role == "volunteer":
        event_ids = [a.event_id for a in VolunteerAssignment.query.filter_by(
            volunteer_id=current_user.id
        ).all()]
        events = events.filter(Event.id.in_(event_ids)) if event_ids else events.filter(False)
    elif current_user.role == "organizer":
        event_ids = [a.event_id for a in OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id
        ).all()]
        events = events.filter(Event.id.in_(event_ids)) if event_ids else events.filter(False)
    available_events = events.all()
    history_query = Attendance.query.order_by(Attendance.checked_in_at.desc())
    if current_user.role == "volunteer":
        history_query = history_query.filter_by(checked_in_by_id=current_user.id)
    elif current_user.role == "organizer":
        history_query = history_query.join(Session).filter(
            Session.event_id.in_([e.id for e in available_events])
        )
    history = history_query.limit(20).all()
    return render_template("kiosk.html", events=available_events, history=history)


@kiosk_bp.route("/api/checkin", methods=["POST"])
@roles("administrator", "volunteer", "organizer")
@limiter.limit("30 per minute")
def checkin_api():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form
    try:
        event_id = int(data.get("event_id") or 0)
        session_id = int(data.get("session_id") or 0)
    except (TypeError, ValueError):
        return jsonify(status="invalid_request", message="Select a valid event and session."), 400
    if not event_id or not session_id:
        return jsonify(status="invalid_request", message="Select an event and session."), 400
    if current_user.role == "volunteer":
        assignment = VolunteerAssignment.query.filter_by(
            volunteer_id=current_user.id, event_id=event_id
        ).filter(or_(VolunteerAssignment.session_id == None,
                     VolunteerAssignment.session_id == session_id)).first()
        if not assignment:
            return jsonify(status="unauthorized_assignment",
                           message="This kiosk is not assigned to the selected event/session."), 403
    elif current_user.role == "organizer":
        assignment = OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id, event_id=event_id
        ).first()
        if not assignment:
            return jsonify(status="unauthorized_assignment",
                           message="You are not assigned to this event."), 403
    raw_token = str(data.get("token") or "").strip()
    participant_id = str(data.get("participant_id") or "").strip()
    if participant_id:
        code, status, message = consume_participant_id(
            participant_id, event_id, session_id, current_user.id
        )
    else:
        code, status, message = consume_token(
            raw_token, event_id, session_id,
            data.get("idempotency_key", "") if hasattr(data, "get") else "",
            current_user.id,
        )
    response = {"status": status, "message": message}
    if code == 200:
        participant = Participant.query.filter_by(participant_id=participant_id).first() if participant_id else None
        if not participant:
            token = CheckInToken.query.filter_by(
                token_hash=__import__("hashlib").sha256(raw_token.encode()).hexdigest()
            ).first()
            participant = db.session.get(Participant, token.participant_id) if token else None
        attendance = Attendance.query.filter_by(
            participant_id=participant.id, session_id=session_id
        ).first() if participant else None
        if participant and attendance:
            response["participant"] = {
                "participant_id": participant.participant_id,
                "name": participant.name,
                "event": participant.event.name,
                "session": db.session.get(Session, session_id).name,
                "checked_in_at": attendance.checked_in_at.isoformat(),
            }
    return jsonify(response), code


@main_bp.route("/api/sessions/<int:event_id>")
def sessions_api(event_id):
    sessions = Session.query.filter_by(event_id=event_id, active=True)
    if current_user.is_authenticated and current_user.role == "volunteer":
        assignments = VolunteerAssignment.query.filter_by(
            volunteer_id=current_user.id, event_id=event_id
        ).all()
        session_ids = [a.session_id for a in assignments if a.session_id]
        if not session_ids:
            has_event_assignment = any(a.session_id is None for a in assignments)
            if not has_event_assignment:
                sessions = sessions.filter(False)
        else:
            sessions = sessions.filter(Session.id.in_(session_ids))
    elif current_user.is_authenticated and current_user.role == "organizer":
        if not OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id, event_id=event_id
        ).first():
            sessions = sessions.filter(False)
    return jsonify([{"id": s.id, "name": s.name,
                     "registered": Registration.query.filter_by(session_id=s.id).count(),
                     "checked": Attendance.query.filter_by(session_id=s.id).count(),
                     "capacity": s.capacity} for s in sessions.all()])


@admin_bp.route("/admin")
@roles("administrator")
def admin_dashboard():
    return render_template("admin.html", users=User.query.order_by(User.name).all(),
                           events=Event.query.order_by(Event.event_date).all(),
                           sessions=Session.query.order_by(Session.event_id, Session.start_time).all(),
                           total_participants=Participant.query.count(),
                           total_events=Event.query.count(),
                           total_sessions=Session.query.count(),
                           total_attendance=Attendance.query.count(),
                           total_registered=Registration.query.count(),
                           logs=AuditLog.query.order_by(AuditLog.created_at.desc()).limit(30).all(),
                           organizer_assignments=OrganizerAssignment.query.all(),
                           volunteer_assignments=VolunteerAssignment.query.all())


@admin_bp.route("/admin/users", methods=["POST"])
@roles("administrator")
def update_user():
    user_id = request.form.get("user_id", type=int)
    role = request.form.get("role")
    active = request.form.get("active") == "1"
    user = db.session.get(User, user_id)
    if not user or role not in {"administrator", "organizer", "volunteer", "participant"}:
        flash("Invalid user or role.", "danger")
        return redirect(url_for("admin.admin_dashboard"))
    old_role = user.role
    user.role = role
    user.active = active
    if role == "participant":
        Participant.query.filter_by(email=user.email, user_id=None).update(
            {Participant.user_id: user.id}, synchronize_session=False
        )
    audit("Role changed", "User", user.id, old=old_role, new=role,
          user_id=current_user.id)
    db.session.commit()
    flash("User updated.", "success")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/users/create", methods=["POST"])
@roles("administrator")
def create_user():
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    role = request.form.get("role", "")
    if not name or "@" not in email or len(password) < 8:
        flash("Enter a name, valid email and password of at least 8 characters.", "danger")
        return redirect(url_for("admin.admin_dashboard"))
    if role not in {"organizer", "volunteer", "participant"}:
        flash("Select a valid non-admin role. Administrator access cannot be self-assigned.", "danger")
        return redirect(url_for("admin.admin_dashboard"))
    if User.query.filter_by(email=email).first():
        flash("An account already uses this email.", "danger")
        return redirect(url_for("admin.admin_dashboard"))
    user = User(name=name, email=email, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    if role == "participant":
        Participant.query.filter_by(email=email, user_id=None).update(
            {Participant.user_id: user.id}, synchronize_session=False
        )
    audit("User created", "User", user.id, new=f"role={role}", user_id=current_user.id)
    db.session.commit()
    flash("User account created.", "success")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/assignments", methods=["POST"])
@roles("administrator")
def save_assignment():
    role = request.form.get("role")
    user_id = request.form.get("user_id", type=int)
    event_id = request.form.get("event_id", type=int)
    session_id = request.form.get("session_id", type=int) or None
    user = db.session.get(User, user_id)
    event = db.session.get(Event, event_id)
    if not user or not event:
        flash("Invalid user or event.", "danger")
        return redirect(url_for("admin.admin_dashboard"))
    if role == "organizer":
        if user.role != "organizer":
            flash("Assign only an organizer account to organizer events.", "danger")
            return redirect(url_for("admin.admin_dashboard"))
        assignment = OrganizerAssignment.query.filter_by(
            organizer_id=user_id, event_id=event_id
        ).first()
        if not assignment:
            db.session.add(OrganizerAssignment(organizer_id=user_id, event_id=event_id))
    elif role == "volunteer":
        if user.role != "volunteer":
            flash("Assign only a volunteer account to volunteer events.", "danger")
            return redirect(url_for("admin.admin_dashboard"))
        if session_id:
            session = db.session.get(Session, session_id)
            if not session or session.event_id != event_id:
                flash("Invalid session assignment.", "danger")
                return redirect(url_for("admin.admin_dashboard"))
        assignment = VolunteerAssignment.query.filter_by(
            volunteer_id=user_id, event_id=event_id, session_id=session_id
        ).first()
        if not assignment:
            db.session.add(VolunteerAssignment(
                volunteer_id=user_id, event_id=event_id, session_id=session_id
            ))
    else:
        flash("Invalid assignment role.", "danger")
        return redirect(url_for("admin.admin_dashboard"))
    audit("Role assignment changed", "Assignment", f"{role}:{user_id}:{event_id}",
          new=f"session={session_id or 'all'}", user_id=current_user.id)
    db.session.commit()
    flash("Assignment saved.", "success")
    return redirect(url_for("admin.admin_dashboard"))


@admin_bp.route("/admin/events", methods=["POST"])
@roles("administrator", "organizer")
def save_event():
    event_id = request.form.get("event_id", type=int)
    event = db.session.get(Event, event_id) if event_id else Event()
    if not event:
        abort(404)
    if current_user.role == "organizer" and event_id and not OrganizerAssignment.query.filter_by(
        organizer_id=current_user.id, event_id=event.id
    ).first():
        abort(403)
    try:
        name = request.form.get("name", "").strip()
        venue = request.form.get("venue", "").strip()
        capacity = request.form.get("capacity", type=int)
        status = request.form.get("status", "Draft")
        event_date = datetime.fromisoformat(request.form["event_date"]).replace(tzinfo=timezone.utc)
        registration_start = datetime.fromisoformat(request.form["registration_start"]).replace(tzinfo=timezone.utc)
        registration_end = datetime.fromisoformat(request.form["registration_end"]).replace(tzinfo=timezone.utc)
    except (KeyError, ValueError):
        flash("Provide valid event dates and required fields.", "danger")
        return redirect(url_for("main.dashboard" if current_user.role == "organizer" else "admin.admin_dashboard"))
    if (not name or not venue or not capacity or capacity < 1
            or status not in {"Draft", "Published", "Completed", "Cancelled"}
            or registration_start > registration_end):
        flash("Complete event fields with valid capacity, status and registration dates.", "danger")
        return redirect(url_for("main.dashboard" if current_user.role == "organizer" else "admin.admin_dashboard"))
    is_new = event_id is None
    event.name = name
    event.description = request.form.get("description", "").strip()
    event.venue = venue
    event.capacity = capacity
    event.status = status
    event.event_date = event_date
    event.registration_start = registration_start
    event.registration_end = registration_end
    db.session.add(event)
    db.session.flush()
    if is_new and current_user.role == "organizer":
        db.session.add(OrganizerAssignment(organizer_id=current_user.id, event_id=event.id))
    audit("Event created" if is_new else "Event updated", "Event", event.id,
          new=event.name, user_id=current_user.id)
    db.session.commit()
    flash("Event saved.", "success")
    return redirect(url_for("main.dashboard" if current_user.role == "organizer" else "admin.admin_dashboard"))


@admin_bp.route("/admin/sessions", methods=["POST"])
@roles("administrator", "organizer")
def save_session():
    session_id = request.form.get("session_id", type=int)
    session = db.session.get(Session, session_id) if session_id else Session()
    if not session:
        abort(404)
    event_id = request.form.get("event_id", type=int)
    event = db.session.get(Event, event_id)
    if current_user.role == "organizer":
        if not event or not OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id, event_id=event_id
        ).first():
            abort(403)
        if session_id and session.event_id != event_id:
            abort(403)
    try:
        name = request.form.get("name", "").strip()
        start_time = datetime.fromisoformat(request.form["start_time"]).replace(tzinfo=timezone.utc)
        end_time = datetime.fromisoformat(request.form["end_time"]).replace(tzinfo=timezone.utc)
        capacity = request.form.get("capacity", type=int)
    except (KeyError, ValueError):
        flash("Provide valid session dates and required fields.", "danger")
        return redirect(url_for("main.dashboard" if current_user.role == "organizer" else "admin.admin_dashboard"))
    if not event or not name or not capacity or capacity < 1 or start_time >= end_time:
        flash("Complete session fields with valid event, dates and capacity.", "danger")
        return redirect(url_for("main.dashboard" if current_user.role == "organizer" else "admin.admin_dashboard"))
    is_new = session_id is None
    session.event_id = event_id
    session.name = name
    session.start_time = start_time
    session.end_time = end_time
    session.capacity = capacity
    active_values = request.form.getlist("active")
    session.active = not active_values or "1" in active_values
    db.session.add(session)
    db.session.flush()
    audit("Session created" if is_new else "Session updated", "Session", session.id,
          new=session.name, user_id=current_user.id)
    db.session.commit()
    flash("Session saved.", "success")
    return redirect(url_for("main.dashboard" if current_user.role == "organizer" else "admin.admin_dashboard"))


@admin_bp.route("/admin/events/<int:event_id>/delete", methods=["POST"])
@roles("administrator", "organizer")
def delete_event(event_id):
    event = db.session.get(Event, event_id)
    if not event:
        abort(404)
    if current_user.role == "organizer" and not OrganizerAssignment.query.filter_by(
        organizer_id=current_user.id, event_id=event.id
    ).first():
        abort(403)
    participant_count = Participant.query.filter_by(event_id=event.id).count()
    if participant_count:
        event.active = False
        event.status = "Cancelled"
        action = "Event archived"
        message = "Event has registrations; it was cancelled and archived to preserve history."
    else:
        VolunteerAssignment.query.filter_by(event_id=event.id).delete()
        OrganizerAssignment.query.filter_by(event_id=event.id).delete()
        db.session.delete(event)
        action = "Event deleted"
        message = "Event deleted."
    audit(action, "Event", event.id, old=event.name, user_id=current_user.id)
    db.session.commit()
    flash(message, "success")
    return redirect(url_for("main.dashboard" if current_user.role == "organizer" else "admin.admin_dashboard"))


@admin_bp.route("/admin/sessions/<int:session_id>/delete", methods=["POST"])
@roles("administrator", "organizer")
def delete_session(session_id):
    session = db.session.get(Session, session_id)
    if not session:
        abort(404)
    if current_user.role == "organizer" and not OrganizerAssignment.query.filter_by(
        organizer_id=current_user.id, event_id=session.event_id
    ).first():
        abort(403)
    has_records = (
        Registration.query.filter_by(session_id=session.id).first()
        or Attendance.query.filter_by(session_id=session.id).first()
    )
    if has_records:
        session.active = False
        action = "Session archived"
        message = "Session has participant records; it was deactivated to preserve history."
    else:
        VolunteerAssignment.query.filter_by(session_id=session.id).delete()
        db.session.delete(session)
        action = "Session deleted"
        message = "Session deleted."
    audit(action, "Session", session.id, old=session.name, user_id=current_user.id)
    db.session.commit()
    flash(message, "success")
    return redirect(url_for("main.dashboard" if current_user.role == "organizer" else "admin.admin_dashboard"))


@main_bp.route("/attendance/export")
@roles("administrator", "organizer")
def export_attendance():
    output = BytesIO()
    text = __import__("io").StringIO()
    writer = csv.writer(text)
    writer.writerow(["Participant ID", "Name", "Email", "Event", "Session", "Checked In", "Time"])
    attendances = Attendance.query.join(Session)
    if current_user.role == "organizer":
        event_ids = [a.event_id for a in OrganizerAssignment.query.filter_by(
            organizer_id=current_user.id
        ).all()]
        attendances = attendances.filter(Session.event_id.in_(event_ids))
    for attendance in attendances.order_by(Attendance.checked_in_at.desc()).all():
        participant = db.session.get(Participant, attendance.participant_id)
        session = db.session.get(Session, attendance.session_id)
        writer.writerow([participant.participant_id, participant.name, participant.email,
                         session.event.name, session.name, "Yes",
                         attendance.checked_in_at.isoformat()])
    output.write(text.getvalue().encode("utf-8-sig"))
    output.seek(0)
    return send_file(output, mimetype="text/csv",
                     as_attachment=True, download_name="attendance.csv")


@admin_bp.route("/audit")
@roles("administrator")
def audit_logs():
    page = request.args.get("page", 1, type=int)
    pagination = AuditLog.query.order_by(AuditLog.created_at.desc()).paginate(page=page, per_page=20)
    return render_template("audit.html", pagination=pagination)
