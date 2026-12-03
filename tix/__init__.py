"""Web entry points for QLCLE Tix."""
from datetime import timedelta
import hashlib
from io import BytesIO
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit

from flask import (
    Flask, abort, redirect, render_template, request, send_file, session, url_for,
)
import qrcode
from werkzeug.security import check_password_hash, generate_password_hash

from . import core


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("TIX_SECRET"),
        DATABASE=os.environ.get("TIX_DATABASE", str(Path(app.instance_path) / "tix.sqlite3")),
        PUBLIC_ORIGIN=os.environ.get("TIX_PUBLIC_ORIGIN", "http://localhost:5000"),
        AI_ENABLED=os.environ.get("TIX_AI_ENABLED") == "1",
        MAX_CONTENT_LENGTH=core.MAX_PHOTOS * core.MAX_FILE + 1024 * 1024,
        MAX_FORM_PARTS=12,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,
    )
    app.config.update(config or {})
    if len(app.config["SECRET_KEY"] or "") < 32:
        raise RuntimeError("Set TIX_SECRET to a random value of at least 32 characters")
    origin = urlsplit(app.config["PUBLIC_ORIGIN"])
    if (origin.scheme not in ("http", "https") or not origin.hostname or origin.username
            or origin.path or origin.query or origin.fragment):
        raise RuntimeError("TIX_PUBLIC_ORIGIN must be an origin without a trailing slash")
    app.config["SESSION_COOKIE_SECURE"] = origin.scheme == "https"
    app.config["TRUSTED_HOSTS"] = [origin.hostname]
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    with core.database(app.config["DATABASE"]) as db:
        db.executescript(core.SCHEMA)

    # A valid hash keeps the password check comparable for unknown staff IDs.
    dummy_password = generate_password_hash(secrets.token_urlsafe())

    def db_connection():
        return core.database(app.config["DATABASE"])

    def ticket_for(db, token):
        ticket = db.execute("SELECT * FROM tickets WHERE token=?", (token,)).fetchone()
        if ticket is None or ticket["purpose"] == "reference":
            abort(404)
        return ticket

    def assigned(db, event):
        return db.execute(
            "SELECT 1 FROM assignments WHERE event_id=? AND staff_id=?",
            (event, session.get("staff")),
        ).fetchone() is not None

    @app.context_processor
    def form_variables():
        return {
            "csrf": session.setdefault("csrf", secrets.token_urlsafe(24)),
            "max_photos": core.MAX_PHOTOS,
        }

    def require_csrf():
        expected = session.get("csrf", "")
        supplied = request.form.get("csrf", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            abort(403)

    @app.before_request
    def verify_form():
        if request.method == "POST" and request.endpoint not in ("view_ticket", "integration_ticket"):
            require_csrf()

    @app.after_request
    def response_headers(response):
        image_sources = "'self' blob:" if request.endpoint == "view_ticket" else "'self'"
        response.headers.update({
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Robots-Tag": "noindex, nofollow",
            "Content-Security-Policy": (
                f"default-src 'none'; img-src {image_sources}; style-src 'self'; script-src 'self'; "
                "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
            ),
        })
        return response

    @app.errorhandler(413)
    def oversized(_error):
        return render_template("page.html", message="容量または枚数の上限を超えました。戻って選び直してください。"), 413

    @app.route("/login", methods=["GET", "POST"])
    def login():
        token = request.values.get("ticket", "")
        if request.method == "POST":
            staff = request.form.get("staff", "")
            password = request.form.get("password", "")
            with db_connection() as db:
                record = db.execute("SELECT password FROM staff WHERE id=?", (staff,)).fetchone()
            valid = len(password) <= 256 and check_password_hash(
                record["password"] if record else dummy_password, password,
            )
            if record and valid:
                session.clear()
                session["staff"] = staff
                session.permanent = True
                if token:
                    return redirect(url_for("view_ticket", token=token), 303)
                return redirect(url_for("dashboard"), 303)
            return render_template("page.html", login=True, token=token, message="ログイン情報を確認してください。"), 401
        return render_template("page.html", login=True, token=token)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"), 303)

    @app.get("/")
    def dashboard():
        if not session.get("staff"):
            return redirect(url_for("login"))
        with db_connection() as db:
            events = db.execute(
                "SELECT e.* FROM events e JOIN assignments a ON a.event_id=e.id WHERE a.staff_id=?",
                (session["staff"],),
            ).fetchall()
            tickets = db.execute(
                """SELECT t.*,e.name FROM tickets t JOIN assignments a ON a.event_id=t.event_id
                   JOIN events e ON e.id=t.event_id WHERE a.staff_id=? AND t.purpose!='reference'
                   ORDER BY t.rowid DESC""", (session["staff"],),
            ).fetchall()
        return render_template("page.html", events=events, tickets=tickets, now=core.now())

    @app.post("/events/<event>/tickets")
    def issue_ticket(event):
        purpose = request.form.get("purpose")
        if purpose not in ("normal", "evaluation"):
            abort(400)
        with db_connection() as db:
            if not assigned(db, event):
                abort(403)
            token = core.issue(db, event, purpose, 14)
        return redirect(url_for("ticket_card", token=token), 303)

    @app.post("/t/<token>/revoke")
    def revoke(token):
        with db_connection() as db:
            ticket = ticket_for(db, token)
            if not assigned(db, ticket["event_id"]):
                abort(403)
            db.execute("UPDATE tickets SET state='revoked' WHERE token=?", (token,))
            db.execute("DELETE FROM photos WHERE token=?", (token,))
            db.execute("DELETE FROM comments WHERE token=?", (token,))
        return redirect(url_for("dashboard"), 303)

    @app.get("/t/<token>/card")
    @app.get("/t/<token>/qr.png", endpoint="ticket_qr")
    def ticket_card(token):
        with db_connection() as db:
            ticket = ticket_for(db, token)
            if not assigned(db, ticket["event_id"]):
                abort(403)
            if not core.active(ticket):
                abort(410)
        address = app.config["PUBLIC_ORIGIN"] + url_for("view_ticket", token=token)
        if request.path.endswith("/qr.png"):
            png = BytesIO()
            qrcode.make(address).save(png, format="PNG")
            png.seek(0)
            return send_file(png, mimetype="image/png")
        return render_template("page.html", card=True, ticket=ticket, address=address)

    @app.route("/t/<token>", methods=["GET", "POST"])
    def view_ticket(token):
        with db_connection() as db:
            ticket = ticket_for(db, token)
            staff = assigned(db, ticket["event_id"])
            evaluation = ticket["purpose"] == "evaluation"
            if not core.active(ticket):
                return render_template("page.html", message="このチケットの利用は終了しました。"), 410
            if request.method == "POST":
                if evaluation and not staff:
                    abort(403)
                require_csrf()
                if ticket["state"] == "ready":
                    return redirect(url_for("view_ticket", token=token), 303)
                try:
                    uploads = request.files.getlist("photos")
                    if not 1 <= len(uploads) <= core.MAX_PHOTOS:
                        raise ValueError("写真を1〜5枚選んでください。")
                    photos = [core.prepare_photo(photo) for photo in uploads]
                except ValueError as error:
                    return render_template("page.html", ticket=ticket, upload=True, assigned_staff=staff, message=str(error)), 400
                db.execute("BEGIN IMMEDIATE")
                if evaluation and not assigned(db, ticket["event_id"]):
                    abort(403)
                if not core.register(db, token, photos, app.config["AI_ENABLED"]):
                    if not core.active(ticket_for(db, token)):
                        abort(410)
                return redirect(url_for("view_ticket", token=token), 303)
            if evaluation and not staff:
                return render_template(
                    "page.html", ticket=ticket, message="担当スタッフ向けのチケットです。", staff_login=True,
                )
            if ticket["state"] == "pending":
                return render_template("page.html", ticket=ticket, upload=True, assigned_staff=staff)
            positions = db.execute(
                "SELECT position FROM photos WHERE token=? ORDER BY position", (token,),
            ).fetchall()
            comment = db.execute("SELECT state,body FROM comments WHERE token=?", (token,)).fetchone()
        return render_template("page.html", ticket=ticket, photos=positions, comment=comment, assigned_staff=staff)

    @app.get("/t/<token>/photo/<int:position>")
    @app.get("/t/<token>/comment")
    def ticket_content(token, position=None):
        with db_connection() as db:
            db.execute("BEGIN")
            ticket = ticket_for(db, token)
            if not core.active(ticket):
                abort(410)
            evaluation = ticket["purpose"] == "evaluation"
            if evaluation and not assigned(db, ticket["event_id"]):
                abort(403)
            if ticket["state"] != "ready":
                abort(404)
            if position is None:
                if not evaluation:
                    abort(404)
                comment = db.execute("SELECT state,body FROM comments WHERE token=?", (token,)).fetchone()
                return dict(comment) if comment else abort(404)
            photo = db.execute(
                "SELECT jpeg FROM photos WHERE token=? AND position=?", (token, position),
            ).fetchone()
            if photo is None:
                abort(404)
            return send_file(BytesIO(photo["jpeg"]), mimetype="image/jpeg", download_name=f"photo-{position}.jpg")

    @app.post("/api/v1/tickets")
    @app.get("/api/v1/tickets/<token>")
    def integration_ticket(token=None):
        scheme, _, key = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not key:
            abort(401)
        with db_connection() as db:
            integration = db.execute(
                "SELECT event_id FROM integrations WHERE digest=?",
                (hashlib.sha256(key.encode()).hexdigest(),),
            ).fetchone()
            if not integration:
                abort(401)
            event = integration["event_id"]
            if token is None:
                data = request.get_json()
                if not isinstance(data, dict):
                    abort(400)
                kind, identifier, days = data.get("target_type"), data.get("target_id"), data.get("days", 14)
                if (not isinstance(kind, str) or not 1 <= len(kind) <= 64 or
                        not isinstance(identifier, str) or not 1 <= len(identifier) <= 256 or
                        type(days) is not int or not 1 <= days <= 14):
                    abort(400)
                token = core.issue(db, event, "reference", days, kind, identifier)
            item = db.execute(
                """SELECT token,state,expires,target_type,target_id FROM tickets
                   WHERE token=? AND event_id=? AND purpose='reference'""", (token, event),
            ).fetchone()
            if item is None:
                abort(404)
            result = dict(item)
            if item["state"] != "revoked" and item["expires"] <= core.now():
                result["state"] = "expired"
            return result, (201 if request.method == "POST" else 200)

    return app
