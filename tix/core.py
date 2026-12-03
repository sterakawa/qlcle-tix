"""Ticket persistence and image validation shared by the web app and worker."""
from contextlib import contextmanager
from io import BytesIO
import secrets
import sqlite3
import time

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()
MAX_PHOTOS = 5
MAX_FILE = 20 * 1024 * 1024
DAY = 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS groups (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(id),
    service TEXT NOT NULL, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS staff (id TEXT PRIMARY KEY, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assignments (
    event_id TEXT REFERENCES events(id), staff_id TEXT REFERENCES staff(id),
    PRIMARY KEY(event_id, staff_id)
);
CREATE TABLE IF NOT EXISTS tickets (
    token TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id),
    purpose TEXT NOT NULL CHECK(purpose IN ('normal','evaluation','reference')),
    state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','ready','revoked')),
    expires INTEGER NOT NULL, target_type TEXT NOT NULL, target_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ticket_event ON tickets(event_id);
CREATE TABLE IF NOT EXISTS photos (
    token TEXT REFERENCES tickets(token) ON DELETE CASCADE,
    position INTEGER NOT NULL, jpeg BLOB NOT NULL, PRIMARY KEY(token, position)
);
CREATE TABLE IF NOT EXISTS comments (
    token TEXT PRIMARY KEY REFERENCES tickets(token) ON DELETE CASCADE,
    service TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT NOT NULL,
    purpose TEXT NOT NULL, state TEXT NOT NULL, body TEXT,
    lease INTEGER NOT NULL DEFAULT 0, claim TEXT
);
CREATE TABLE IF NOT EXISTS integrations (
    digest TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id)
);
"""


@contextmanager
def database(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        with db:
            yield db
    finally:
        db.close()


def now():
    return int(time.time())


def active(ticket):
    return ticket["state"] != "revoked" and ticket["expires"] > now()


def issue(db, event, purpose, days, target_type="photo_set", target_id=None):
    token = secrets.token_urlsafe(32)
    db.execute(
        """INSERT INTO tickets(token,event_id,purpose,expires,target_type,target_id)
           VALUES(?,?,?,?,?,?)""",
        (token, event, purpose, now() + days * DAY, target_type, target_id or token),
    )
    return token


def register(db, token, photos, queue):
    # The state transition and every photo (plus the queue entry) commit together.
    updated = db.execute(
        "UPDATE tickets SET state='ready' WHERE token=? AND state='pending' AND expires>?",
        (token, now()),
    )
    if not updated.rowcount:
        return False
    db.executemany(
        "INSERT INTO photos VALUES(?,?,?)",
        ((token, position, photo) for position, photo in enumerate(photos, 1)),
    )
    db.execute(
        """INSERT INTO comments(token,service,target_type,target_id,purpose,state)
           SELECT t.token,e.service,t.target_type,t.target_id,'shooting_feedback',?
           FROM tickets t JOIN events e ON e.id=t.event_id
           WHERE t.token=? AND t.purpose='evaluation'""",
        ("pending" if queue else "disabled", token),
    )
    return True


def prepare_photo(upload):
    data = upload.stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError("写真は1枚20 MiBまでです。")
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "HEIF"]) as photo:
            if photo.width * photo.height > 50_000_000:
                raise ValueError("写真は5,000万画素までです。")
            oriented = ImageOps.exif_transpose(photo)
            oriented.thumbnail((2500, 2500))
            if "A" in oriented.getbands() or "transparency" in oriented.info:
                rgba = oriented.convert("RGBA")
                rgb = Image.new("RGB", rgba.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = oriented.convert("RGB")
            output = BytesIO()
            rgb.save(output, "JPEG", quality=90)
            return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("JPEG・PNG・HEICの写真を選び直してください。") from error
