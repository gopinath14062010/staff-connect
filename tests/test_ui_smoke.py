"""Headless PyQt6 smoke test for the desktop UI."""

import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402
from staff_connect.app import AdminPanel, LoginDialog, MainWindow, SettingsDialog  # noqa: E402
from staff_connect.core import load_config  # noqa: E402
from staff_connect.storage import LocalBackend  # noqa: E402


class UiSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def test_main_window_renders_and_sends(self):
        from PyQt6.QtCore import QThreadPool
        with tempfile.TemporaryDirectory() as tmp:
            backend = LocalBackend(os.path.join(tmp, "db.json"))
            config = load_config()
            window = MainWindow(config, backend, None, {"mode": "demo"})
            try:
                window._on_snapshot(backend.fetch_all())
                self.assertTrue(window.is_admin)
                self.assertGreater(window.channel_list.count(), 5)
                self.assertGreater(window.dm_list.count(), 0)
                window._on_channel_clicked(window.channel_list.item(0))
                before = len(backend.fetch_all()["messages"].get(window.selected[1], {}))
                window.message_input.setPlainText("Test message from smoke test")
                window._send_message()
                QThreadPool.globalInstance().waitForDone(5000)
                after = len(backend.fetch_all()["messages"].get(window.selected[1], {}))
                self.assertEqual(after, before + 1)

                # Switching to a non-admin teacher restricts visible channels
                window._switch_demo_user("usr_math")
                window._on_snapshot(backend.fetch_all())
                self.assertFalse(window.is_admin)
                self.assertFalse(window.unlock_btn.isHidden())
                self.assertTrue(window.admin_btn.isHidden())
                for i in range(window.channel_list.count()):
                    name = window.channel_list.item(i).text()
                    self.assertNotIn("Science", name)
                    self.assertNotIn("Administration", name)
                window._switch_demo_user("usr_admin")
                window._on_snapshot(backend.fetch_all())

                panel = AdminPanel(backend, backend.fetch_all(), "usr_admin")
                self.assertGreaterEqual(panel.staff_table.rowCount(), 10)
                self.assertEqual(panel.staff_table.columnCount(), 6)
                self.assertGreaterEqual(panel.dept_list.count(), 5)
                self.assertGreaterEqual(panel.channel_table.rowCount(), 7)
                settings = SettingsDialog(config)
                self.assertEqual(settings.mode.currentData(), config.get("mode", "hosted"))

                # Dispatch board is present and role-aware
                window._switch_view("dispatch")
                self.assertEqual(window.views.currentIndex(), 1)
                self.assertGreater(window.dispatch_view.cards_lay.count(), 1)
                # Timetable and Staff tabs work on the desktop app too
                window._switch_view("timetable")
                self.assertEqual(window.views.currentIndex(), 2)
                self.assertGreater(len(window.timetable_view._visible()), 0)
                self.assertGreater(window.timetable_view.table.rowCount(), 3)
                self.assertGreater(window.timetable_view.table.columnCount(), 5)
                window._switch_view("staff")
                self.assertEqual(window.views.currentIndex(), 3)
                self.assertFalse(window.nav_staff.isHidden())
                self.assertGreater(len(window.staff_view._visible()), 0)
                window._switch_demo_user("usr_peon1")
                window._on_snapshot(backend.fetch_all())
                self.assertEqual(window.job_role, "peon")
                self.assertTrue(window.dispatch_view._visible_tasks())
                self.assertTrue(window.nav_staff.isHidden())
                self.assertTrue(window.timetable_view.add_btn.isHidden())
                window._switch_demo_user("usr_math")
                window._on_snapshot(backend.fetch_all())
                self.assertTrue(window.timetable_view.add_btn.isHidden())
                self.assertTrue(window.timetable_view.add_class_btn.isHidden())
                self.assertTrue(window.timetable_view.add_slot_btn.isHidden())
                self.assertFalse(window.timetable_view.mine_check.isHidden())
                self.assertFalse(window.timetable_view.mine_check.isChecked())
                window._switch_demo_user("usr_admin")
                window._on_snapshot(backend.fetch_all())
                self.assertFalse(window.timetable_view.add_btn.isHidden())
                self.assertFalse(window.timetable_view.add_class_btn.isHidden())
                self.assertFalse(window.timetable_view.add_slot_btn.isHidden())
                self.assertFalse(window.timetable_view.staff_combo.isHidden())
                self.assertTrue(window.timetable_view.mine_check.isHidden())
            finally:
                window.poller.stop()
                window.close()

    def test_login_dialog_constructs_with_key(self):
        from staff_connect.storage import FirebaseAuth
        dlg = LoginDialog(load_config(), FirebaseAuth("fake-key"))
        dlg.set_departments({"dept_x": {"name": "Physics"}})
        self.assertEqual(dlg.up_department.count(), 2)


if __name__ == "__main__":
    unittest.main()
