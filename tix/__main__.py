"""Event provisioning and worker commands for QLCLE operators."""
import hashlib
import os
import secrets
import time

import click
from werkzeug.security import generate_password_hash

from . import core, create_app
from .ai import openai_feedback, run_one


@click.group()
@click.pass_context
def cli(ctx):
    ctx.obj = create_app().config["DATABASE"]


@cli.command("group")
@click.argument("group_id")
@click.argument("name")
@click.pass_obj
def add_group(path, group_id, name):
    with core.database(path) as db:
        db.execute("INSERT INTO groups VALUES(?,?)", (group_id, name))


@cli.command("event")
@click.argument("event_id")
@click.argument("group_id")
@click.argument("name")
@click.option("--service", default="smacheki")
@click.pass_obj
def add_event(path, event_id, group_id, name, service):
    with core.database(path) as db:
        db.execute("INSERT INTO events VALUES(?,?,?,?)", (event_id, group_id, service, name))


@cli.command("staff")
@click.argument("staff_id")
@click.password_option()
@click.pass_obj
def add_staff(path, staff_id, password):
    if not 14 <= len(password) <= 256:
        raise click.BadParameter("Use 14–256 characters", param_hint="password")
    with core.database(path) as db:
        db.execute("INSERT INTO staff VALUES(?,?)", (staff_id, generate_password_hash(password)))


@cli.command("assign")
@click.argument("event_id")
@click.argument("staff_id")
@click.option("--remove", is_flag=True)
@click.pass_obj
def assign(path, event_id, staff_id, remove):
    with core.database(path) as db:
        if remove:
            db.execute("DELETE FROM assignments WHERE event_id=? AND staff_id=?", (event_id, staff_id))
        else:
            db.execute("INSERT OR IGNORE INTO assignments VALUES(?,?)", (event_id, staff_id))


@cli.command("integration-key")
@click.argument("event_id")
@click.pass_obj
def integration_key(path, event_id):
    key = secrets.token_urlsafe(32)
    with core.database(path) as db:
        db.execute("INSERT INTO integrations VALUES(?,?)", (hashlib.sha256(key.encode()).hexdigest(), event_id))
    click.echo(key)


@cli.command()
@click.pass_obj
def purge(path):
    with core.database(path) as db:
        for table in ("photos", "comments"):
            db.execute(
                f"DELETE FROM {table} WHERE token IN (SELECT token FROM tickets WHERE expires<=?)",
                (core.now(),),
            )


@cli.command()
@click.option("--once", is_flag=True)
@click.pass_obj
def worker(path, once):
    key, model = os.environ.get("OPENAI_API_KEY"), os.environ.get("TIX_AI_MODEL")
    if os.environ.get("TIX_AI_ENABLED") != "1" or not key or not model:
        raise click.ClickException("Set TIX_AI_ENABLED=1, OPENAI_API_KEY and TIX_AI_MODEL")

    def generate(photos):
        return openai_feedback(key, model, photos)

    while True:
        processed = run_one(path, generate)
        if once:
            return
        if not processed:
            time.sleep(2)


if __name__ == "__main__":
    cli()
