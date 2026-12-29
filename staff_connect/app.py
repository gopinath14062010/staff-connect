"""Staff Connect — PyQt6 desktop app for school staff communication."""

from __future__ import annotations

import json
import os
import sys
import threading

from PyQt6.QtCore import (
    QObject, QRunnable, QThreadPool, QThread, Qt, QTimer, pyqtSignal,
)
from PyQt6.QtGui import QAction, QColor, QCursor, QFont
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
    QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QScrollArea,
    QSizePolicy, QStackedWidget, QTabWidget, QTableWidget, QTableWidgetItem,
    QTextEdit, QVBoxLayout, QWidget,
)

from .core import (
    APP_NAME, DEMO_ADMIN_CODE, DEPARTMENT_COLORS, HOSTED_URL, PROFILES, ROLES, load_config,
    now_iso, save_config, slugify, starter_structure, uid, verify_code,
)
from .dispatch import DispatchWidget
from .storage import (
    AuthError, Backend, BackendError, FirebaseAuth, HostedBackend, LocalBackend,
    make_backend,
)
from .views import StaffWidget, TimetableWidget
from .ui_style import (
    APP_QSS, align_center, dept_color, make_button, make_card, make_label,
    side_button_style,
)

SESSION_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "StaffConnect", "session.json"
)
SYNC_INTERVAL = 3.0


# ---------------------------------------------------------------------------
# Background helpers
# ---------------------------------------------------------------------------

class TaskSignals(QObject):
    finished = pyqtSignal(object)
    failed = pyqtSignal(str)


class Task(QRunnable):
    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = TaskSignals()

    def run(self):
        try:
            self.signals.finished.emit(self.fn(*self.args, **self.kwargs))
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(str(exc))


