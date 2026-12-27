"""MVP 1: Peon / Runner dispatch board and task actions."""

from __future__ import annotations

from datetime import datetime, timezone

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QScrollArea, QSizePolicy, QTextEdit,
    QVBoxLayout, QWidget,
)

from .core import (
    ROLES, STATUS_COLORS, TASK_STATUSES, TASK_TYPES, can_assign_task,
    can_change_status, can_create_task, make_task, now_iso, uid,
)
from .ui_style import make_button, make_card, make_label

FILTERS = [
    ("Open tasks", "open"),
    ("Assigned to me", "mine"),
    ("All tasks", "all"),
    ("Done", "done"),
    ("Issues", "issue"),
]


def age_text(iso: str) -> str:
    try:
        created = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        mins = int((datetime.now(timezone.utc) - created).total_seconds() // 60)
        if mins < 1:
            return "just now"
        if mins < 60:
            return f"{mins} min ago"
        hours = mins // 60
        if hours < 24:
            return f"{hours} hr ago"
        return f"{hours // 24} day(s) ago"
    except Exception:
        return ""


def is_overdue(task: dict) -> bool:
    if task.get("status") in ("done",) or not task.get("createdAt"):
        return False
    try:
        created = datetime.fromisoformat(task["createdAt"].replace("Z", "+00:00"))
        hours = (datetime.now(timezone.utc) - created).total_seconds() / 3600
        return hours >= 4
    except Exception:
        return False


class NewTaskDialog(QDialog):
    def __init__(self, db: dict, current_uid: str, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Create dispatch task")
        self.setFixedWidth(460)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)
        root.addWidget(make_label("New task for peon / runner", "headerTitle"))
        root.addWidget(make_label("One action here creates a live task on the assigned staff member's screen.", "headerSub", word_wrap=True))

        form = QFormLayout()
        form.setVerticalSpacing(9)
        self.title = QLineEdit()
        self.title.setPlaceholderText("e.g. Call Aarav Sharma to front office")
        self.type = QComboBox()
        self.type.addItems(TASK_TYPES)
        self.assignee = QComboBox()
        self.assignee.addItem("Unassigned (open pool)", "")
        for user_id, user in sorted(db.get("users", {}).items(), key=lambda kv: kv[1].get("name", "")):
            if user.get("active", True):
                role = ROLES.get(user.get("role", ""), user.get("role", "Staff"))
                self.assignee.addItem(f"{user.get('name', user_id)} — {role}", user_id)
        self.location = QLineEdit()
        self.location.setPlaceholderText("Room / class / gate")
        self.priority = QComboBox()
        self.priority.addItem("Normal", "normal")
        self.priority.addItem("Urgent", "urgent")
        self.details = QTextEdit()
        self.details.setFixedHeight(68)
        self.details.setPlaceholderText("Any extra instructions...")
        form.addRow("Task", self.title)
        form.addRow("Type", self.type)
        form.addRow("Assign to", self.assignee)
        form.addRow("Location", self.location)
        form.addRow("Priority", self.priority)
        form.addRow("Details", self.details)
        root.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _validate(self):
        if not self.title.text().strip():
            QMessageBox.warning(self, "Missing task", "Enter a short task title.")
            return
        self.accept()

    def build_task(self, current_uid: str, current_name: str) -> dict:
        target_id = self.assignee.currentData() or ""
        target_name = self.db.get("users", {}).get(target_id, {}).get("name", "")
        return make_task(
            title=self.title.text(),
            created_by=current_uid,
            created_by_name=current_name,
            assigned_to=target_id,
            assigned_to_name=target_name,
            task_type=self.type.currentText(),
            details=self.details.toPlainText(),
            location=self.location.text(),
            priority=self.priority.currentData(),
        )


class DispatchWidget(QWidget):
    """Live task board with one-tap status updates for peons/runners."""

    changed = pyqtSignal()

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.db: dict = {}
        self.current_uid = ""
        self.is_admin = False
        self.role = "user"
        self.filter = "open"
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(12)

        top = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        title_box.addWidget(make_label("Dispatch Board", "headerTitle"))
        title_box.addWidget(make_label("Peon / Runner tasks — live status for the whole team", "headerSub"))
        top.addLayout(title_box, 1)
        self.new_btn = make_button("+ New task", accent="true")
        self.new_btn.clicked.connect(self._new_task)
        top.addWidget(self.new_btn)
        filter_box = QHBoxLayout()
        filter_box.addWidget(make_label("Show:", "headerSub"))
        self.filter_combo = QComboBox()
        for label, key in FILTERS:
            self.filter_combo.addItem(label, key)
        self.filter_combo.currentIndexChanged.connect(lambda: self._set_filter(self.filter_combo.currentData()))
        filter_box.addWidget(self.filter_combo)
        top.addLayout(filter_box)
        root.addLayout(top)

        self.summary = QHBoxLayout()
        self.summary.setSpacing(8)
        self.chips = {}
        for status, label in TASK_STATUSES.items():
            chip = make_label(f"{label}: 0", "pill")
            chip.setStyleSheet(
                "background:#F1F5F9;color:#475569;border-radius:9px;padding:5px 10px;font-size:11px;font-weight:600;"
            )
            self.summary.addWidget(chip)
            self.chips[status] = chip
        self.summary.addStretch()
        root.addLayout(self.summary)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("chatScroll")
        self.scroll.setWidgetResizable(True)
        self.container = QWidget()
        self.container.setObjectName("chatContainer")
        self.cards_lay = QVBoxLayout(self.container)
        self.cards_lay.setContentsMargins(0, 2, 0, 10)
        self.cards_lay.setSpacing(10)
        self.cards_lay.addStretch(1)
        self.scroll.setWidget(self.container)
        root.addWidget(self.scroll, 1)

    def _set_filter(self, key: str):
        self.filter = key
        self.render()

    def set_context(self, db: dict, current_uid: str, is_admin: bool):
        self.db = db
        self.current_uid = current_uid
        self.is_admin = is_admin
        self.role = db.get("users", {}).get(current_uid, {}).get("role", "user")
        self.new_btn.setVisible(can_create_task(self.role, self.is_admin))
        self.render()

    def _visible_tasks(self) -> list[tuple[str, dict]]:
        tasks = self.db.get("tasks", {})
        if self.filter == "open":
            items = [(tid, t) for tid, t in tasks.items() if t.get("status") != "done"]
        elif self.filter == "mine":
            items = [(tid, t) for tid, t in tasks.items() if t.get("assignedTo") == self.current_uid and t.get("status") != "done"]
        elif self.filter == "done":
            items = [(tid, t) for tid, t in tasks.items() if t.get("status") == "done"]
        elif self.filter == "issue":
            items = [(tid, t) for tid, t in tasks.items() if t.get("status") == "issue"]
        else:
            items = list(tasks.items())
        return sorted(items, key=lambda kv: (
            0 if kv[1].get("priority") == "urgent" else 1,
            kv[1].get("createdAt", ""),
        ), reverse=False)

    def render(self):
        tasks = self.db.get("tasks", {})
        for status, chip in self.chips.items():
            count = sum(1 for t in tasks.values() if t.get("status") == status)
            color = STATUS_COLORS.get(status, "#475569")
            chip.setText(f"{TASK_STATUSES[status]}: {count}")
            chip.setStyleSheet(
                f"background:#F8FAFC;border:1px solid {color}55;color:{color};"
                "border-radius:9px;padding:5px 10px;font-size:11px;font-weight:700;"
            )
        near_top = self.scroll.verticalScrollBar().value() <= 40
        while self.cards_lay.count() > 1:
            item = self.cards_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        items = self._visible_tasks()
        if not items:
            empty = make_label("No tasks in this view.", "emptyHint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.cards_lay.insertWidget(0, empty)
        for task_id, task in items:
            self.cards_lay.insertWidget(self.cards_lay.count() - 1, self._task_card(task_id, task))
        if near_top:
            QTimer.singleShot(20, lambda: self.scroll.verticalScrollBar().setValue(0))

    def _task_card(self, task_id: str, task: dict) -> QWidget:
        status = task.get("status", "assigned")
        color = STATUS_COLORS.get(status, "#64748B")
        card = make_card()
        card.setStyleSheet(
            "QFrame { background:#FFFFFF; border:1px solid #E2E8F0; border-radius:11px; }"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(7)

        top = QHBoxLayout()
        if task.get("priority") == "urgent":
            urgent = make_label("URGENT", "pinFlag")
            urgent.setStyleSheet("color:#B91C1C;font-weight:700;font-size:10px;")
            top.addWidget(urgent)
        top.addWidget(make_label(task.get("type", "Task"), "headerSub"))
        top.addStretch()
        pill = make_label(TASK_STATUSES.get(status, status), "pill")
        pill.setStyleSheet(f"background:{color}1A;color:{color};border-radius:9px;padding:3px 9px;font-size:11px;font-weight:700;")
        top.addWidget(pill)
        lay.addLayout(top)

        title = make_label(task.get("title", ""), "headerTitle")
        lay.addWidget(title)
        if task.get("details"):
            lay.addWidget(make_label(task.get("details", ""), "headerSub", word_wrap=True))
        meta = make_label(
            f"Assigned: {task.get('assignedToName') or 'Open pool'}   •   "
            f"Location: {task.get('location') or '—'}   •   "
            f"By {task.get('createdByName', 'Admin')}, {age_text(task.get('createdAt', ''))}"
            + ("   •   OVERDUE" if is_overdue(task) else ""),
            "headerSub", word_wrap=True
        )
        if is_overdue(task):
            meta.setStyleSheet("color:#B91C1C;font-size:11px;font-weight:600;")
        lay.addWidget(meta)

        actions = QHBoxLayout()
        actions.setSpacing(7)
        can_status = can_change_status(task, self.current_uid, self.role, self.is_admin)
        if can_status and status in ("unassigned", "assigned"):
            actions.addWidget(self._action_btn("Accept", "accepted", task_id, task, accent=True))
        if can_status and status == "accepted":
            actions.addWidget(self._action_btn("Start", "in_progress", task_id, task, accent=True))
        if can_status and status in ("accepted", "in_progress", "issue"):
            actions.addWidget(self._action_btn("Done", "done", task_id, task, accent=True))
        if can_status and status != "issue" and status != "done":
            actions.addWidget(self._action_btn("Report issue", "issue", task_id, task, danger=True))
        if can_assign_task(self.role, self.is_admin) and status != "done":
            assign = make_button("Assign / Reassign")
            assign.clicked.connect(lambda: self._assign_task(task_id, task))
            actions.addWidget(assign)
        if self.is_admin:
            delete = make_button("Delete", danger="true")
            delete.clicked.connect(lambda: self._delete_task(task_id))
            actions.addWidget(delete)
        actions.addStretch()
        hist = "".join(f"• {h.get('at','')[:16].replace('T',' ')} — {h.get('byName','')}: {h.get('text','')}\n"
                       for h in reversed(task.get("history", [])[-6:]))
        tip = make_button("History")
        tip.setToolTip(hist or "No history yet")
        tip.clicked.connect(lambda: QMessageBox.information(self, "Task history", hist or "No history yet"))
        actions.addWidget(tip)
        lay.addLayout(actions)
        return card

    def _action_btn(self, label: str, status: str, task_id: str, task: dict, accent: bool = False, danger: bool = False):
        props = {"accent": "true"} if accent else ({"danger": "true"} if danger else {})
        btn = make_button(label, **props)
        btn.clicked.connect(lambda: self._set_status(task_id, task, status, label))
        return btn

    def _update(self, task_id: str, task: dict, patch: dict, action: str):
        user = self.db.get("users", {}).get(self.current_uid, {})
        entry = {
            "at": now_iso(), "by": self.current_uid,
            "byName": user.get("name", "Staff"), "action": action, "text": action,
        }
        data = dict(patch)
        data["updatedAt"] = now_iso()
        data["history"] = list(task.get("history", [])) + [entry]
        try:
            self.backend.save_task(task_id, data)
            self.changed.emit()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Could not update task", str(exc))

    def _set_status(self, task_id: str, task: dict, status: str, label: str):
        patch = {"status": status}
        if status == "accepted":
            patch["acceptedAt"] = now_iso()
        elif status == "done":
            patch["completedAt"] = now_iso()
            if not task.get("acceptedAt"):
                patch["acceptedAt"] = now_iso()
        self._update(task_id, task, patch, f"{label} ({TASK_STATUSES.get(status, status)})")

    def _assign_task(self, task_id: str, task: dict):
        choices = [(uid_, u.get("name", uid_)) for uid_, u in self.db.get("users", {}).items()
                   if u.get("active", True)]
        choices.sort(key=lambda kv: kv[1])
        names = [f"{name} — {ROLES.get(self.db['users'][i].get('role',''), '')}".strip(" —") for i, name in choices]
        names.append("Unassigned (open pool)")
        from PyQt6.QtWidgets import QInputDialog
        picked, ok = QInputDialog.getItem(self, "Assign task", "Assign to:", names, 0, False)
        if not ok:
            return
        if picked == "Unassigned (open pool)":
            target_id, target_name = "", ""
        else:
            idx = names.index(picked)
            target_id, target_name = choices[idx][0], choices[idx][1]
        self._update(task_id, task, {
            "assignedTo": target_id, "assignedToName": target_name,
            "status": "assigned" if target_id else "unassigned",
        }, f"Assigned to {target_name or 'open pool'}")

    def _delete_task(self, task_id: str):
        reply = QMessageBox.question(self, "Delete task", "Delete this task and its history?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            try:
                self.backend.delete_task(task_id)
                self.changed.emit()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, "Error", str(exc))

    def _new_task(self):
        dlg = NewTaskDialog(self.db, self.current_uid, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        user = self.db.get("users", {}).get(self.current_uid, {})
        task = dlg.build_task(self.current_uid, user.get("name", "Admin"))
        try:
            self.backend.save_task(task["id"], task)
            self.changed.emit()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Could not create task", str(exc))
