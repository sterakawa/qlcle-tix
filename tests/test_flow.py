from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from PIL import Image
from werkzeug.security import generate_password_hash

from tix import core, create_app
from tix.ai import run_one


def picture(color="red", format="JPEG"):
    data = BytesIO()
    Image.new("RGB", (32, 24), color).save(data, format)
    data.seek(0)
    return data


def csrf(response):
    return re.search(rb'name="csrf" value="([^"]+)"', response.data).group(1).decode()


class Flow(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name) / "test.sqlite3")
        self.app = create_app({"TESTING": True, "SECRET_KEY": "x" * 32, "DATABASE": self.path, "AI_ENABLED": True})
        with core.database(self.path) as db:
            db.execute("INSERT INTO groups VALUES('g','QLCLE')")
            db.executemany("INSERT INTO events VALUES(?,'g','smacheki',?)", [("e", "Test"), ("other", "Other")])
            hashed = generate_password_hash("test-password-only")
            db.executemany("INSERT INTO staff VALUES(?,?)", [(staff, hashed) for staff in ("owner", "other")])
            db.executemany("INSERT INTO assignments VALUES(?,?)", [("e", "owner"), ("other", "other")])
        self.staff = self.login("owner")
        self.outsider = self.login("other")
        self.guest = self.app.test_client()

    def login(self, name):
        client = self.app.test_client()
        result = client.post("/login", data={
            "staff": name, "password": "test-password-only", "csrf": csrf(client.get("/login")),
        })
        self.assertEqual(result.status_code, 303)
        return client

    def issue(self, purpose):
        response = self.staff.post("/events/e/tickets", data={
            "purpose": purpose, "csrf": csrf(self.staff.get("/")),
        })
        self.assertEqual(response.status_code, 303)
        return response.location.removesuffix("/card")

    def submit(self, client, path, files, form_path="/login"):
        return client.post(path, data={"csrf": csrf(client.get(form_path)), "photos": files})

    def test_normal_two_sessions_and_retry(self):
        path = self.issue("normal")
        card = self.staff.get(path + "/card")
        self.assertIn(("http://localhost:5000" + path).encode(), card.data)
        self.assertEqual(self.staff.get(path + "/qr.png").mimetype, "image/png")
        guest_form = self.guest.get(path)
        self.assertIn("写真を登録".encode(), guest_form.data)
        self.assertNotIn("スタッフログイン".encode(), guest_form.data)
        self.assertEqual(self.guest.post(path, data={"photos": [(picture(), "shot.jpg")]}).status_code, 403)
        invalid = self.submit(
            self.guest, path, [(picture(), "valid.jpg"), (BytesIO(b"bad"), "bad.jpg")], form_path=path,
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("写真を登録".encode(), self.guest.get(path).data)
        result = self.submit(
            self.guest, path, [(picture(), "1.jpg"), (picture("green", "HEIF"), "2.heic")], form_path=path,
        )
        self.assertEqual(result.status_code, 303)
        self.assertEqual(result.location, path)
        receiver = self.app.test_client()
        self.assertIn((path + "/photo/2").encode(), receiver.get(path).data)
        photo = receiver.get(path + "/photo/1")
        self.assertEqual(photo.mimetype, "image/jpeg")
        self.assertEqual(photo.headers["Cache-Control"], "private, no-store")
        self.assertEqual(self.guest.get(path + "/photo/2").status_code, 200)
        self.assertEqual(self.submit(self.staff, path, [(picture("blue"), "replacement.jpg")]).status_code, 303)
        self.assertEqual(photo.data, self.guest.get(path + "/photo/1").data)

    def test_concurrent_registration(self):
        path = self.issue("normal")
        clients = [self.app.test_client(), self.app.test_client()]
        barrier = threading.Barrier(2, timeout=5)
        prepare = core.prepare_photo

        def wait_then_prepare(upload):
            barrier.wait()
            return prepare(upload)

        def send(client, color):
            return self.submit(client, path, [(picture(color), "shot.jpg")], form_path=path).status_code

        with patch("tix.core.prepare_photo", side_effect=wait_then_prepare):
            with ThreadPoolExecutor(2) as executor:
                first = executor.submit(send, clients[0], "red")
                second = executor.submit(send, clients[1], "blue")
                self.assertEqual((first.result(), second.result()), (303, 303))
        self.assertEqual(self.guest.get(path + "/photo/1").status_code, 200)
        self.assertEqual(self.guest.get(path + "/photo/2").status_code, 404)

    def test_evaluation_authorization_and_async_success_failure(self):
        for successful in (True, False):
            with self.subTest(successful=successful):
                path = self.issue("evaluation")
                self.assertIn("配布不可".encode(), self.staff.get(path + "/card").data)
                for client in (self.guest, self.outsider):
                    self.assertEqual(self.submit(client, path, [(picture(), "shot.jpg")]).status_code, 403)
                self.assertEqual(self.submit(self.staff, path, [(picture(), "shot.jpg")]).status_code, 303)
                self.assertIn("生成しています".encode(), self.staff.get(path).data)
                for client in (self.guest, self.outsider):
                    self.assertNotIn(b"/photo/1", client.get(path).data)
                    self.assertEqual(client.get(path + "/photo/1").status_code, 403)
                    self.assertEqual(client.get(path + "/comment").status_code, 403)

                def generate(photos):
                    self.assertEqual(len(photos), 1)
                    self.assertEqual(self.staff.get(path + "/photo/1").status_code, 200)
                    self.assertEqual(self.staff.get(path + "/comment").json["state"], "running")
                    if not successful:
                        raise TimeoutError
                    return "半歩近づいてみましょう。"

                self.assertTrue(run_one(self.path, generate))
                result = self.staff.get(path + "/comment").json
                self.assertEqual(result["state"], "ready" if successful else "failed")
                self.assertEqual(self.staff.get(path + "/photo/1").status_code, 200)
                if successful:
                    self.assertIn(result["body"].encode(), self.staff.get(path).data)

    def test_revocation_and_expiry(self):
        for purpose in ("normal", "evaluation"):
            for revoke in (True, False):
                path = self.issue(purpose)
                self.submit(self.staff, path, [(picture(), "shot.jpg")])
                if revoke:
                    self.assertEqual(self.staff.post(path + "/revoke", data={"csrf": csrf(self.staff.get("/"))}).status_code, 303)
                else:
                    with core.database(self.path) as db:
                        db.execute("UPDATE tickets SET expires=? WHERE token=?", (core.now(), path.split("/")[-1]))
                for suffix in ("", "/photo/1", "/comment"):
                    self.assertEqual(self.staff.get(path + suffix).status_code, 410)
                self.assertEqual(self.submit(self.staff, path, [(picture(), "shot.jpg")]).status_code, 410)

    def test_csrf_and_integration_event_boundary(self):
        self.assertEqual(self.staff.post("/events/e/tickets", data={"purpose": "normal"}).status_code, 403)
        with core.database(self.path) as db:
            db.executemany("INSERT INTO integrations VALUES(?,?)", [
                (hashlib.sha256(key.encode()).hexdigest(), event)
                for key, event in [("key-e", "e"), ("key-other", "other")]
            ])
        result = self.guest.post("/api/v1/tickets", json={"target_type": "bingo_card", "target_id": "1"},
                                 headers={"Authorization": "Bearer key-e"})
        self.assertEqual(result.status_code, 201)
        path = "/api/v1/tickets/" + result.json["token"]
        self.assertEqual(self.guest.get(path).status_code, 401)
        self.assertEqual(self.guest.get(path, headers={"Authorization": "Bearer key-other"}).status_code, 404)
        self.assertEqual(self.guest.get(path, headers={"Authorization": "Bearer key-e"}).json["target_id"], "1")
