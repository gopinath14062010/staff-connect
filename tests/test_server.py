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
        r = self.client.post("/api/login", json={
            "profile": "office", "username": "admin", "password": DEMO_ADMIN_CODE,
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.tokens = {"usr_admin": r.json()["token"]}

    def tearDown(self):
        server.store = self.old_store
        self.tmp.cleanup()

    def auth_for(self, uid="usr_admin"):
        if uid not in self.tokens:
            username, password = server.DEFAULT_CREDENTIALS[uid]
            db = server.store.snapshot()
            profile = next(p["id"] for p in server.PROFILES
                           if server.profile_matches(db, db["users"][uid], p["id"]))
            r = self.client.post("/api/login", json={
                "profile": profile, "username": username, "password": password})
            self.assertEqual(r.status_code, 200, r.text)
            self.tokens[uid] = r.json()["token"]
        return {"Authorization": "Bearer " + self.tokens[uid]}

    def act(self, op, path, value=None, uid="usr_admin", code=None):
        payload = {"op": op, "path": path, "uid": uid}
        if value is not None:
            payload["value"] = value
        if code is not None:
            payload["code"] = code
        return self.client.post("/api/action", json=payload, headers=self.auth_for(uid))

    def test_static_and_config(self):
        self.assertIn("Staff Connect", self.client.get("/").text)
        cfg_js = self.client.get("/config.js").text
        self.assertIn('"mode": "hosted"', cfg_js)
        self.assertNotIn(DEMO_ADMIN_CODE, cfg_js)
        self.assertTrue(self.client.get("/api/health").json()["ok"])
        self.assertGreaterEqual(len(self.client.get("/api/state", headers=self.auth_for()).json()["tasks"]), 4)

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
        self.assertNotIn("m1", self.client.get("/api/state", headers=self.auth_for()).json()["messages"]["ch_general"])

    def test_login_profiles_and_token_required(self):
        self.assertEqual(self.client.get("/api/state").status_code, 401)
        self.assertEqual(self.client.post("/api/action", json={"op": "put", "path": "settings/schoolName"}).status_code, 401)
        profiles = self.client.get("/api/profiles").json()["profiles"]
        self.assertEqual([p["id"] for p in profiles],
                         ["front_desk", "office", "teacher", "non_teaching", "transport", "security"])

        good = self.client.post("/api/login", json={
            "profile": "security", "username": "security", "password": "security123"})
        self.assertEqual(good.status_code, 200, good.text)
        self.assertEqual(good.json()["uid"], "usr_gate")
        self.assertNotIn("credentials", good.json()["db"])
        self.assertNotIn("adminCode", good.json()["db"]["settings"])
        gate_auth = {"Authorization": "Bearer " + good.json()["token"]}

        wrong_profile = self.client.post("/api/login", json={
            "profile": "teacher", "username": "security", "password": "security123"})
        self.assertEqual(wrong_profile.status_code, 403)
        wrong_pwd = self.client.post("/api/login", json={
            "profile": "security", "username": "security", "password": "nope"})
        self.assertEqual(wrong_pwd.status_code, 401)
        bad_admin = self.client.post("/api/login", json={
            "profile": "office", "username": "admin", "password": "nope"})
        self.assertEqual(bad_admin.status_code, 401)

    def test_admin_assigns_staff_credentials(self):
        r = self.act("put", "credentials/usr_gate",
                     {"username": "gatechief", "password": "newpass99"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("credentials", r.json()["db"])
        self.assertEqual(r.json()["db"]["users"]["usr_gate"]["username"], "gatechief")

        old = self.client.post("/api/login", json={
            "profile": "security", "username": "security", "password": "security123"})
        self.assertEqual(old.status_code, 401)
        new = self.client.post("/api/login", json={
            "profile": "security", "username": "gatechief", "password": "newpass99"})
        self.assertEqual(new.status_code, 200)
        self.assertEqual(new.json()["uid"], "usr_gate")

        non_admin = {"Authorization": "Bearer " + new.json()["token"]}
        forbid = self.client.post("/api/action", json={
            "op": "put", "path": "credentials/usr_gate",
            "value": {"username": "hacked", "password": "hacked"}}, headers=non_admin)
        self.assertEqual(forbid.status_code, 403)

    def test_admin_can_change_admin_code_from_app(self):
        r = self.act("set_admin_code", "", value="NEWOWNER99")
        self.assertEqual(r.status_code, 200)
        old = self.client.post("/api/login", json={
            "profile": "office", "username": "admin", "password": DEMO_ADMIN_CODE})
        self.assertEqual(old.status_code, 401)
        new = self.client.post("/api/login", json={
            "profile": "office", "username": "admin", "password": "NEWOWNER99"})
        self.assertEqual(new.status_code, 200)
        self.assertTrue(new.json()["isAdmin"])

    def test_non_teaching_profile(self):
        ok = self.client.post("/api/login", json={
            "profile": "non_teaching", "username": "support", "password": "support123"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["uid"], "usr_support")
        any_support = self.client.post("/api/login", json={
            "profile": "non_teaching", "username": "security", "password": "security123"})
        self.assertEqual(any_support.status_code, 200)
        teacher = self.client.post("/api/login", json={
            "profile": "non_teaching", "username": "teacher1", "password": "teacher123"})
        self.assertEqual(teacher.status_code, 403)

    def test_admin_manages_all_staff(self):
        # Non-admin cannot add staff.
        gate = self.client.post("/api/login", json={
            "profile": "security", "username": "security", "password": "security123"}).json()
        gate_auth = {"Authorization": "Bearer " + gate["token"]}
        self.assertEqual(self.client.post("/api/action", json={
            "op": "put", "path": "users/usr_new",
            "value": {"name": "New Clerk", "role": "non_teaching"}}, headers=gate_auth).status_code, 403)

        added = self.act("put", "users/usr_new", value={
            "name": "New Clerk", "department": "dept_office", "role": "non_teaching",
            "active": True, "username": "newclerk", "password": "clerk123"})
        self.assertEqual(added.status_code, 200, added.text)
        self.assertEqual(added.json()["db"]["users"]["usr_new"]["username"], "newclerk")
        self.assertNotIn("credentials", added.json()["db"])

        login = self.client.post("/api/login", json={
            "profile": "non_teaching", "username": "newclerk", "password": "clerk123"})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["uid"], "usr_new")

        # Edit name/role and rename login without changing the password.
        self.assertEqual(self.act("patch", "users/usr_new", value={
            "name": "Senior Clerk", "role": "front_desk"}).status_code, 200)
        renamed = self.act("put", "credentials/usr_new", value={"username": "seniorclerk"})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(self.client.post("/api/login", json={
            "profile": "front_desk", "username": "newclerk", "password": "clerk123"}).status_code, 401)
        self.assertEqual(self.client.post("/api/login", json={
            "profile": "front_desk", "username": "seniorclerk", "password": "clerk123"}).status_code, 200)

        # Grant/revoke admin and remove staff.
        self.assertEqual(self.act("put", "adminUids/usr_new", value=True).status_code, 200)
        self.assertNotIn("usr_new", self.act("del", "adminUids/usr_new").json()["db"]["adminUids"] or {})
        self.assertEqual(self.act("del", "users/usr_new").status_code, 200)
        self.assertEqual(self.client.post("/api/login", json={
            "profile": "front_desk", "username": "seniorclerk", "password": "clerk123"}).status_code, 401)

    def test_timetable_admin_assigns_staff_and_edits_time(self):
        state = self.client.get("/api/state", headers=self.auth_for()).json()
        self.assertGreaterEqual(len(state["timetable"]), 5)

        # All staff see the timetable, but only the admin can manage it.
        gate = self.client.post("/api/login", json={
            "profile": "security", "username": "security", "password": "security123"}).json()
        gate_auth = {"Authorization": "Bearer " + gate["token"]}
        self.assertGreater(len(self.client.get("/api/state", headers=gate_auth).json()["timetable"]), 0)
        self.assertEqual(self.client.post("/api/action", json={
            "op": "put", "path": "timetable/tt_new",
            "value": {"day": "Monday", "start": "08:00", "end": "09:00",
                      "subject": "Maths", "teacherId": "usr_math"}}, headers=gate_auth).status_code, 403)

        teacher = self.client.post("/api/login", json={
            "profile": "teacher", "username": "teacher1", "password": "teacher123"}).json()
        teach_auth = {"Authorization": "Bearer " + teacher["token"]}
        self.assertEqual(self.client.post("/api/action", json={
            "op": "put", "path": "timetable/tt_own",
            "value": {"day": "Monday", "start": "11:15", "end": "12:00",
                      "subject": "Algebra", "class": "Grade 7 A", "teacherId": "usr_math"}},
            headers=teach_auth).status_code, 403)
        self.assertEqual(self.client.post("/api/action", json={
            "op": "del", "path": "timetable/tt_own"}, headers=teach_auth).status_code, 403)

        # Admin assigns a period to a specific staff member and edits day & time.
        admin_add = self.act("put", "timetable/tt_own", value={
            "day": "Tuesday", "start": "11:15", "end": "12:00",
            "subject": "Geometry", "teacherId": "usr_math"})
        self.assertEqual(admin_add.status_code, 200, admin_add.text)
        self.assertEqual(admin_add.json()["db"]["timetable"]["tt_own"]["teacherId"], "usr_math")
        time_edit = self.act("put", "timetable/tt_own", value={
            "day": "Thursday", "start": "13:30", "end": "14:15",
            "subject": "Geometry", "teacherId": "usr_sci"})
        self.assertEqual(time_edit.status_code, 200, time_edit.text)
        row = time_edit.json()["db"]["timetable"]["tt_own"]
        self.assertEqual((row["day"], row["start"], row["end"], row["teacherId"]),
                         ("Thursday", "13:30", "14:15", "usr_sci"))

        # Invalid times and unknown staff are rejected.
        self.assertEqual(self.act("put", "timetable/tt_own", value={
            "day": "Monday", "start": "12:00", "end": "11:00",
            "subject": "Geometry", "teacherId": "usr_sci"}).status_code, 400)
        self.assertEqual(self.act("put", "timetable/tt_own", value={
            "day": "Monday", "start": "08:30", "end": "09:15",
            "subject": "Geometry", "teacherId": "usr_missing"}).status_code, 404)
        self.assertEqual(self.act("del", "timetable/tt_own").status_code, 200)

    def test_timetable_grid_settings_admin_only(self):
        state = self.client.get("/api/state", headers=self.auth_for()).json()
        grid = state["settings"]["timetableGrid"]
        self.assertGreaterEqual(len(grid["classes"]), 3)
        self.assertGreaterEqual(len(grid["slots"]), 5)

        update = self.act("put", "settings/timetableGrid", value={
            "classes": ["Grade 9 A", "Grade 10 A", "Grade 11 A"],
            "slots": [{"start": "08:30", "end": "09:15"}, {"start": "09:30", "end": "10:15"}],
        })
        self.assertEqual(update.status_code, 200, update.text)
        saved = update.json()["db"]["settings"]["timetableGrid"]
        self.assertEqual(saved["classes"], ["Grade 9 A", "Grade 10 A", "Grade 11 A"])
        self.assertEqual(len(saved["slots"]), 2)

        self.assertEqual(self.act("put", "settings/timetableGrid", value={
            "classes": ["Grade 9 A"], "slots": [{"start": "11:00", "end": "10:00"}],
        }).status_code, 400)

        # Non-admin staff can read the grid but cannot change it
        teacher = self.client.post("/api/login", json={
            "profile": "teacher", "username": "teacher1", "password": "teacher123"}).json()
        auth = {"Authorization": "Bearer " + teacher["token"]}
        self.assertEqual(self.client.get("/api/state", headers=auth).json()["settings"]["timetableGrid"], saved)
        self.assertEqual(self.client.post("/api/action", json={
            "op": "put", "path": "settings/timetableGrid",
            "value": {"classes": ["X"], "slots": []}}, headers=auth).status_code, 403)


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
