#!/bin/sh
# Provision the designated operator on the isolated trial instance.
set -eu
sudo docker exec -it tix-trial-web-1 python -c '
from getpass import getpass
import os

from werkzeug.security import generate_password_hash
from tix.core import database

staff = "operator01"
event = "trial"
path = os.environ["TIX_DATABASE"]
with database(path) as db:
    if not db.execute("SELECT 1 FROM events WHERE id=?", (event,)).fetchone():
        raise SystemExit("Trial event is missing.")
    existing = db.execute("SELECT 1 FROM staff WHERE id=?", (staff,)).fetchone()
print(f"{staff}: " + ("replace existing password" if existing else "create staff account"))

password = getpass("New trial staff password (14-256 characters): ")
if not 14 <= len(password) <= 256:
    raise SystemExit("Password length is outside the allowed range.")
if password != getpass("Repeat new trial staff password: "):
    raise SystemExit("Passwords did not match.")
hashed = generate_password_hash(password)

with database(path) as db:
    db.execute(
        """INSERT INTO staff VALUES(?,?)
           ON CONFLICT(id) DO UPDATE SET password=excluded.password""",
        (staff, hashed),
    )
    db.execute("INSERT OR IGNORE INTO assignments VALUES(?,?)", (event, staff))
print("Trial staff operator01 configured and assigned.")
'
