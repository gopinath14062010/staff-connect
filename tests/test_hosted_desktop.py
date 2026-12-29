"""End-to-end test of the desktop app's HostedBackend against the shared server."""

import os
import socket
import sys
import tempfile
import threading
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import uvicorn  # noqa: E402

import server  # noqa: E402
from staff_connect.storage import AuthError, HostedBackend  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class HostedDesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        server.DB_PATH = os.path.join(cls.tmp.name, "hosted_db.json")
        server.store = server.SharedDB()
        cls.port = _free_port()
        config = uvicorn.Config(server.app, host="127.0.0.1", port=cls.port, log_level="error")
        cls.uv = uvicorn.Server(config)
        cls.thread = threading.Thread(target=cls.uv.run, daemon=True)
        cls.thread.start()
        import requests
        for _ in range(60):
            try:
                requests.get(f"http://127.0.0.1:{cls.port}/config.js", timeout=0.5)
                break
            except requests.RequestException:
                import time
                time.sleep(0.05)
        cls.url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.uv.should_exit = True
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def test_hosted_backend_syncs_timetable_and_staff(self):
        cfg = {"mode": "hosted", "hostedUrl": self.url}
        admin = HostedBackend(cfg)
        data = admin.login("office", "admin", "ADMIN123")
        self.assertTrue(data["token"])
        self.assertEqual(data["uid"], "usr_admin")
        db = admin.fetch_all()
        self.assertGreater(len(db["timetable"]), 0)
        self.assertNotIn("credentials", db)
        self.assertNotIn("adminCode", db["settings"])

        period = {"id": "tt_desktop_test", "day": "Monday", "start": "10:00",
                  "end": "10:45", "subject": "Desktop Sync", "class": "Grade 8",
                  "room": "Lab 2", "teacherId": "usr_math"}
        admin.save_period(period["id"], period)
        self.assertEqual(admin.fetch_all()["timetable"][period["id"]]["subject"], "Desktop Sync")

        admin.save_user("usr_newmember", {"name": "New Member", "role": "teacher",
                                          "active": True, "department": "dept_math"})
        admin.set_credentials("usr_newmember", "newmember", "pass123")
        staff = HostedBackend(cfg)
        login = staff.login("teacher", "newmember", "pass123")
        self.assertEqual(login["uid"], "usr_newmember")
        self.assertEqual(staff.fetch_all()["timetable"][period["id"]]["subject"], "Desktop Sync")
        with self.assertRaises(AuthError):
            HostedBackend(cfg).login("teacher", "newmember", "wrongpass")

        admin.delete_period(period["id"])
        self.assertNotIn(period["id"], admin.fetch_all()["timetable"])
        admin.logout()
        staff.logout()


if __name__ == "__main__":
    unittest.main()