class Poller(QObject):
    snapshot = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, backend: Backend):
        super().__init__()
        self.backend = backend
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = QThread()

    def start(self) -> None:
        self.moveToThread(self._thread)
        self._thread.started.connect(self._loop)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.snapshot.emit(self.backend.fetch_all())
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(str(exc))
            self._wake.wait(SYNC_INTERVAL)
            self._wake.clear()

    def poke(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.quit()
        self._thread.wait(3000)


def load_session() -> dict:
    if os.path.exists(SESSION_PATH):
        try:
            with open(SESSION_PATH, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            pass
    return {}


def save_session(data: dict) -> None:
    os.makedirs(os.path.dirname(SESSION_PATH), exist_ok=True)
    with open(SESSION_PATH, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


def fmt_time(iso: str) -> str:
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%d %b, %I:%M %p")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------

class LoginDialog(QDialog):
    def __init__(self, config: dict, auth: FirebaseAuth, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.config = config
        self.setWindowTitle(f"{APP_NAME} — Sign in")
        self.setFixedWidth(420)
        self._build()
        self._switch_mode(False)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 24)
        root.setSpacing(14)

        title = make_label("Welcome to Staff Connect", "headerTitle")
        sub = make_label("Sign in with your school staff account.", "headerSub", word_wrap=True)
        root.addWidget(title)
        root.addWidget(sub)

        tabs = QTabWidget()
        sign_in_page = QWidget()
        sign_up_page = QWidget()
        self.tabs = tabs
        tabs.addTab(sign_in_page, "Sign in")
        tabs.addTab(sign_up_page, "New staff account")

        # Sign in form
        form_in = QFormLayout(sign_in_page)
        form_in.setVerticalSpacing(10)
        self.in_email = QLineEdit()
        self.in_email.setPlaceholderText("name@school.edu")
        self.in_password = QLineEdit()
        self.in_password.setEchoMode(QLineEdit.EchoMode.Password)
        btn_in = make_button("Sign in", accent="true")
        btn_in.clicked.connect(self._do_sign_in)
        form_in.addRow("Email", self.in_email)
        form_in.addRow("Password", self.in_password)
        form_in.addRow("", btn_in)
        self.in_password.returnPressed.connect(self._do_sign_in)

        # Sign up form
        form_up = QFormLayout(sign_up_page)
        form_up.setVerticalSpacing(10)
        self.up_name = QLineEdit()
        self.up_name.setPlaceholderText("Your full name")
        self.up_email = QLineEdit()
        self.up_email.setPlaceholderText("name@school.edu")
        self.up_password = QLineEdit()
        self.up_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.up_department = QComboBox()
        self.up_department.addItem("Unassigned", "")
        btn_up = make_button("Create account", accent="true")
        btn_up.clicked.connect(self._do_sign_up)
        form_up.addRow("Full name", self.up_name)
        form_up.addRow("Email", self.up_email)
        form_up.addRow("Password", self.up_password)
        form_up.addRow("Department", self.up_department)
        form_up.addRow("", btn_up)

        root.addWidget(tabs)
        note = make_label(
            "First time? Sign in on the admin laptop first to set the admin code and departments.",
            "headerSub", word_wrap=True
        )
        root.addWidget(note)

    def set_departments(self, departments: dict) -> None:
        current = self.up_department.currentData()
        self.up_department.clear()
        self.up_department.addItem("Unassigned", "")
        for dept_id, dept in sorted(departments.items(), key=lambda kv: kv[1].get("name", "")):
            self.up_department.addItem(dept.get("name", dept_id), dept_id)
        idx = self.up_department.findData(current)
        if idx >= 0:
            self.up_department.setCurrentIndex(idx)

    def _switch_mode(self, sign_up: bool):
        self.tabs.setCurrentIndex(1 if sign_up else 0)

    def _do_sign_in(self):
        if not self.in_email.text().strip() or not self.in_password.text():
            QMessageBox.warning(self, "Missing details", "Enter your email and password.")
            return
        QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
        try:
            self.auth.sign_in(self.in_email.text(), self.in_password.text())
            self.accept()
        except AuthError as exc:
            QMessageBox.critical(self, "Sign in failed", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _do_sign_up(self):
        if not self.up_name.text().strip() or not self.up_email.text().strip() or not self.up_password.text():
            QMessageBox.warning(self, "Missing details", "Fill in your name, email, and password.")
            return
        QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
        try:
            self.auth.sign_up(self.up_email.text(), self.up_password.text(), self.up_name.text())
            self.accept()
        except AuthError as exc:
            QMessageBox.critical(self, "Could not create account", str(exc))
        finally:
            QApplication.restoreOverrideCursor()


class HostedLoginDialog(QDialog):
    """Profile + admin-assigned username/password sign-in for the shared hosted server."""

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.config = config
        self.backend = HostedBackend(config)
        self.result_data: dict = {}
        self.setWindowTitle(f"{APP_NAME} — Sign in")
        self.setFixedWidth(420)
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 24, 26, 24)
        root.setSpacing(14)
        root.addWidget(make_label("SCHOOL STAFF PORTAL", "sideSection"))
        root.addWidget(make_label(f"{config.get('schoolName', 'School Staff')} — Staff Sign In", "headerTitle"))
        root.addWidget(make_label("Choose your staff profile, then enter the login assigned by the school administrator.",
                                 "headerSub", word_wrap=True))
        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.profile = QComboBox()
        for item in PROFILES:
            self.profile.addItem(item["label"], item["id"])
        self.username = QLineEdit()
        self.username.setPlaceholderText("Assigned by admin")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("Your password")
        form.addRow("Profile", self.profile)
        form.addRow("Username", self.username)
        form.addRow("Password", self.password)
        root.addLayout(form)
        btn = make_button("Sign in", accent="true")
        btn.clicked.connect(self._do_sign_in)
        self.password.returnPressed.connect(self._do_sign_in)
        root.addWidget(btn)
        root.addWidget(make_label(
            "Admin: choose Office & Admin, username admin, then your secret code. "
            f"Server: {self.backend.url}", "headerSub", word_wrap=True))

    def _do_sign_in(self):
        username = self.username.text().strip()
        if not username or not self.password.text():
            QMessageBox.warning(self, "Missing details", "Enter your username and password.")
            return
        QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
        try:
            self.result_data = self.backend.login(
                self.profile.currentData(), username, self.password.text())
            self.accept()
        except (AuthError, BackendError) as exc:
            QMessageBox.critical(self, "Sign in failed", str(exc))
        finally:
            QApplication.restoreOverrideCursor()


class AdminCodeDialog(QDialog):
    """Set, change, or verify the shared admin secret code."""

    def __init__(self, mode: str, parent=None, hint: str = ""):
        super().__init__(parent)
        self.mode = mode
        titles = {
            "setup": "Set your admin secret code",
            "unlock": "Unlock admin access",
            "change": "Change admin secret code",
        }
        self.setWindowTitle(titles.get(mode, "Admin code"))
        self.setFixedWidth(400)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(12)

        desc = {
            "setup": "Choose a secret code only you know. Enter it on this laptop whenever you want admin access. Do not share it with staff.",
            "unlock": "Enter the admin secret code to unlock staff management, departments, and announcements.",
            "change": "Choose a new secret code. Staff who already have admin access keep it until removed.",
        }.get(mode, "")
        root.addWidget(make_label(desc, "headerSub", word_wrap=True))
        if hint:
            root.addWidget(make_label(hint, "pill", word_wrap=True))

        form = QFormLayout()
        self.code = QLineEdit()
        self.code.setEchoMode(QLineEdit.EchoMode.Password)
        self.code.setPlaceholderText("At least 4 characters")
        form.addRow("Secret code", self.code)
        if mode != "unlock":
            self.confirm = QLineEdit()
            self.confirm.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow("Confirm code", self.confirm)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.code.setFocus()

    def _validate(self):
        code = self.code.text().strip()
        if len(code) < 4:
            QMessageBox.warning(self, "Code too short", "Use at least 4 characters.")
            return
        if self.mode != "unlock" and code != self.confirm.text().strip():
            QMessageBox.warning(self, "Codes do not match", "Please enter the same code twice.")
            return
        self.accept()

    def value(self) -> str:
        return self.code.text().strip()


class SettingsDialog(QDialog):
    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Settings & Backend")
        self.setFixedWidth(480)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(14)
        root.addWidget(make_label("Backend mode", "headerTitle"))
        root.addWidget(make_label(
            "Hosted mode shares live data with every phone and PC. Demo stores data only on this PC. "
            "Firebase is an alternative live backend.",
            "headerSub", word_wrap=True
        ))

        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItem("Hosted (live, all devices)", "hosted")
        self.mode.addItem("Demo / offline test mode", "demo")
        self.mode.addItem("Firebase (live, multi-device)", "firebase")
        idx = self.mode.findData(config.get("mode", "hosted"))
        self.mode.setCurrentIndex(max(0, idx))
        self.mode.currentIndexChanged.connect(self._toggle_firebase)
        form.addRow("Mode", self.mode)

        self.hosted_url = QLineEdit(config.get("hostedUrl", HOSTED_URL))
        form.addRow("Hosted server URL", self.hosted_url)
        fb = config.get("firebase", {})
        self.api_key = QLineEdit(fb.get("apiKey", ""))
        self.db_url = QLineEdit(fb.get("databaseURL", ""))
        self.project_id = QLineEdit(fb.get("projectId", ""))
        form.addRow("Firebase API Key", self.api_key)
        form.addRow("Realtime DB URL", self.db_url)
        form.addRow("Project ID", self.project_id)
        self.school_name = QLineEdit(config.get("schoolName", "School Staff"))
        form.addRow("School name", self.school_name)
        root.addLayout(form)
        self._toggle_firebase()

        info = make_label(
            "Get these from Firebase Console > Project settings > General, and Realtime Database > Data. "
            "Full instructions are in README.md.",
            "headerSub", word_wrap=True
        )
        root.addWidget(info)

        actions = QHBoxLayout()
        reset_btn = make_button("Reset demo data", danger="true")
        reset_btn.clicked.connect(self._reset_demo)
        actions.addWidget(reset_btn)
        actions.addStretch()
        cancel = make_button("Cancel")
        cancel.clicked.connect(self.reject)
        save = make_button("Save & restart", accent="true")
        save.clicked.connect(self._save)
        actions.addWidget(cancel)
        actions.addWidget(save)
        root.addLayout(actions)

    def _toggle_firebase(self):
        mode = self.mode.currentData()
        self.hosted_url.setEnabled(mode == "hosted")
        enabled = mode == "firebase"
        for widget in (self.api_key, self.db_url, self.project_id):
            widget.setEnabled(enabled)

    def _reset_demo(self):
        reply = QMessageBox.question(
            self, "Reset demo data",
            "This restores the original sample departments, staff, and messages. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            LocalBackend().reset_demo()
            QMessageBox.information(self, "Done", "Demo data has been reset.")

    def _save(self):
        new_cfg = {
            "mode": self.mode.currentData(),
            "hostedUrl": self.hosted_url.text().strip() or HOSTED_URL,
            "firebase": {
                "apiKey": self.api_key.text().strip(),
                "databaseURL": self.db_url.text().strip(),
                "projectId": self.project_id.text().strip(),
            },
            "schoolName": self.school_name.text().strip() or "School Staff",
        }
        if new_cfg["mode"] == "firebase":
            if not new_cfg["firebase"]["apiKey"] or not new_cfg["firebase"]["databaseURL"]:
                QMessageBox.warning(self, "Missing Firebase details", "Enter your API Key and Realtime Database URL.")
                return
        save_config(new_cfg)
        self.config = new_cfg
        self._write_web_config(new_cfg)
        self.accept()

    @staticmethod
    def _write_web_config(config: dict) -> None:
        """Keep the mobile web client's keys in sync with desktop settings."""
        web_config = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "config.js"
        )
        if not os.path.exists(os.path.dirname(web_config)):
            return
        content = (
            "// Generated by the desktop app's Settings screen.\n"
            "window.STAFF_CONNECT_CONFIG = "
            + json.dumps({
                "mode": config["mode"],
                "schoolName": config.get("schoolName", "School Staff"),
                "demoAdminCode": DEMO_ADMIN_CODE,
                "firebase": config.get("firebase", {}),
            }, indent=2)
            + ";\n"
        )
        try:
            with open(web_config, "w", encoding="utf-8") as handle:
                handle.write(content)
        except OSError:
            pass


class NewDmDialog(QDialog):
    def __init__(self, db: dict, current_uid: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New direct message")
        self.setFixedWidth(360)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.addWidget(make_label("Choose a staff member", "formLabel"))
        self.combo = QComboBox()
        for user_id, user in sorted(db.get("users", {}).items(), key=lambda kv: kv[1].get("name", "")):
            if user_id != current_uid and user.get("active", True):
                dept = db.get("departments", {}).get(user.get("department", ""), {}).get("name", "No department")
                self.combo.addItem(f"{user.get('name', user_id)} — {dept}", user_id)
        root.addWidget(self.combo)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def selected_uid(self) -> str:
        return self.combo.currentData() or ""


# ---------------------------------------------------------------------------
# Admin panel
# ---------------------------------------------------------------------------

class AdminPanel(QDialog):
    def __init__(self, backend: Backend, db: dict, current_uid: str, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.db = db
        self.current_uid = current_uid
        self.setWindowTitle(f"{APP_NAME} — Admin Panel")
        self.resize(920, 620)
        self.changed = False
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(make_label("Administration", "headerTitle"))
        head.addStretch()
        head.addWidget(make_label("Admin access unlocked", "pill"))
        root.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._staff_tab(), "Staff")
        self.tabs.addTab(self._departments_tab(), "Departments")
        self.tabs.addTab(self._channels_tab(), "Channels")
        self.tabs.addTab(self._announcements_tab(), "Announcements")
        self.tabs.addTab(self._security_tab(), "Security")
        root.addWidget(self.tabs)
        self.reload()

    # --- Staff tab ---
    def _staff_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        self.staff_table = QTableWidget(0, 6)
        self.staff_table.setHorizontalHeaderLabels(["Name", "Email", "Department", "Job role", "Admin", "Active"])
        self.staff_table.horizontalHeader().setStretchLastSection(False)
        self.staff_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.staff_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.staff_table, 1)
        bar = QHBoxLayout()
        add = make_button("Add staff member", accent="true")
        add.clicked.connect(self._add_staff)
        edit = make_button("Edit selected")
        edit.clicked.connect(self._edit_staff)
        toggle = make_button("Enable / Disable")
        toggle.clicked.connect(self._toggle_staff)
        delete = make_button("Remove", danger="true")
        delete.clicked.connect(self._delete_staff)
        for b in (add, edit, toggle, delete):
            bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        return page

    # --- Departments tab ---
    def _departments_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        self.dept_list = QListWidget()
        lay.addWidget(self.dept_list, 1)
        bar = QHBoxLayout()
        for text, fn, prop in [
            ("Add department", self._add_department, {"accent": "true"}),
            ("Edit", self._edit_department, {}),
            ("Delete", self._delete_department, {"danger": "true"}),
        ]:
            b = make_button(text, **prop)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        return page

    # --- Channels tab ---
    def _channels_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        self.channel_table = QTableWidget(0, 4)
        self.channel_table.setHorizontalHeaderLabels(["Channel", "Department", "Type", "Description"])
        self.channel_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.channel_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.channel_table, 1)
        bar = QHBoxLayout()
        for text, fn, prop in [
            ("Add channel", self._add_channel, {"accent": "true"}),
            ("Edit", self._edit_channel, {}),
            ("Delete", self._delete_channel, {"danger": "true"}),
        ]:
            b = make_button(text, **prop)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        return page

    # --- Announcements tab ---
    def _announcements_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.addWidget(make_label("Broadcast an announcement", "formLabel"))
        row = QHBoxLayout()
        self.broadcast_target = QComboBox()
        self.broadcast_target.addItem("School Announcements (all staff)", "__all__")
        self.broadcast_text = QLineEdit()
        self.broadcast_text.setPlaceholderText("Write an official notice...")
        send = make_button("Broadcast", accent="true")
        send.clicked.connect(self._broadcast)
        row.addWidget(self.broadcast_target, 1)
        row.addWidget(self.broadcast_text, 3)
        row.addWidget(send)
        lay.addLayout(row)

        self.announce_list = QListWidget()
        lay.addWidget(self.announce_list, 1)
        bar = QHBoxLayout()
        pin = make_button("Pin / Unpin")
        pin.clicked.connect(self._pin_announcement)
        delete = make_button("Delete", danger="true")
        delete.clicked.connect(self._delete_announcement)
        bar.addWidget(pin)
        bar.addWidget(delete)
        bar.addStretch()
        lay.addLayout(bar)
        return page

    # --- Security tab ---
    def _security_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 20, 20, 20)
        box = QGroupBox("Admin secret code")
        form = QVBoxLayout(box)
        form.addWidget(make_label(
            "Anyone with this code can unlock admin features on their device. "
            "Change it if you suspect it has been shared.",
            "headerSub", word_wrap=True
        ))
        change = make_button("Change admin secret code", accent="true")
        change.clicked.connect(self._change_code)
        form.addWidget(change)
        lay.addWidget(box)
        lay.addWidget(make_label(
            "Tip: Firestore/RTDB security rules also restrict admin-only writes to devices listed under adminUids.",
            "headerSub", word_wrap=True
        ))
        lay.addStretch()
        return page

    # --- Data loading ---
    def reload(self):
        db = self.db
        depts = db.get("departments", {})
        dept_name = lambda did: depts.get(did, {}).get("name", "All Staff" if did == "all" else "Unassigned")

        self.staff_table.setRowCount(0)
        for user_id, user in sorted(db.get("users", {}).items(), key=lambda kv: kv[1].get("name", "")):
            row = self.staff_table.rowCount()
            self.staff_table.insertRow(row)
            values = [
                user.get("name", user_id),
                user.get("email", ""),
                dept_name(user.get("department", "")),
                ROLES.get(user.get("role", ""), user.get("role", "User")),
                "Yes" if db.get("adminUids", {}).get(user_id) else "No",
                "Yes" if user.get("active", True) else "No",
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(str(val))
                item.setData(Qt.ItemDataRole.UserRole, user_id)
                self.staff_table.setItem(row, col, item)

        self.dept_list.clear()
        for did, dept in sorted(depts.items(), key=lambda kv: kv[1].get("name", "")):
            item = QListWidgetItem(f"{dept.get('name', did)}  —  {len([u for u in db.get('users', {}).values() if u.get('department') == did])} staff")
            item.setData(Qt.ItemDataRole.UserRole, did)
            self.dept_list.addItem(item)

        self.channel_table.setRowCount(0)
        for cid, ch in sorted(db.get("channels", {}).items(), key=lambda kv: kv[1].get("name", "")):
            row = self.channel_table.rowCount()
            self.channel_table.insertRow(row)
            values = [
                ch.get("name", cid), dept_name(ch.get("department", "all")),
                "Announcement" if ch.get("type") == "announcement" else "Discussion",
                ch.get("description", ""),
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(str(val))
                item.setData(Qt.ItemDataRole.UserRole, cid)
                self.channel_table.setItem(row, col, item)

        self.broadcast_target.clear()
        self.broadcast_target.addItem("School Announcements (all staff)", "__all__")
        for cid, ch in sorted(db.get("channels", {}).items(), key=lambda kv: kv[1].get("name", "")):
            if ch.get("type") == "announcement":
                self.broadcast_target.addItem(ch.get("name", cid), cid)

        self.announce_list.clear()
        for cid, msgs in db.get("messages", {}).items():
            ch_name = db.get("channels", {}).get(cid, {}).get("name", cid)
            for mid, msg in msgs.items():
                is_ann = db.get("channels", {}).get(cid, {}).get("type") == "announcement" or msg.get("pinned")
                if not is_ann:
                    continue
                flag = "[PINNED] " if msg.get("pinned") else ""
                item = QListWidgetItem(f"{flag}{msg.get('text','')}   —  {ch_name}, {msg.get('senderName','')}")
                item.setData(Qt.ItemDataRole.UserRole, (cid, mid))
                self.announce_list.addItem(item)

    def _refresh_from_backend(self):
        QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
        try:
            self.db = self.backend.fetch_all()
            self.reload()
            self.changed = True
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Error", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _selected_staff_id(self) -> str | None:
        row = self.staff_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Select staff", "Select a staff member first.")
            return None
        return self.staff_table.item(row, 0).data(Qt.ItemDataRole.UserRole)

    def _dept_choices(self, include_all: bool = False, include_none: bool = True) -> list[tuple[str, str]]:
        choices = []
        if include_none:
            choices.append(("Unassigned", ""))
        if include_all:
            choices.append(("All Staff", "all"))
        for did, d in sorted(self.db.get("departments", {}).items(), key=lambda kv: kv[1].get("name", "")):
            choices.append((d.get("name", did), did))
        return choices

    def _pick_dept(self, title: str, include_all: bool = False) -> str | None:
        choices = self._dept_choices(include_all=include_all, include_none=not include_all)
        names = [label for label, _ in choices]
        name, ok = QInputDialog.getItem(self, title, "Department:", names, 0, False)
        if not ok:
            return None
        return dict(choices)[name]

    def _pick_job_role(self, title: str, current: str = "teacher") -> str | None:
        labels = list(ROLES.values())
        label, ok = QInputDialog.getItem(self, title, "Job role:", labels,
                                         max(0, labels.index(ROLES.get(current, "Teacher"))), False)
        if not ok:
            return None
        return next(k for k, v in ROLES.items() if v == label)

    # --- Staff actions ---
    def _add_staff(self):
        if self.backend.mode == "hosted":
            dlg = StaffDialog(self.db, self.backend, parent=self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            try:
                dlg.save()
                self.changed = True
                self._refresh_from_backend()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, "Could not add staff", str(exc))
            return
        name, ok = QInputDialog.getText(self, "Add staff member", "Full name:")
        if not ok or not name.strip():
            return
        dept = self._pick_dept("Add staff member")
        if dept is None:
            return
        job_role = self._pick_job_role("Add staff member")
        if job_role is None:
            return
        email, ok = QInputDialog.getText(self, "Add staff member", "Email (optional):")
        if not ok:
            return
        if self.backend.mode == "demo":
            user_id = uid("usr")
        else:
            user_id, ok2 = QInputDialog.getText(
                self, "Firebase user ID",
                "Paste the Firebase Auth UID from the staff member's account "
                "(Firebase Console > Authentication > Users):"
            )
            if not ok2 or not user_id.strip():
                return
            user_id = user_id.strip()
            if user_id in self.db.get("users", {}):
                QMessageBox.warning(self, "Already added", "This Firebase UID already has a profile.")
                return
        self.backend.save_user(user_id, {
            "name": name.strip(), "email": email.strip(), "department": dept,
            "role": job_role, "isAdmin": False, "active": True, "createdAt": now_iso(),
        })
        self._refresh_from_backend()

    def _edit_staff(self):
        user_id = self._selected_staff_id()
        if not user_id:
            return
        if self.backend.mode == "hosted":
            dlg = StaffDialog(self.db, self.backend, user_id, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            try:
                dlg.save()
                self.changed = True
                self._refresh_from_backend()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, "Could not update staff", str(exc))
            return
        user = self.db["users"][user_id]
        name, ok = QInputDialog.getText(self, "Edit staff member", "Full name:", text=user.get("name", ""))
        if not ok or not name.strip():
            return
        dept = self._pick_dept("Edit staff member")
        if dept is None:
            return
        job_role = self._pick_job_role("Edit staff member", user.get("role", "teacher"))
        if job_role is None:
            return
        is_admin = bool(self.db.get("adminUids", {}).get(user_id))
        choices = [("No (regular user)", "user"), ("Yes (full admin)", "admin")]
        admin_choice, ok = QInputDialog.getItem(
            self, "Edit staff member", "Unlock admin features:",
            [c[0] for c in choices], 1 if is_admin else 0, False
        )
        if not ok:
            return
        self.backend.save_user(user_id, {
            "name": name.strip(), "department": dept, "role": job_role,
            "isAdmin": admin_choice == "Yes (full admin)",
        })
        self._refresh_from_backend()

    def _toggle_staff(self):
        user_id = self._selected_staff_id()
        if not user_id:
            return
        active = not self.db["users"][user_id].get("active", True)
        self.backend.save_user(user_id, {"active": active})
        self._refresh_from_backend()

    def _delete_staff(self):
        user_id = self._selected_staff_id()
        if not user_id:
            return
        name = self.db["users"][user_id].get("name", user_id)
        reply = QMessageBox.question(
            self, "Remove staff member",
            f"Remove {name} from Staff Connect? Their messages stay in channels.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.backend.delete_user(user_id)
            self._refresh_from_backend()

    # --- Department actions ---
    def _dept_dialog(self, existing: dict | None = None):
        name, ok = QInputDialog.getText(
            self, "Department", "Department name:", text=existing.get("name", "") if existing else ""
        )
        if not ok or not name.strip():
            return None
        desc, ok = QInputDialog.getText(
            self, "Department", "Short description:", text=existing.get("description", "") if existing else ""
        )
        if not ok:
            return None
        color = existing.get("color") if existing else DEPARTMENT_COLORS[len(self.db.get("departments", {})) % len(DEPARTMENT_COLORS)]
        return {"name": name.strip(), "description": desc.strip(), "color": color}

    def _add_department(self):
        data = self._dept_dialog()
        if data:
            self.backend.save_department(slugify(data["name"]) + "_" + uid("d")[-4:], {
                **data, "createdAt": now_iso()
            })
            self._refresh_from_backend()

    def _edit_department(self):
        item = self.dept_list.currentItem()
        if not item:
            QMessageBox.information(self, "Select department", "Select a department first.")
            return
        did = item.data(Qt.ItemDataRole.UserRole)
        data = self._dept_dialog(self.db["departments"].get(did))
        if data:
            self.backend.save_department(did, data)
            self._refresh_from_backend()

    def _delete_department(self):
        item = self.dept_list.currentItem()
        if not item:
            return
        did = item.data(Qt.ItemDataRole.UserRole)
        name = self.db["departments"][did].get("name", did)
        reply = QMessageBox.question(
            self, "Delete department",
            f"Delete '{name}' and its channels? Staff will become unassigned.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.backend.delete_department(did)
            self._refresh_from_backend()

    # --- Channel actions ---
    def _channel_dialog(self, existing: dict | None = None):
        name, ok = QInputDialog.getText(
            self, "Channel", "Channel name:", text=existing.get("name", "") if existing else ""
        )
        if not ok or not name.strip():
            return None
        dept = self._pick_dept("Channel scope", include_all=True)
        if dept is None:
            return None
        types = [("Discussion", "discussion"), ("Announcement", "announcement")]
        type_name, ok = QInputDialog.getItem(
            self, "Channel", "Channel type:", [t[0] for t in types],
            0 if (not existing or existing.get("type") != "announcement") else 1, False
        )
        if not ok:
            return None
        desc, ok = QInputDialog.getText(
            self, "Channel", "Description:", text=existing.get("description", "") if existing else ""
        )
        if not ok:
            return None
        return {
            "name": name.strip(), "department": dept,
            "type": dict(types)[type_name], "description": desc.strip(),
        }

    def _add_channel(self):
        data = self._channel_dialog()
        if data:
            self.backend.save_channel(slugify(data["name"]) + "_" + uid("ch")[-4:], {
                **data, "createdAt": now_iso()
            })
            self._refresh_from_backend()

    def _edit_channel(self):
        row = self.channel_table.currentRow()
        if row < 0:
            return
        cid = self.channel_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        data = self._channel_dialog(self.db["channels"].get(cid))
        if data:
            self.backend.save_channel(cid, data)
            self._refresh_from_backend()

    def _delete_channel(self):
        row = self.channel_table.currentRow()
        if row < 0:
            return
        cid = self.channel_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        name = self.db["channels"][cid].get("name", cid)
        reply = QMessageBox.question(self, "Delete channel", f"Delete '{name}' and all its messages?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.backend.delete_channel(cid)
            self._refresh_from_backend()

    # --- Announcement actions ---
    def _broadcast(self):
        text = self.broadcast_text.text().strip()
        if not text:
            QMessageBox.information(self, "Empty announcement", "Write a message first.")
            return
        target = self.broadcast_target.currentData()
        user = self.db.get("users", {}).get(self.current_uid, {})
        msg = {
            "id": uid("msg"), "text": text, "senderId": self.current_uid,
            "senderName": user.get("name", "Admin"), "createdAt": now_iso(), "pinned": True,
        }
        if target == "__all__":
            channels = [cid for cid, ch in self.db.get("channels", {}).items()
                        if ch.get("type") == "announcement" and ch.get("department") == "all"]
            if not channels:
                cid = uid("ch")
                self.backend.save_channel(cid, {
                    "name": "School Announcements", "department": "all",
                    "type": "announcement", "description": "Official notices from administration",
                    "createdAt": now_iso(),
                })
                channels = [cid]
        else:
            channels = [target]
        for cid in channels:
            self.backend.post_message(cid, {**msg, "id": uid("msg")})
        self.broadcast_text.clear()
        self._refresh_from_backend()

    def _selected_announcement(self):
        item = self.announce_list.currentItem()
        if not item:
            QMessageBox.information(self, "Select notice", "Select an announcement first.")
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _pin_announcement(self):
        sel = self._selected_announcement()
        if sel:
            cid, mid = sel
            msg = self.db["messages"].get(cid, {}).get(mid, {})
            self.backend.update_message(cid, mid, {"pinned": not msg.get("pinned", False)})
            self._refresh_from_backend()

    def _delete_announcement(self):
        sel = self._selected_announcement()
        if sel:
            cid, mid = sel
            self.backend.delete_message(cid, mid)
            self._refresh_from_backend()

    def _change_code(self):
        dlg = AdminCodeDialog("change", self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.backend.setup_admin_code(dlg.value(), self.current_uid)
            QMessageBox.information(self, "Updated", "Admin secret code has been changed.")
            self.changed = True


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, config: dict, backend: Backend, auth: FirebaseAuth | None, session: dict):
        super().__init__()
        self.config = config
        self.backend = backend
        self.auth = auth
        self.session = session
        self.db: dict = {}
        self.current_uid: str = ""
        self.selected: tuple[str, str] | None = None
        self._tasks: list[Task] = []
        self._building_chat = False
        self.view = "chat"

        self.setWindowTitle(f"{APP_NAME} — {config.get('schoolName', 'School Staff')}")
        self.resize(1180, 760)
        self.setMinimumSize(820, 560)
        self._build_ui()
        self._setup_poller()
        self._restore_identity()
        self.poller.poke()

    # --- UI construction ---
    def _build_ui(self):
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sidebar
        side = make_card(object_name="sidebar")
        side.setFixedWidth(272)
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(14, 16, 12, 12)
        side_lay.setSpacing(4)

        self.brand_title = make_label(self.config.get("schoolName", "School Staff"), "brandTitle")
        side_lay.addWidget(self.brand_title)
        self.side_school = make_label("School Staff Workspace", "brandSub")
        side_lay.addWidget(self.side_school)
        self.admin_badge = make_label("ADMIN", "adminBadge")
        self.admin_badge.setFixedWidth(62)
        self.admin_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side_lay.addWidget(self.admin_badge)

        divider = QFrame()
        divider.setObjectName("sideDivider")
        divider.setFixedHeight(1)
        side_lay.addWidget(divider)

        self.nav_chat = make_button("  Messages", sideAction="true")
        self.nav_chat.setProperty("selected", "true")
        self.nav_chat.clicked.connect(lambda: self._switch_view("chat"))
        side_lay.addWidget(self.nav_chat)

        nav_dispatch_row = QHBoxLayout()
        nav_dispatch_row.setSpacing(4)
        nav_dispatch_row.setContentsMargins(0, 0, 0, 0)
        self.nav_dispatch = make_button("  Dispatch Board", sideAction="true")
        self.nav_dispatch.clicked.connect(lambda: self._switch_view("dispatch"))
        nav_dispatch_row.addWidget(self.nav_dispatch, 1)
        self.task_badge = make_label("0", "pill")
        self.task_badge.setFixedWidth(26)
        self.task_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nav_dispatch_row.addWidget(self.task_badge)
        side_lay.addLayout(nav_dispatch_row)

        self.nav_timetable = make_button("  Timetable", sideAction="true")
        self.nav_timetable.clicked.connect(lambda: self._switch_view("timetable"))
        side_lay.addWidget(self.nav_timetable)

        self.nav_staff = make_button("  Manage Staff", sideAction="true")
        self.nav_staff.clicked.connect(lambda: self._switch_view("staff"))
        side_lay.addWidget(self.nav_staff)

        divider_nav = QFrame()
        divider_nav.setObjectName("sideDivider")
        divider_nav.setFixedHeight(1)
        side_lay.addWidget(divider_nav)

        chan_head = QHBoxLayout()
        chan_head.addWidget(make_label("CHANNELS", "sideSection"))
        chan_head.addStretch()
        add_chan = make_button("+", sideAdd="true")
        add_chan.setToolTip("New channel (admin)")
        add_chan.clicked.connect(self._quick_add_channel)
        chan_head.addWidget(add_chan)
        side_lay.addLayout(chan_head)

        self.channel_list = QListWidget()
        self.channel_list.setObjectName("sideChannels")
        self.channel_list.setSpacing(2)
        self.channel_list.itemClicked.connect(self._on_channel_clicked)
        side_lay.addWidget(self.channel_list, 1)

        dm_head = QHBoxLayout()
        dm_head.addWidget(make_label("DIRECT MESSAGES", "sideSection"))
        dm_head.addStretch()
        add_dm = make_button("+", sideAdd="true")
        add_dm.setToolTip("New direct message")
        add_dm.clicked.connect(self._new_dm)
        dm_head.addWidget(add_dm)
        side_lay.addLayout(dm_head)

        self.dm_list = QListWidget()
        self.dm_list.setObjectName("sideDms")
        self.dm_list.setSpacing(2)
        self.dm_list.itemClicked.connect(self._on_dm_clicked)
        side_lay.addWidget(self.dm_list, 1)

        divider2 = QFrame()
        divider2.setObjectName("sideDivider")
        divider2.setFixedHeight(1)
        side_lay.addWidget(divider2)

        self.admin_btn = make_button("  Admin Panel", sideAction="true")
        self.admin_btn.clicked.connect(self._open_admin_panel)
        side_lay.addWidget(self.admin_btn)

        self.unlock_btn = make_button("  Unlock admin with code", sideAction="true")
        self.unlock_btn.clicked.connect(self._unlock_admin)
        side_lay.addWidget(self.unlock_btn)

        user_row = QHBoxLayout()
        user_row.setSpacing(8)
        chip = QVBoxLayout()
        self.user_name = make_label("", "userChipName")
        self.user_role = make_label("", "userChipRole")
        chip.addWidget(self.user_name)
        chip.addWidget(self.user_role)
        user_row.addLayout(chip, 1)
        menu_btn = make_button("...", sideAdd="true")
        menu_btn.setToolTip("Account options")
        menu_btn.clicked.connect(self._account_menu)
        user_row.addWidget(menu_btn)
        side_lay.addLayout(user_row)

        root.addWidget(side)

        # Main content
        main = QWidget()
        main_lay = QVBoxLayout(main)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)

        header = make_card(object_name="header")
        header.setFixedHeight(72)
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(24, 10, 20, 10)
        h_lay.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        self.header_title = make_label("Select a channel", "headerTitle")
        self.header_sub = make_label("", "headerSub")
        title_box.addWidget(self.header_title)
        title_box.addWidget(self.header_sub)
        h_lay.addLayout(title_box, 1)
        self.header_pill = make_label("", "pill")
        self.header_pill.hide()
        h_lay.addWidget(self.header_pill)
        self.header_action = make_button("New announcement", accent="true")
        self.header_action.clicked.connect(self._quick_announcement)
        h_lay.addWidget(self.header_action)
        main_lay.addWidget(header)

        self.pinned_bar = QFrame()
        self.pinned_bar.setObjectName("header")
        pinned_lay = QHBoxLayout(self.pinned_bar)
        pinned_lay.setContentsMargins(24, 6, 20, 6)
        self.pinned_label = make_label("", "headerSub", word_wrap=True)
        pinned_lay.addWidget(self.pinned_label, 1)
        self.pinned_bar.hide()
        main_lay.addWidget(self.pinned_bar)

        self.chat_scroll = QScrollArea()
        self.chat_scroll.setObjectName("chatScroll")
        self.chat_scroll.setWidgetResizable(True)
        self.chat_container = QWidget()
        self.chat_container.setObjectName("chatContainer")
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(24, 18, 24, 18)
        self.chat_layout.setSpacing(12)
        self.chat_layout.addStretch(1)
        self.chat_scroll.setWidget(self.chat_container)
        main_lay.addWidget(self.chat_scroll, 1)

        composer = make_card(object_name="composer")
        comp_lay = QHBoxLayout(composer)
        comp_lay.setContentsMargins(20, 12, 20, 12)
        comp_lay.setSpacing(10)
        self.message_input = QTextEdit()
        self.message_input.setObjectName("messageInput")
        self.message_input.setFixedHeight(52)
        self.message_input.setPlaceholderText("Write a message...  (Enter to send, Shift+Enter for a new line)")
        self.message_input.installEventFilter(self)
        send = make_button("Send", accent="true")
        send.setFixedHeight(44)
        send.setFixedWidth(90)
        send.clicked.connect(self._send_message)
        comp_lay.addWidget(self.message_input, 1)
        comp_lay.addWidget(send)
        main_lay.addWidget(composer)

        self.views = QStackedWidget()
        self.views.addWidget(main)
        self.dispatch_view = DispatchWidget(self.backend)
        self.dispatch_view.changed.connect(self.poller_poke)
        self.views.addWidget(self.dispatch_view)
        self.timetable_view = TimetableWidget(self.backend)
        self.timetable_view.changed.connect(self.poller_poke)
        self.views.addWidget(self.timetable_view)
        self.staff_view = StaffWidget(self.backend)
        self.staff_view.changed.connect(self.poller_poke)
        self.views.addWidget(self.staff_view)
        root.addWidget(self.views, 1)
        self.setCentralWidget(central)

    def poller_poke(self, *_):
        self.poller.poke()

    def _switch_view(self, name: str):
        changed = getattr(self, "view", None) != name
        self.view = name
        self.views.setCurrentIndex({"chat": 0, "dispatch": 1, "timetable": 2, "staff": 3}.get(name, 0))
        for key, btn in (("chat", self.nav_chat), ("dispatch", self.nav_dispatch),
                         ("timetable", self.nav_timetable), ("staff", self.nav_staff)):
            btn.setProperty("selected", "true" if key == name else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if name == "dispatch":
            self.dispatch_view.set_context(self.db, self.current_uid, self.is_admin)
        elif name == "timetable":
            self.timetable_view.set_context(self.db, self.current_uid, self.is_admin)
        elif name == "staff":
            self.staff_view.set_context(self.db, self.current_uid, self.is_admin)
        if changed and not os.environ.get("QT_REDUCE_MOTION"):
            self._fade_view()

    def _fade_view(self):
        """Subtle macOS-like cross-fade when switching tabs."""
        from PyQt6.QtCore import QEasingCurve, QPropertyAnimation
        from PyQt6.QtWidgets import QGraphicsOpacityEffect
        anim = getattr(self, "_view_anim", None)
        if anim is not None and anim.state() == QPropertyAnimation.State.Running:
            anim.stop()
            self._clear_view_effect()
        effect = QGraphicsOpacityEffect(self.views)
        self.views.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(180)
        anim.setStartValue(0.82)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(self._clear_view_effect)
        self._view_effect, self._view_anim = effect, anim
        anim.start()

    def _clear_view_effect(self):
        self.views.setGraphicsEffect(None)
        self._view_effect = None

    def _setup_poller(self):
        self.poller = Poller(self.backend)
        self.poller.snapshot.connect(self._on_snapshot)
        self.poller.failed.connect(self._on_sync_error)
        self.poller.start()
        QTimer.singleShot(0, self.poller.poke)

    def _restore_identity(self):
        if self.backend.mode == "demo":
            uid_saved = self.session.get("activeUid", "usr_admin")
            self.backend.active_uid = uid_saved
            self.current_uid = uid_saved
        elif self.backend.mode == "hosted":
            self.current_uid = self.backend.uid or self.session.get("uid", "")
        else:
            self.current_uid = self.auth.local_id if self.auth else ""
            self._ensure_profile_exists()

    def _ensure_profile_exists(self):
        """Create a profile for a newly registered Firebase user."""
        if not self.auth or not self.current_uid:
            return
        db = self.backend.fetch_all()
        if self.current_uid in db.get("users", {}):
            return
        default_dept = self._first_department(db)
        self.run_task(
            self.backend.save_user, self.current_uid,
            {
                "name": self.auth.display_name or self.auth.email.split("@")[0],
                "email": self.auth.email, "department": default_dept,
                "role": "teacher", "active": True, "createdAt": now_iso(),
            },
            on_done=lambda _: self.poller.poke(),
        )

    @staticmethod
    def _first_department(db: dict) -> str:
        depts = db.get("departments", {})
        return sorted(depts.keys())[0] if depts else ""

    def run_task(self, fn, *args, on_done=None):
        task = Task(fn, *args)
        task.signals.finished.connect(lambda result: (on_done(result) if on_done else None, self.poller.poke()))
        task.signals.failed.connect(self._on_action_error)
        QThreadPool.globalInstance().start(task)
        self._tasks.append(task)
        if len(self._tasks) > 30:
            self._tasks = self._tasks[-30:]

    def _on_action_error(self, message: str):
        if "permission denied" in message.lower() or "signed out" in message.lower():
            QMessageBox.critical(self, "Access error", message)
        else:
            self.statusBar().showMessage(message, 8000)

    def _on_sync_error(self, message: str):
        self.statusBar().showMessage(f"Sync issue: {message}", 10000)

    # --- Snapshot / rendering ---
    def _on_snapshot(self, db: dict):
        self.db = db
        if self.backend.mode == "demo":
            self.current_uid = self.backend.active_uid
        elif self.backend.mode == "hosted":
            self.current_uid = self.backend.uid or self.session.get("uid", "")
        else:
            self.current_uid = self.auth.local_id if self.auth else ""
        self.admin_badge.setVisible(self.is_admin)
        self.admin_btn.setVisible(self.is_admin)
        self.unlock_btn.setVisible(not self.is_admin)
        self.header_action.setVisible(self.is_admin)
        self.brand_title.setText(db.get("settings", {}).get("schoolName", self.config.get("schoolName", "School Staff")))
        user = db.get("users", {}).get(self.current_uid, {})
        self.user_name.setText(user.get("name", "Unknown user"))
        dept = db.get("departments", {}).get(user.get("department", ""), {}).get("name", "Unassigned")
        role_label = ROLES.get(user.get("role", ""), user.get("role", "Staff"))
        self.user_role.setText(f"{'Admin • ' if self.is_admin else ''}{role_label}  •  {dept}")
        open_tasks = sum(1 for t in db.get("tasks", {}).values() if t.get("status") != "done")
        mine_open = sum(1 for t in db.get("tasks", {}).values()
                        if t.get("assignedTo") == self.current_uid and t.get("status") != "done")
        self.task_badge.setText(str(mine_open or open_tasks))
        self.dispatch_view.set_context(db, self.current_uid, self.is_admin)
        self.timetable_view.set_context(db, self.current_uid, self.is_admin)
        self.staff_view.set_context(db, self.current_uid, self.is_admin)
        self.nav_staff.setVisible(self.is_admin)
        if self.view == "staff" and not self.is_admin:
            self._switch_view("chat")
        if self.view == "dispatch":
            self.nav_dispatch.setProperty("selected", "true")
        if self.selected is None or not self._selection_valid():
            first = self._visible_channels()
            self.selected = ("channel", first[0][0]) if first else None
        self._render_sidebar()
        self._render_chat()

    @property
    def is_admin(self) -> bool:
        return bool(self.db.get("adminUids", {}).get(self.current_uid)) or \
            self.db.get("users", {}).get(self.current_uid, {}).get("role") == "admin"

    @property
    def job_role(self) -> str:
        return self.db.get("users", {}).get(self.current_uid, {}).get("role", "user")

    def _user_dept(self) -> str:
        return self.db.get("users", {}).get(self.current_uid, {}).get("department", "")

    def _visible_channels(self) -> list[tuple[str, dict]]:
        dept = self._user_dept()
        broad = self.is_admin or self.job_role in ("front_desk", "coordinator")
        result = []
        for cid, ch in self.db.get("channels", {}).items():
            scope = ch.get("department", "all")
            if broad or scope in ("all", dept):
                result.append((cid, ch))
        return sorted(result, key=lambda kv: (0 if kv[1].get("department") == "all" else 1, kv[1].get("name", "")))

    def _visible_dms(self) -> list[tuple[str, dict]]:
        result = []
        for dm_id, dm in self.db.get("dms", {}).items():
            if self.current_uid in dm.get("participants", []):
                result.append((dm_id, dm))
        return sorted(result, key=lambda kv: kv[1].get("createdAt", ""), reverse=True)

    def _selection_valid(self) -> bool:
        if not self.selected:
            return False
        kind, key = self.selected
        if kind == "channel":
            return any(cid == key for cid, _ in self._visible_channels())
        return any(did == key for did, _ in self._visible_dms())

    def _render_sidebar(self):
        # Save selection scroll positions crudely by re-selecting current item
        self.channel_list.blockSignals(True)
        self.channel_list.clear()
        selected_cid = self.selected[1] if self.selected and self.selected[0] == "channel" else None
        for cid, ch in self._visible_channels():
            color = "#818CF8" if ch.get("type") == "announcement" else \
                self.db.get("departments", {}).get(ch.get("department", ""), {}).get("color", "#64748B")
            label = ("[A] " if ch.get("type") == "announcement" else "") + ch.get("name", cid)
            item = QListWidgetItem(side_button_style(label, color))
            item.setData(Qt.ItemDataRole.UserRole, cid)
            item.setToolTip(ch.get("description", ""))
            self.channel_list.addItem(item)
            if cid == selected_cid:
                self.channel_list.setCurrentItem(item)
        self.channel_list.blockSignals(False)

        self.dm_list.blockSignals(True)
        self.dm_list.clear()
        selected_dm = self.selected[1] if self.selected and self.selected[0] == "dm" else None
        for dm_id, dm in self._visible_dms():
            others = [p for p in dm.get("participants", []) if p != self.current_uid]
            name = self.db.get("users", {}).get(others[0] if others else "", {}).get("name", "Direct message")
            item = QListWidgetItem(f'<span style="color:#34D399;font-weight:700;">&#9679;</span>&nbsp;&nbsp;{name}')
            item.setData(Qt.ItemDataRole.UserRole, dm_id)
            self.dm_list.addItem(item)
            if dm_id == selected_dm:
                self.dm_list.setCurrentItem(item)
        self.dm_list.blockSignals(False)

    def _sort_messages(self, msgs: dict) -> list[tuple[str, dict]]:
        return sorted(msgs.items(), key=lambda kv: (kv[1].get("createdAt", ""), kv[0]))

    def _render_chat(self):
        self._building_chat = True
        try:
            near_bottom = (
                self.chat_scroll.verticalScrollBar().value()
                >= self.chat_scroll.verticalScrollBar().maximum() - 80
            )
            # Clear existing bubbles (layout has a stretch at index 0)
            while self.chat_layout.count() > 1:
                item = self.chat_layout.takeAt(1)
                widget = item.widget()
                if widget:
                    widget.deleteLater()

            if not self.selected:
                self.header_title.setText("No channels yet")
                self.header_sub.setText("Ask your admin to create channels or departments.")
                self.header_pill.hide()
                self.pinned_bar.hide()
                return

            kind, key = self.selected
            if kind == "channel":
                ch = self.db.get("channels", {}).get(key, {})
                self.header_title.setText(ch.get("name", "Channel"))
                dept = self.db.get("departments", {}).get(ch.get("department", ""), {}).get("name", "All Staff")
                self.header_sub.setText(ch.get("description", ""))
                self.header_pill.setText("ANNOUNCEMENT" if ch.get("type") == "announcement" else dept)
                self.header_pill.show()
                messages = self.db.get("messages", {}).get(key, {})
                pinned = [(mid, m) for mid, m in self._sort_messages(messages) if m.get("pinned")]
                self.pinned_bar.setVisible(bool(pinned))
                if pinned:
                    self.pinned_label.setText("PINNED: " + "  •  ".join(m.get("text", "")[:90] for _, m in pinned[:3]))
                self.header_action.setVisible(self.is_admin)
            else:
                dm = self.db.get("dms", {}).get(key, {})
                others = [p for p in dm.get("participants", []) if p != self.current_uid]
                name = self.db.get("users", {}).get(others[0] if others else "", {}).get("name", "Direct message")
                self.header_title.setText(name)
                self.header_sub.setText("Private conversation")
                self.header_pill.setText("DIRECT")
                self.header_pill.show()
                self.header_action.hide()
                self.pinned_bar.hide()
                messages = self.db.get("dmMessages", {}).get(key, {})

            for mid, msg in self._sort_messages(messages):
                self.chat_layout.addWidget(self._message_bubble(kind, key, mid, msg))
            self.chat_layout.addStretch(1)
            if near_bottom or not messages:
                QTimer.singleShot(30, self._scroll_to_bottom)
        finally:
            self._building_chat = False

    def _message_bubble(self, kind: str, key: str, mid: str, msg: dict) -> QWidget:
        mine = msg.get("senderId") == self.current_uid
        is_ann = kind == "channel" and self.db.get("channels", {}).get(key, {}).get("type") == "announcement"
        obj = "bubbleMine" if mine else ("bubbleAnnounce" if is_ann else "bubbleOther")
        bubble = make_card(object_name=obj)
        bubble.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        bubble.setMaximumWidth(650)
        lay = QVBoxLayout(bubble)
        lay.setContentsMargins(13, 9, 13, 9)
        lay.setSpacing(4)

        top = QHBoxLayout()
        sender = make_label("You" if mine else msg.get("senderName", "Staff"),
                            "bubbleSenderMine" if mine else "bubbleSender")
        top.addWidget(sender)
        if msg.get("pinned") and not is_ann:
            top.addWidget(make_label("PINNED", "pinFlag"))
        top.addStretch()
        top.addWidget(make_label(fmt_time(msg.get("createdAt", "")),
                                 "bubbleTimeMine" if mine else "bubbleTime"))
        lay.addLayout(top)
        lay.addWidget(make_label(msg.get("text", ""), "bubbleTextMine" if mine else "bubbleText", word_wrap=True))

        bubble.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        bubble.customContextMenuRequested.connect(
            lambda pos, k=kind, c=key, m=mid, t=msg.get("text", ""): self._message_menu(bubble, pos, k, c, m, t)
        )
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if mine:
            row.addStretch()
        row.addWidget(bubble)
        wrapper = QWidget()
        wrapper.setLayout(row)
        return wrapper

    def _message_menu(self, widget, pos, kind, key, mid, text):
        menu = widget.contextMenu()
        menu.clear()
        copy = QAction("Copy text", self)
        copy.triggered.connect(lambda: QApplication.clipboard().setText(text))
        menu.addAction(copy)
        if self.is_admin and kind == "channel":
            msg = self.db.get("messages", {}).get(key, {}).get(mid, {})
            pin = QAction("Unpin message" if msg.get("pinned") else "Pin message", self)
            pin.triggered.connect(lambda: self.run_task(
                self.backend.update_message, key, mid, {"pinned": not msg.get("pinned", False)}
            ))
            menu.addAction(pin)
            delete = QAction("Delete message", self)
            delete.triggered.connect(lambda: self.run_task(self.backend.delete_message, key, mid))
            menu.addAction(delete)
        menu.exec(widget.mapToGlobal(pos))

    def _scroll_to_bottom(self):
        self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum())

    def eventFilter(self, obj, event):
        if obj is self.message_input and event.type() == event.Type.KeyPress:
            from PyQt6.QtCore import Qt
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                self._send_message()
                return True
        return super().eventFilter(obj, event)

    # --- Actions ---
    def _on_channel_clicked(self, item: QListWidgetItem):
        self.dm_list.clearSelection()
        self.selected = ("channel", item.data(Qt.ItemDataRole.UserRole))
        self._render_chat()
        QTimer.singleShot(30, self._scroll_to_bottom)

    def _on_dm_clicked(self, item: QListWidgetItem):
        self.channel_list.clearSelection()
        self.selected = ("dm", item.data(Qt.ItemDataRole.UserRole))
        self._render_chat()
        QTimer.singleShot(30, self._scroll_to_bottom)

    def _send_message(self):
        text = self.message_input.toPlainText().strip()
        if not text or not self.selected:
            return
        kind, key = self.selected
        user = self.db.get("users", {}).get(self.current_uid, {})
        msg = {
            "id": uid("msg"), "text": text, "senderId": self.current_uid,
            "senderName": user.get("name", "Staff"), "createdAt": now_iso(), "pinned": False,
        }
        fn = self.backend.post_message if kind == "channel" else self.backend.post_dm_message
        self.run_task(fn, key, msg)
        self.message_input.clear()

    def _quick_announcement(self):
        if not self.is_admin:
            return
        text, ok = QInputDialog.getMultiLineText(self, "Post announcement", "Announcement text:")
        if not ok or not text.strip():
            return
        user = self.db.get("users", {}).get(self.current_uid, {})
        target = self.selected[1] if self.selected and self.selected[0] == "channel" else None
        if not target or self.db.get("channels", {}).get(target, {}).get("type") != "announcement":
            candidates = [cid for cid, ch in self.db.get("channels", {}).items()
                          if ch.get("type") == "announcement" and ch.get("department") == "all"]
            target = candidates[0] if candidates else None
        if not target:
            QMessageBox.information(self, "No announcement channel",
                                    "Create an Announcement channel in the Admin Panel first.")
            return
        msg = {
            "id": uid("msg"), "text": text.strip(), "senderId": self.current_uid,
            "senderName": user.get("name", "Admin"), "createdAt": now_iso(), "pinned": True,
        }
        self.run_task(self.backend.post_message, target, msg)

    def _quick_add_channel(self):
        if not self.is_admin:
            QMessageBox.information(self, "Admin only", "Unlock admin access to create channels.")
            return
        self._open_admin_panel(tab=2)

    def _new_dm(self):
        dlg = NewDmDialog(self.db, self.current_uid, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_uid():
            def create():
                dm_id = self.backend.ensure_dm(self.current_uid, dlg.selected_uid())
                self.selected = ("dm", dm_id)
            self.run_task(create)

    def _open_admin_panel(self, tab: int = 0):
        try:
            db = self.backend.fetch_all()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Error", str(exc))
            return
        panel = AdminPanel(self.backend, db, self.current_uid, self)
        panel.tabs.setCurrentIndex(tab)
        if panel.exec() == QDialog.DialogCode.Accepted or panel.changed:
            self.poller.poke()

    def _unlock_admin(self):
        hint = f"Demo mode code: {DEMO_ADMIN_CODE}" if self.backend.mode == "demo" else ""
        dlg = AdminCodeDialog("unlock", self, hint=hint)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            ok = self.backend.claim_admin(dlg.value(), self.current_uid)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Error", str(exc))
            return
        if ok:
            QMessageBox.information(self, "Admin unlocked", "Admin access is enabled on this device.")
            self.poller.poke()
        else:
            QMessageBox.warning(self, "Incorrect code", "That admin secret code is not correct.")

    def _account_menu(self):
        menu = QMenu(self)
        if self.backend.mode == "demo":
            switch = menu.addMenu("Act as staff (demo)")
            for user_id, user in sorted(self.db.get("users", {}).items(), key=lambda kv: kv[1].get("name", "")):
                act = QAction(user.get("name", user_id), self)
                act.triggered.connect(lambda _=False, u=user_id: self._switch_demo_user(u))
                switch.addAction(act)
            reset = QAction("Reset demo data", self)
            reset.triggered.connect(self._reset_demo)
            menu.addAction(reset)
        else:
            sign_out = QAction("Sign out", self)
            sign_out.triggered.connect(self._sign_out)
            menu.addAction(sign_out)
        settings = QAction("Settings & backend", self)
        settings.triggered.connect(self._open_settings)
        menu.addAction(settings)
        menu.exec(QCursor.pos())

    def _switch_demo_user(self, user_id: str):
        self.backend.active_uid = user_id
        self.current_uid = user_id
        self.session["activeUid"] = user_id
        save_session(self.session)
        self.selected = None
        self.poller.poke()

    def _reset_demo(self):
        reply = QMessageBox.question(self, "Reset demo data",
                                     "Restore the original sample school data?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.backend.reset_demo()
            self.current_uid = self.backend.active_uid
            self.selected = None
            self.poller.poke()

    def _sign_out(self):
        if self.backend.mode == "hosted":
            self.backend.logout()
            save_session({"mode": "hosted"})
            self.close()
            self.restart_requested = True
            return
        if self.auth:
            self.auth.sign_out()
            save_session({"mode": "firebase"})
            self.close()
            self.restart_requested = True

    def _open_settings(self):
        dlg = SettingsDialog(self.config, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.config != self.config:
            save_session({"mode": dlg.config["mode"]})
            self.poller.stop()
            self.close()
            self.restart_requested = True

    def closeEvent(self, event):
        self.poller.stop()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(APP_QSS)
    restart = True

    while restart:
        restart = False
        config = load_config()
        session = load_session()
        auth = None

        if config.get("mode") == "hosted":
            saved_token = session.get("token", "")
            backend = make_backend(config, token=saved_token, uid_=session.get("uid", ""))
            try:
                backend.fetch_all()
            except (AuthError, BackendError):
                login = HostedLoginDialog(config)
                if login.exec() != QDialog.DialogCode.Accepted:
                    return 0
                data = login.result_data
                backend = make_backend(config, token=data["token"], uid_=data["uid"])
                session["token"] = data["token"]
                session["uid"] = data["uid"]
                session["profile"] = login.profile.currentData()
                session["mode"] = "hosted"
                save_session(session)
        elif config.get("mode") == "firebase":
            saved_auth = session.get("auth")
            if isinstance(saved_auth, dict) and saved_auth.get("idToken"):
                auth = FirebaseAuth.from_dict(config["firebase"]["apiKey"], saved_auth)
            else:
                try:
                    auth = FirebaseAuth(config.get("firebase", {}).get("apiKey", ""))
                except AuthError as exc:
                    QMessageBox.critical(None, "Configuration", str(exc))
                    SettingsDialog(config).exec()
                    continue
                login = LoginDialog(config, auth)
                login.set_departments(_peek_departments(config))
                if login.exec() != QDialog.DialogCode.Accepted:
                    return 0
            session["auth"] = auth.to_dict()
            session["mode"] = "firebase"
            save_session(session)

            try:
                backend = make_backend(config, auth)
                db = backend.fetch_all()
            except (AuthError, BackendError) as exc:
                QMessageBox.critical(None, "Connection error", str(exc))
                return 1

            if not db.get("settings", {}).get("adminConfigured"):
                setup = AdminCodeDialog("setup", hint="First-time setup: choose your admin code now, before inviting staff.")
                if setup.exec() != QDialog.DialogCode.Accepted:
                    return 0
                backend.setup_admin_code(setup.value(), auth.local_id)
                backend.set_school_name(config.get("schoolName", "School Staff"))
                departments, channels = starter_structure()
                for did, dept in departments.items():
                    backend.save_department(did, dept)
                for cid, ch in channels.items():
                    backend.save_channel(cid, ch)
                backend.save_user(auth.local_id, {
                    "name": auth.display_name or "Admin",
                    "email": auth.email, "department": "",
                    "role": "admin", "active": True, "createdAt": now_iso(),
                })
                QMessageBox.information(
                    None, "Setup complete",
                    "Your admin code is set and default departments/channels are ready.\n"
                    "Share the app URL with staff so they can create accounts."
                )
        else:
            backend = make_backend(config)
            session["mode"] = "demo"
            save_session(session)

        window = MainWindow(config, backend, auth, session)
        window.restart_requested = False
        window.show()
        app.exec()
        restart = getattr(window, "restart_requested", False)
    return 0


def _peek_departments(config: dict) -> dict:
    try:
        auth = FirebaseAuth(config.get("firebase", {}).get("apiKey", ""))
        return make_backend(config, auth).fetch_all().get("departments", {})
    except Exception:  # noqa: BLE001
        return {}


if __name__ == "__main__":
    raise SystemExit(run())
