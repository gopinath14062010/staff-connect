"""Tests for the shared hosted web server API."""

import copy
import json
import os
import sys
import tempfile
import types
import unittest

from fastapi.testclient import TestClient

from staff_connect.core import DEMO_ADMIN_CODE, make_task, verify_code
import server


class HostedServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_store = server.store
        server.store = server.SharedDB(os.path.join(self.tmp.name, "hosted_db.json"))
        self.client = TestClient(server.app)

    def tearDown(self):
        server.store = self.old_store
        self.tmp.cleanup()

    def act(self, op, path, value=None, uid="usr_admin", code=None):
        payload = {"op": op, "path": path, "uid": uid}
        if value is not None:
            payload["value"] = value
        if code is not None:
            payload["code"] = code
        return self.client.post("/api/action", json=payload)

    def test_static_and_config(self):
        self.assertIn("Staff Connect", self.client.get("/").text)
        cfg_js = self.client.get("/config.js").text
        self.assertIn('"mode": "hosted"', cfg_js)
        self.assertNotIn(DEMO_ADMIN_CODE, cfg_js)
        self.assertTrue(self.client.get("/api/health").json()["ok"])
        self.assertGreaterEqual(len(self.client.get("/api/state").json()["tasks"]), 4)

    def test_admin_code_claim(self):
        r = self.act("claim_admin", "", uid="usr_math", code="WRONG")
        self.assertEqual(r.status_code, 403)
        r = self.act("claim_admin", "", uid="usr_math", code=DEMO_ADMIN_CODE)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["db"]["adminUids"]["usr_math"])

    def test_permissions(self):
        r = self.act("put", "departments/dept_new", {"name": "Arts"}, uid="usr_math")
        self.assertEqual(r.status_code, 403)
        r = self.act("put", "departments/dept_new", {"name": "Arts"}, uid="usr_admin")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["db"]["departments"]["dept_new"]["name"], "Arts")

    def test_dispatch_workflow(self):
        task = make_task("Bring attendance register", "usr_admin", "You (Admin)", "usr_peon1", "Ravi (Peon)")
        r = self.act("put", f"tasks/{task['id']}", task, uid="usr_admin")
        self.assertEqual(r.status_code, 200)
        r = self.act("patch", f"tasks/{task['id']}", {"status": "accepted"}, uid="usr_peon2")
        self.assertEqual(r.status_code, 403)
        r = self.act("patch", f"tasks/{task['id']}", {"status": "accepted"}, uid="usr_peon1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["db"]["tasks"][task["id"]]["status"], "accepted")
        r = self.act("patch", f"tasks/{task['id']}", {"status": "done"}, uid="usr_coord")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["db"]["tasks"][task["id"]]["status"], "done")

    def test_teacher_cannot_create_task(self):
        task = make_task("Test", "usr_math", "Ms. Rivera")
        r = self.act("put", f"tasks/{task['id']}", task, uid="usr_math")
        self.assertEqual(r.status_code, 403)
        r = self.act("put", f"tasks/{task['id']}", task, uid="usr_office")
        self.assertEqual(r.status_code, 200)

    def test_messages_and_dm(self):
        msg = {"id": "m1", "text": "Hi all", "senderId": "usr_math", "senderName": "Ms. Rivera", "createdAt": "2026-01-01T00:00:00+00:00", "pinned": False}
        self.assertEqual(self.act("put", "messages/ch_general/m1", msg, uid="usr_math").status_code, 200)
        self.assertEqual(self.act("del", "messages/ch_general/m1", uid="usr_math").status_code, 403)
        self.assertEqual(self.act("del", "messages/ch_general/m1", uid="usr_admin").status_code, 200)
        self.assertNotIn("m1", self.client.get("/api/state").json()["messages"]["ch_general"])


class FakePostgresTests(unittest.TestCase):
    """Verify PostgresDB state logic with an in-memory fake psycopg connection."""

    def test_postgres_store_seed_update_and_admin_code(self):
        rows = {}

        class Cursor:
            def __init__(self, conn):
                self.conn = conn
                self.result = None

            def execute(self, sql, params=None):
                sql_u = sql.upper()
                if "CREATE TABLE" in sql_u:
                    self.result = None
                elif "FOR UPDATE" in sql_u or "SELECT DATA" in sql_u:
                    self.result = (json.dumps(rows.get(1)),) if 1 in rows else None
                elif "INSERT INTO" in sql_u:
                    rows[1] = json.loads(params[0])
                elif "UPDATE" in sql_u:
                    rows[1] = json.loads(params[0])
                return self

            def fetchone(self):
                return self.result

        class Conn:
            def execute(self, sql, params=None):
                return Cursor(self).execute(sql, params)

            def commit(self):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        fake = types.ModuleType("psycopg")
        fake.connect = lambda dsn: Conn()
        old = sys.modules.get("psycopg")
        sys.modules["psycopg"] = fake
        try:
            store = server.PostgresDB("postgresql://fake/db")
            snap = store.snapshot()
            self.assertEqual(snap["version"], 2)
            self.assertGreaterEqual(len(snap["tasks"]), 4)
            result, after = store.update(lambda db: db["tasks"].popitem())
            self.assertLess(len(after["tasks"]), len(snap["tasks"]))
            self.assertEqual(store.snapshot()["tasks"], after["tasks"])
            store.set_admin_code("NEWSECRET")
            self.assertTrue(verify_code("NEWSECRET", store.snapshot()["settings"]["adminCode"]))
        finally:
            if old is None:
                sys.modules.pop("psycopg", None)
            else:
                sys.modules["psycopg"] = old


if __name__ == "__main__":
    unittest.main()
