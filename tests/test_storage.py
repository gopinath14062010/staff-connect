"""Unit tests for the offline demo backend and shared helpers."""

import os
import tempfile
import unittest

from staff_connect.core import (
    DEMO_ADMIN_CODE, ROLES, TASK_STATUSES, can_assign_task, can_change_status,
    can_create_task, demo_seed, empty_db, hash_code, make_task,
    starter_structure, verify_code,
)
from staff_connect.storage import LocalBackend


class CoreTests(unittest.TestCase):
    def test_code_hash_and_verify(self):
        meta = hash_code("Secret99")
        self.assertTrue(verify_code("Secret99", meta))
        self.assertFalse(verify_code("secret99", meta))
        self.assertFalse(verify_code("Secret99", None))
        self.assertNotEqual(meta["hash"], hash_code("Secret99")["hash"])

    def test_demo_seed_shape(self):
        db = demo_seed()
        self.assertEqual(db["settings"]["adminCode"]["hash"], hash_code(DEMO_ADMIN_CODE, db["settings"]["adminCode"]["salt"])["hash"])
        self.assertIn("usr_admin", db["adminUids"])
        self.assertGreater(len(db["departments"]), 3)
        self.assertGreater(len(db["channels"]), 5)
        self.assertTrue(any(c["type"] == "announcement" for c in db["channels"].values()))
        self.assertIn("dm_1", db["dms"])
        self.assertGreater(len(db["dmMessages"]["dm_1"]), 0)

    def test_starter_structure(self):
        depts, channels = starter_structure()
        self.assertTrue(depts and channels)
        self.assertTrue(all(c["department"] == "all" or c["department"] in depts for c in channels.values()))


class LocalBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "db.json")
        self.backend = LocalBackend(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_persistence(self):
        self.backend.post_message("ch_general", {
            "id": "msg_test", "text": "Hello", "senderId": "usr_admin",
            "senderName": "You (Admin)", "createdAt": "2026-01-01T00:00:00+00:00", "pinned": False,
        })
        other = LocalBackend(self.path)
        self.assertEqual(other.fetch_all()["messages"]["ch_general"]["msg_test"]["text"], "Hello")

    def test_admin_code_flow(self):
        self.assertEqual(self.backend.active_uid, "usr_admin")
        self.backend.active_uid = "usr_math"
        self.assertFalse(self.backend.is_admin("usr_math"))
        self.assertFalse(self.backend.claim_admin("wrong", "usr_math"))
        self.assertTrue(self.backend.claim_admin(DEMO_ADMIN_CODE, "usr_math"))
        self.assertTrue(self.backend.is_admin("usr_math"))

    def test_dm_dedup(self):
        first = self.backend.ensure_dm("usr_admin", "usr_sci")
        second = self.backend.ensure_dm("usr_sci", "usr_admin")
        self.assertEqual(first, second)

    def test_delete_department_cleans_channels_and_users(self):
        self.backend.delete_department("dept_math")
        db = self.backend.fetch_all()
        self.assertNotIn("dept_math", db["departments"])
        self.assertNotIn("ch_math", db["channels"])
        self.assertEqual(db["users"]["usr_math"]["department"], "")

    def test_channel_and_message_crud(self):
        self.backend.save_channel("ch_custom", {"name": "Custom", "department": "all", "type": "discussion"})
        self.assertIn("ch_custom", self.backend.fetch_all()["channels"])
        self.backend.update_message("ch_general", "msg_x", {"pinned": True})  # no-op
        self.backend.post_message("ch_custom", {"id": "m1", "text": "Hi"})
        self.backend.update_message("ch_custom", "m1", {"pinned": True})
        self.assertTrue(self.backend.fetch_all()["messages"]["ch_custom"]["m1"]["pinned"])
        self.backend.delete_message("ch_custom", "m1")
        self.assertNotIn("m1", self.backend.fetch_all()["messages"]["ch_custom"])
        self.backend.delete_channel("ch_custom")
        self.assertNotIn("ch_custom", self.backend.fetch_all()["channels"])

    def test_reset_demo(self):
        self.backend.delete_department("dept_math")
        self.backend.reset_demo()
        self.assertIn("dept_math", self.backend.fetch_all()["departments"])

    def test_dispatch_tasks_and_permissions(self):
        db = self.backend.fetch_all()
        self.assertGreaterEqual(len(db["tasks"]), 4)
        self.assertEqual(db["users"]["usr_peon1"]["role"], "peon")
        self.assertEqual(db["users"]["usr_gate"]["role"], "gate")
        self.assertTrue(can_create_task("front_desk"))
        self.assertTrue(can_create_task("coordinator"))
        self.assertFalse(can_create_task("teacher"))
        self.assertFalse(can_create_task("peon"))
        self.assertTrue(can_assign_task("coordinator"))
        self.assertFalse(can_assign_task("teacher"))

        task = make_task("Call student", "usr_admin", "Admin", "usr_peon1", "Ravi (Peon)")
        self.backend.save_task(task["id"], task)
        self.assertIn(task["id"], self.backend.fetch_all()["tasks"])
        self.assertTrue(can_change_status(task, "usr_peon1", "peon"))
        self.assertFalse(can_change_status(task, "usr_peon2", "peon"))
        self.assertFalse(can_change_status(task, "usr_math", "teacher"))
        self.assertTrue(can_change_status(task, "usr_math", "teacher", is_admin=True))
        self.backend.save_task(task["id"], {"status": "accepted"})
        self.assertEqual(self.backend.fetch_all()["tasks"][task["id"]]["status"], "accepted")
        self.backend.delete_task(task["id"])
        self.assertNotIn(task["id"], self.backend.fetch_all()["tasks"])

    def test_delete_user_unassigns_tasks(self):
        db = self.backend.fetch_all()
        assigned = [tid for tid, t in db["tasks"].items() if t["assignedTo"] == "usr_peon1"]
        self.assertTrue(assigned)
        self.backend.delete_user("usr_peon1")
        after = self.backend.fetch_all()["tasks"]
        for tid in assigned:
            self.assertEqual(after[tid]["assignedTo"], "")
            self.assertEqual(after[tid]["status"], "unassigned")

    def test_save_user_is_admin_flag_decoupled_from_job_role(self):
        self.backend.save_user("usr_math", {"role": "teacher", "isAdmin": True})
        self.assertTrue(self.backend.is_admin("usr_math"))
        self.assertEqual(self.backend.fetch_all()["users"]["usr_math"]["role"], "teacher")
        self.backend.save_user("usr_math", {"isAdmin": False})
        self.assertFalse(self.backend.is_admin("usr_math"))
        self.assertEqual(self.backend.fetch_all()["users"]["usr_math"]["role"], "teacher")


if __name__ == "__main__":
    unittest.main()
