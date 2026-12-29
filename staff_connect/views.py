"""Timetable grid and Staff management views shared across desktop modes."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QMenu, QMessageBox, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .core import DAYS, ROLES, grid_config, now_iso, slugify, uid
from .ui_style import make_button, make_card, make_label


# ---------------------------------------------------------------------------
# Timetable grid (admin defines class rows & time columns; all staff view it)
# ---------------------------------------------------------------------------

def staff_choices(db: dict) -> list[tuple[str, str]]:
    """All active staff members, sorted by name, for timetable assignment."""
    return sorted(
        (sid, f"{u.get('name', sid)} — {ROLES.get(u.get('role', ''), 'Staff')}")
        for sid, u in db.get("users", {}).items() if u.get("active", True) is not False
    )


class PeriodDialog(QDialog):
    """Assign or edit a period in a class row and time column."""

    def __init__(self, db: dict, current_uid: str, period: dict | None = None,
                 prefill: dict | None = None, parent=None):
        super().__init__(parent)
        self.db = db
        self.current_uid = current_uid
        self.period = period or {}
        self.prefill = prefill or {}
        self.setWindowTitle("Edit period" if period else "Assign period to class & time")
        self.setFixedWidth(470)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)

        grid = grid_config(db)
        form = QFormLayout()
        form.setVerticalSpacing(9)

        self.klass = QComboBox()
        self.klass.setEditable(True)
        self.klass.addItems(grid["classes"])
        self.klass.setCurrentText(
            self.period.get("class") or self.prefill.get("class")
            or (grid["classes"][0] if grid["classes"] else "")
        )
        self.day = QComboBox()
        self.day.addItems(DAYS)
        default_day = self.period.get("day") or self.prefill.get("day") or DAYS[0]
        if default_day in DAYS:
            self.day.setCurrentText(default_day)
        self.start = QLineEdit(self.period.get("start") or self.prefill.get("start") or "08:30")
        self.start.setPlaceholderText("HH:MM")
        self.end = QLineEdit(self.period.get("end") or self.prefill.get("end") or "09:15")
        self.end.setPlaceholderText("HH:MM")
        self.subject = QLineEdit(self.period.get("subject", ""))
        self.subject.setPlaceholderText("e.g. Mathematics")
        self.room = QLineEdit(self.period.get("room", ""))
        self.room.setPlaceholderText("e.g. Room 101")
        self.teacher = QComboBox()
        for sid, label in staff_choices(db):
            self.teacher.addItem(label, sid)
        idx = self.teacher.findData(self.period.get("teacherId") or current_uid)
        if idx >= 0:
            self.teacher.setCurrentIndex(idx)
        form.addRow("Class (row)", self.klass)
        form.addRow("Day", self.day)
        form.addRow("Start time", self.start)
        form.addRow("End time", self.end)
        form.addRow("Subject", self.subject)
        form.addRow("Assigned staff", self.teacher)
        form.addRow("Room", self.room)
        root.addLayout(form)

        presets = QHBoxLayout()
        presets.setSpacing(5)
        for s, e in (("08:30", "09:15"), ("09:20", "10:05"), ("10:20", "11:05"),
                     ("11:30", "12:15"), ("13:30", "14:15"), ("14:30", "15:15")):
            btn = make_button(f"{s}–{e}")
            btn.clicked.connect(lambda _=False, a=s, b=e: self._apply_preset(a, b))
            presets.addWidget(btn)
        presets.addStretch()
        root.addLayout(presets)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _apply_preset(self, start: str, end: str):
        self.start.setText(start)
        self.end.setText(end)

    def _validate(self):
        import re
        if not self.klass.currentText().strip():
            QMessageBox.warning(self, "Missing class", "Enter the class for this row.")
            return
        if not self.subject.text().strip():
            QMessageBox.warning(self, "Missing subject", "Enter a subject or period name.")
            return
        fmt = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
        start, end = self.start.text().strip(), self.end.text().strip()
        if not fmt.fullmatch(start) or not fmt.fullmatch(end) or end <= start:
            QMessageBox.warning(self, "Invalid time", "Enter valid HH:MM times with end after start.")
            return
        if not self.teacher.currentData():
            QMessageBox.warning(self, "Missing staff", "Choose the staff member for this period.")
            return
        self.accept()

    def build_period(self) -> dict:
        return {
            "id": self.period.get("id") or ("tt_" + uid("p")),
            "day": self.day.currentText(),
            "start": self.start.text().strip(),
            "end": self.end.text().strip(),
            "subject": self.subject.text().strip(),
            "class": self.klass.currentText().strip(),
            "room": self.room.text().strip(),
            "teacherId": self.teacher.currentData() or self.current_uid,
            "createdAt": self.period.get("createdAt") or now_iso(),
        }


class SlotDialog(QDialog):
    """Add or edit a time column in the timetable grid."""

    def __init__(self, slot: dict | None = None, parent=None):
        super().__init__(parent)
        self.slot = slot or {}
        self.setWindowTitle("Edit time column" if slot else "Add time column")
        self.setFixedWidth(380)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)
        form = QFormLayout()
        form.setVerticalSpacing(9)
        self.start = QLineEdit(self.slot.get("start", "15:30"))
        self.end = QLineEdit(self.slot.get("end", "16:15"))
        form.addRow("Start time", self.start)
        form.addRow("End time", self.end)
        root.addLayout(form)
        presets = QHBoxLayout()
        presets.setSpacing(5)
        for s, e in (("08:30", "09:15"), ("09:20", "10:05"), ("10:20", "11:05"),
                     ("11:30", "12:15"), ("13:30", "14:15"), ("14:30", "15:15")):
            btn = make_button(f"{s}–{e}")
            btn.clicked.connect(lambda _=False, a=s, b=e: self._apply_preset(a, b))
            presets.addWidget(btn)
        presets.addStretch()
        root.addLayout(presets)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _apply_preset(self, start: str, end: str):
        self.start.setText(start)
        self.end.setText(end)

    def _validate(self):
        import re
        fmt = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
        start, end = self.start.text().strip(), self.end.text().strip()
        if not fmt.fullmatch(start) or not fmt.fullmatch(end) or end <= start:
            QMessageBox.warning(self, "Invalid time", "Enter valid HH:MM times with end after start.")
            return
        self.accept()

    def build_slot(self) -> dict:
        return {"start": self.start.text().strip(), "end": self.end.text().strip()}


class TimetableWidget(QWidget):
    changed = pyqtSignal()

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.db: dict = {}
        self.current_uid = ""
        self.is_admin = False
        self.role = ""
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(12)
        top = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        title_box.addWidget(make_label("Timetable", "headerTitle"))
        title_box.addWidget(make_label("Class rows × timing columns — assigned by the school admin", "headerSub"))
        top.addLayout(title_box, 1)
        self.add_btn = make_button("+ Assign period", accent="true")
        self.add_btn.clicked.connect(self._add_period)
        top.addWidget(self.add_btn)
        self.add_class_btn = make_button("+ Add class")
        self.add_class_btn.clicked.connect(self._add_class)
        top.addWidget(self.add_class_btn)
        self.add_slot_btn = make_button("+ Add time")
        self.add_slot_btn.clicked.connect(self._add_slot)
        top.addWidget(self.add_slot_btn)
        self.staff_combo = QComboBox()
        self.staff_combo.addItem("All staff", "")
        self.staff_combo.currentIndexChanged.connect(self.render)
        top.addWidget(self.staff_combo)
        self.day_combo = QComboBox()
        self.day_combo.addItems(DAYS)
        self.day_combo.currentIndexChanged.connect(self.render)
        top.addWidget(self.day_combo)
        self.mine_check = QCheckBox("My classes only")
        self.mine_check.stateChanged.connect(self.render)
        top.addWidget(self.mine_check)
        root.addLayout(top)

        self.stats = QHBoxLayout()
        self.stats.setSpacing(8)
        self.classes_chip = make_label("Classes: 0", "pill")
        self.slots_chip = make_label("Time slots: 0", "pill")
        self.periods_chip = make_label("Periods: 0", "pill")
        for chip in (self.classes_chip, self.slots_chip, self.periods_chip):
            chip.setStyleSheet(
                "background:#F1F5F9;color:#475569;border-radius:9px;padding:5px 10px;"
                "font-size:11px;font-weight:600;"
            )
            self.stats.addWidget(chip)
        self.stats.addStretch()
        root.addLayout(self.stats)

        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.setStyleSheet(
            "QTableWidget { background:#FFFFFF; border:1px solid #E2E8F0; border-radius:12px;"
            " gridline-color:#EEF2F6; font-size:12px; }"
            "QHeaderView::section { background:#F1F5F9; color:#334155; font-weight:700;"
            " padding:8px 10px; border:0; border-right:1px solid #E2E8F0;"
            " border-bottom:1px solid #E2E8F0; }"
            "QTableWidget::item { padding:8px; border-right:1px solid #EEF2F6;"
            " border-bottom:1px solid #EEF2F6; }"
        )
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.horizontalHeader().sectionClicked.connect(self._slot_header_clicked)
        root.addWidget(self.table, 1)

    @property
    def can_edit(self) -> bool:
        return self.is_admin

    def set_context(self, db: dict, current_uid: str, is_admin: bool):
        self.db = db
        self.current_uid = current_uid
        self.is_admin = is_admin
        self.role = db.get("users", {}).get(current_uid, {}).get("role", "")
        self.add_btn.setVisible(self.can_edit)
        self.add_class_btn.setVisible(self.can_edit)
        self.add_slot_btn.setVisible(self.can_edit)
        self.staff_combo.setVisible(self.can_edit)
        self.mine_check.setVisible(not self.can_edit)
        if self.can_edit:
            current = self.staff_combo.currentData()
            self.staff_combo.blockSignals(True)
            self.staff_combo.clear()
            self.staff_combo.addItem("All staff", "")
            for sid, label in staff_choices(db):
                self.staff_combo.addItem(label, sid)
            idx = self.staff_combo.findData(current)
            if idx >= 0:
                self.staff_combo.setCurrentIndex(idx)
            self.staff_combo.blockSignals(False)
        self.render()

    def _visible(self) -> list[tuple[str, dict]]:
        day = self.day_combo.currentText()
        mine = not self.can_edit and self.mine_check.isChecked()
        staff = self.staff_combo.currentData() if self.can_edit else ""
        items = [(pid, p) for pid, p in self.db.get("timetable", {}).items()
                 if p.get("day") == day
                 and (not mine or p.get("teacherId") == self.current_uid)
                 and (not staff or p.get("teacherId") == staff)]
        return sorted(items, key=lambda kv: (kv[1].get("start", ""), kv[1].get("class", "")))

    def render(self):
        grid = grid_config(self.db)
        classes, slots = grid["classes"], grid["slots"]
        day = self.day_combo.currentText()
        staff_filter = self.staff_combo.currentData() if self.can_edit else ""
        mine_only = not self.can_edit and self.mine_check.isChecked()
        items = self._visible()
        self.classes_chip.setText(f"Classes: {len(classes)}")
        self.slots_chip.setText(f"Time slots: {len(slots)}")
        self.periods_chip.setText(f"Periods ({day}): {len(items)}")

        self.table.blockSignals(True)
        self.table.clear()
        self.table.setRowCount(len(classes))
        self.table.setColumnCount(len(slots) + 1)
        self.table.setHorizontalHeaderLabels(["Class / Time"] + [f"{s['start']} – {s['end']}" for s in slots])
        self.table.setVerticalHeaderLabels(classes)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for c in range(1, len(slots) + 1):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        by_cell = {(p.get("class", ""), p.get("start", ""), p.get("end", "")): (pid, p)
                   for pid, p in self.db.get("timetable", {}).items() if p.get("day") == day}

        for r, klass in enumerate(classes):
            key_item = QTableWidgetItem(klass)
            font = QFont()
            font.setBold(True)
            key_item.setFont(font)
            key_item.setBackground(QColor("#F8FAFC"))
            key_item.setData(Qt.ItemDataRole.UserRole, {"kind": "class", "name": klass, "row": r})
            self.table.setItem(r, 0, key_item)
            for c, slot in enumerate(slots, start=1):
                hit = by_cell.get((klass, slot["start"], slot["end"]))
                item = QTableWidgetItem()
                if hit:
                    pid, p = hit
                    staff_name = self.db.get("users", {}).get(p.get("teacherId", ""), {}).get("name", "Unassigned")
                    parts = [p.get("subject", "Period"), staff_name, p.get("room", "")]
                    item.setText("\n".join(x for x in parts if x))
                    item.setToolTip(
                        f"{day} · {slot['start']}–{slot['end']}\nClass: {klass}\n"
                        f"Subject: {p.get('subject', '')}\nStaff: {staff_name}\nRoom: {p.get('room', '')}"
                    )
                    own = p.get("teacherId") == self.current_uid
                    item.setBackground(QColor("#DBEAFE" if own else "#FEF3C7"))
                    item.setForeground(QColor("#1E3A8A" if own else "#78350F"))
                    dim = bool((staff_filter and p.get("teacherId") != staff_filter)
                               or (mine_only and not own))
                    if dim:
                        item.setForeground(QColor("#94A3B8"))
                    item.setData(Qt.ItemDataRole.UserRole, {"kind": "period", "id": pid, "period": p})
                else:
                    item.setText("+" if self.can_edit else "—")
                    item.setForeground(QColor("#94A3B8"))
                    item.setData(Qt.ItemDataRole.UserRole, {
                        "kind": "empty", "class": klass, "day": day,
                        "start": slot["start"], "end": slot["end"],
                    })
                self.table.setItem(r, c, item)
        self.table.resizeRowsToContents()
        for r in range(len(classes)):
            self.table.setRowHeight(r, max(74, self.table.rowHeight(r)))
        self.table.blockSignals(False)

    def _cell_clicked(self, row: int, col: int):
        item = self.table.item(row, col)
        meta = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not meta or not self.can_edit:
            return
        if meta["kind"] == "class":
            self._class_menu(meta["name"], row)
        elif meta["kind"] == "empty":
            self._add_period(prefill={"class": meta["class"], "day": meta["day"],
                                      "start": meta["start"], "end": meta["end"]})
        elif meta["kind"] == "period":
            self._edit_period(meta["period"])

    def _slot_header_clicked(self, col: int):
        if not self.can_edit or col < 1:
            return
        slots = grid_config(self.db)["slots"]
        index = col - 1
        if index >= len(slots):
            return
        menu = QMenu(self)
        menu.addAction("Edit time", lambda: self._edit_slot(index))
        menu.addAction("Delete time column", lambda: self._delete_slot(index))
        menu.exec(self.table.horizontalHeader().mapToGlobal(
            QPoint(self.table.horizontalHeader().sectionViewportPosition(col) + 40, 20)))

    def _class_menu(self, klass: str, row: int):
        menu = QMenu(self)
        menu.addAction("Rename class", lambda: self._rename_class(row))
        menu.addAction("Delete class row", lambda: self._delete_class(klass))
        menu.exec(self.table.viewport().mapToGlobal(
            QPoint(self.table.columnViewportPosition(0) + 60, self.table.rowViewportPosition(row) + 20)))

    def _save_grid(self, grid: dict, message: str = "Timetable grid updated."):
        try:
            self.backend.save_timetable_grid(grid)
            self.changed.emit()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Could not update timetable grid", str(exc))

    def _add_class(self):
        if not self.can_edit:
            return
        name, ok = QInputDialog.getText(self, "Add class row", "Class name (e.g. Grade 11 A):")
        name = name.strip()
        if not ok or not name:
            return
        grid = grid_config(self.db)
        if name in grid["classes"]:
            QMessageBox.information(self, "Already exists", "That class row already exists.")
            return
        grid["classes"] = [*grid["classes"], name]
        self._save_grid(grid, "Class row added.")

    def _rename_class(self, row: int):
        grid = grid_config(self.db)
        old = grid["classes"][row]
        name, ok = QInputDialog.getText(self, "Rename class row", "Class name:", text=old)
        name = name.strip()
        if not ok or not name or name == old:
            return
        grid["classes"][row] = name
        for pid, p in self.db.get("timetable", {}).items():
            if p.get("class") == old:
                try:
                    self.backend.save_period(pid, {**p, "class": name})
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.critical(self, "Could not rename class", str(exc))
                    return
        self._save_grid(grid, "Class row renamed.")

    def _delete_class(self, klass: str):
        reply = QMessageBox.question(
            self, "Delete class row", f'Delete "{klass}" and all periods scheduled for it?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        grid = grid_config(self.db)
        for pid, p in list(self.db.get("timetable", {}).items()):
            if p.get("class") == klass:
                try:
                    self.backend.delete_period(pid)
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.critical(self, "Could not delete period", str(exc))
                    return
        grid["classes"] = [c for c in grid["classes"] if c != klass]
        self._save_grid(grid, "Class row removed.")

    def _add_slot(self):
        if not self.can_edit:
            return
        dlg = SlotDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        grid = grid_config(self.db)
        slot = dlg.build_slot()
        grid["slots"] = sorted([*grid["slots"], slot], key=lambda s: s["start"])
        self._save_grid(grid, "Time column added.")

    def _edit_slot(self, index: int):
        grid = grid_config(self.db)
        old = grid["slots"][index]
        dlg = SlotDialog(old, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        slot = dlg.build_slot()
        if slot == old:
            return
        for pid, p in list(self.db.get("timetable", {}).items()):
            if p.get("start") == old["start"] and p.get("end") == old["end"]:
                try:
                    self.backend.save_period(pid, {**p, **slot})
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.critical(self, "Could not update time column", str(exc))
                    return
        grid["slots"][index] = slot
        grid["slots"].sort(key=lambda s: s["start"])
        self._save_grid(grid, "Time column updated.")

    def _delete_slot(self, index: int):
        grid = grid_config(self.db)
        slot = grid["slots"][index]
        reply = QMessageBox.question(
            self, "Delete time column",
            f'Delete {slot["start"]}–{slot["end"]} and all periods in it?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        for pid, p in list(self.db.get("timetable", {}).items()):
            if p.get("start") == slot["start"] and p.get("end") == slot["end"]:
                try:
                    self.backend.delete_period(pid)
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.critical(self, "Could not delete period", str(exc))
                    return
        grid["slots"].pop(index)
        self._save_grid(grid, "Time column removed.")

    def _add_period(self, prefill: dict | None = None):
        if not self.can_edit:
            return
        dlg = PeriodDialog(self.db, self.current_uid, prefill=prefill, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._save(dlg.build_period())

    def _edit_period(self, period: dict):
        dlg = PeriodDialog(self.db, self.current_uid, period, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._save(dlg.build_period())

    def _delete_period(self, pid: str):
        reply = QMessageBox.question(self, "Delete period", "Remove this period from the timetable?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            if hasattr(self.backend, "delete_period"):
                self.backend.delete_period(pid)
            else:
                from .storage import BackendError
                raise BackendError("Timetable deletion is not supported in this mode")
            self.changed.emit()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Could not delete period", str(exc))

    def _save(self, period: dict):
        try:
            grid = grid_config(self.db)
            changed = False
            if period["class"] not in grid["classes"]:
                grid["classes"] = [*grid["classes"], period["class"]]
                changed = True
            slot = {"start": period["start"], "end": period["end"]}
            if slot not in grid["slots"]:
                grid["slots"] = sorted([*grid["slots"], slot], key=lambda s: s["start"])
                changed = True
            if changed and hasattr(self.backend, "save_timetable_grid"):
                self.backend.save_timetable_grid(grid)
            if hasattr(self.backend, "save_period"):
                self.backend.save_period(period["id"], period)
            else:
                from .storage import BackendError
                raise BackendError("Timetable saving is not supported in this mode")
            self.changed.emit()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Could not save period", str(exc))


# ---------------------------------------------------------------------------
# Staff management (admin only)
# ---------------------------------------------------------------------------

class StaffDialog(QDialog):
    def __init__(self, db: dict, backend, user_id: str = "", parent=None):
        super().__init__(parent)
        self.db = db
        self.backend = backend
        self.user_id = user_id
        self.existing = db.get("users", {}).get(user_id, {})
        self.hosted = getattr(backend, "mode", "") == "hosted"
        self.setWindowTitle("Edit staff member" if user_id else "Add staff member")
        self.setFixedWidth(460)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)

        form = QFormLayout()
        form.setVerticalSpacing(9)
        self.name = QLineEdit(self.existing.get("name", ""))
        self.name.setPlaceholderText("Full name")
        self.dept = QComboBox()
        self.dept.addItem("Unassigned", "")
        for did, dept in sorted(db.get("departments", {}).items(), key=lambda kv: kv[1].get("name", "")):
            self.dept.addItem(dept.get("name", did), did)
        idx = self.dept.findData(self.existing.get("department", ""))
        if idx >= 0:
            self.dept.setCurrentIndex(idx)
        self.role = QComboBox()
        for key, label in ROLES.items():
            self.role.addItem(label, key)
        idx = self.role.findData(self.existing.get("role", "teacher"))
        if idx >= 0:
            self.role.setCurrentIndex(idx)
        form.addRow("Full name", self.name)
        form.addRow("Department", self.dept)
        form.addRow("Job role", self.role)

        if self.hosted:
            self.username = QLineEdit(self.existing.get("username", ""))
            self.username.setPlaceholderText("Used to sign in on phone / PC")
            self.password = QLineEdit()
            self.password.setEchoMode(QLineEdit.EchoMode.Password)
            self.password.setPlaceholderText("Leave blank to keep current password" if user_id else "At least 4 characters")
            form.addRow("Login username", self.username)
            form.addRow("New password" if user_id else "Password", self.password)

        self.active = QCheckBox("Active staff member")
        self.active.setChecked(self.existing.get("active", True) is not False)
        form.addRow("", self.active)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _validate(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Missing name", "Enter the staff member's full name.")
            return
        if self.hosted and (not self.username.text().strip() or len(self.username.text().strip()) < 2):
            QMessageBox.warning(self, "Missing username", "Enter a login username (at least 2 characters).")
            return
        if self.hosted and not self.user_id and len(self.password.text()) < 4:
            QMessageBox.warning(self, "Missing password", "Enter a password of at least 4 characters.")
            return
        if self.hosted and self.user_id and self.password.text() and len(self.password.text()) < 4:
            QMessageBox.warning(self, "Short password", "Use at least 4 characters for the new password.")
            return
        self.accept()

    def save(self) -> str:
        details = {
            "name": self.name.text().strip(),
            "department": self.dept.currentData(),
            "role": self.role.currentData(),
            "active": self.active.isChecked(),
        }
        username = self.username.text().strip() if self.hosted else ""
        password = self.password.text() if self.hosted else ""
        if self.user_id:
            self.backend.save_user(self.user_id, details)
            if self.hosted and (username != (self.existing.get("username") or "") or password):
                self.backend.set_credentials(self.user_id, username, password)
            return self.user_id
        if self.hosted:
            new_id = "usr_" + slugify(username)
            if new_id in self.db.get("users", {}):
                raise ValueError("That login username is already assigned to another staff member")
            self.backend.save_user(new_id, {**details, "createdAt": now_iso(),
                                            "username": username, "password": password})
            return new_id
        if getattr(self.backend, "mode", "") == "firebase":
            new_id, ok = QInputDialog.getText(self, "Firebase UID", "Firebase Auth UID:")
            if not ok or not new_id.strip():
                raise ValueError("A Firebase Auth UID is required")
            new_id = new_id.strip()
        else:
            new_id = "usr_" + uid("s")
        self.backend.save_user(new_id, {**details, "email": "", "createdAt": now_iso()})
        return new_id


class StaffWidget(QWidget):
    changed = pyqtSignal()

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.db: dict = {}
        self.current_uid = ""
        self.is_admin = False
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(12)
        top = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        title_box.addWidget(make_label("Manage Staff", "headerTitle"))
        title_box.addWidget(make_label("All staff, roles, departments and sign-in logins", "headerSub"))
        top.addLayout(title_box, 1)
        self.add_btn = make_button("+ Add staff", accent="true")
        self.add_btn.clicked.connect(self._add_staff)
        top.addWidget(self.add_btn)
        root.addLayout(top)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name or username…")
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(self.render)
        filters.addWidget(self.search)
        self.dept_filter = QComboBox()
        self.dept_filter.addItem("All departments", "")
        self.dept_filter.currentIndexChanged.connect(self.render)
        filters.addWidget(self.dept_filter)
        self.role_filter = QComboBox()
        self.role_filter.addItem("All roles", "")
        for key, label in ROLES.items():
            self.role_filter.addItem(label, key)
        self.role_filter.currentIndexChanged.connect(self.render)
        filters.addWidget(self.role_filter)
        filters.addStretch()
        root.addLayout(filters)

        self.stats = QHBoxLayout()
        self.stats.setSpacing(8)
        self.chips = {}
        for key in ("total", "active", "admins", "departments"):
            chip = make_label("", "pill")
            chip.setStyleSheet(
                "background:#F1F5F9;color:#475569;border-radius:9px;padding:5px 10px;"
                "font-size:11px;font-weight:600;"
            )
            self.chips[key] = chip
            self.stats.addWidget(chip)
        self.stats.addStretch()
        root.addLayout(self.stats)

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

    def set_context(self, db: dict, current_uid: str, is_admin: bool):
        self.db = db
        self.current_uid = current_uid
        self.is_admin = is_admin
        self.setVisible(is_admin)
        if not is_admin:
            return
        current_dept = self.dept_filter.currentData()
        self.dept_filter.blockSignals(True)
        self.dept_filter.clear()
        self.dept_filter.addItem("All departments", "")
        for did, dept in sorted(db.get("departments", {}).items(), key=lambda kv: kv[1].get("name", "")):
            self.dept_filter.addItem(dept.get("name", did), did)
        idx = self.dept_filter.findData(current_dept)
        if idx >= 0:
            self.dept_filter.setCurrentIndex(idx)
        self.dept_filter.blockSignals(False)
        self.render()

    def _visible(self):
        q = self.search.text().strip().lower()
        dept = self.dept_filter.currentData() or ""
        role = self.role_filter.currentData() or ""
        items = []
        for sid, user in self.db.get("users", {}).items():
            if dept and user.get("department") != dept:
                continue
            if role and user.get("role") != role:
                continue
            if q and q not in " ".join(str(user.get(k, "")) for k in ("name", "username", "email")).lower() and q not in sid.lower():
                continue
            items.append((sid, user))
        return sorted(items, key=lambda kv: str(kv[1].get("name", kv[0])).lower())

    def render(self):
        if not self.is_admin:
            return
        users = self.db.get("users", {})
        self.chips["total"].setText(f"Total staff: {len(users)}")
        self.chips["active"].setText(f"Active: {sum(1 for u in users.values() if u.get('active', True) is not False)}")
        self.chips["admins"].setText(f"Admins: {sum(1 for uid_, u in users.items() if self.db.get('adminUids', {}).get(uid_) or u.get('role') == 'admin')}")
        self.chips["departments"].setText(f"Departments: {len(self.db.get('departments', {}))}")
        items = self._visible()
        near_top = self.scroll.verticalScrollBar().value() <= 40
        while self.cards_lay.count() > 1:
            item = self.cards_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        if not items:
            empty = make_label("No staff match this filter.", "emptyHint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.cards_lay.insertWidget(0, empty)
        for sid, user in items:
            self.cards_lay.insertWidget(self.cards_lay.count() - 1, self._card(sid, user))
        if near_top:
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(20, lambda: self.scroll.verticalScrollBar().setValue(0))

    def _card(self, sid: str, user: dict) -> QWidget:
        card = make_card()
        card.setStyleSheet(
            "QFrame { background:#FFFFFF; border:1px solid #E2E8F0; border-radius:11px; }"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(6)
        top = QHBoxLayout()
        admin = bool(self.db.get("adminUids", {}).get(sid))
        disabled = user.get("active", True) is False
        top.addWidget(make_label(user.get("name", sid), "headerTitle"))
        role = make_label(ROLES.get(user.get("role", ""), user.get("role", "Staff")), "pill")
        role.setStyleSheet("background:#EFF6FF;color:#1E40AF;border-radius:9px;padding:3px 9px;font-size:10px;font-weight:700;")
        top.addWidget(role)
        if admin:
            badge = make_label("Admin", "pill")
            badge.setStyleSheet("background:#FEF3C7;color:#B45309;border-radius:9px;padding:3px 9px;font-size:10px;font-weight:700;")
            top.addWidget(badge)
        if disabled:
            badge = make_label("Disabled", "pill")
            badge.setStyleSheet("background:#F1F5F9;color:#64748B;border-radius:9px;padding:3px 9px;font-size:10px;font-weight:700;")
            top.addWidget(badge)
        top.addStretch()
        lay.addLayout(top)
        dept = self.db.get("departments", {}).get(user.get("department", ""), {}).get("name", "Unassigned")
        meta = f"{dept}" + (f"  •  login: {user.get('username')}" if user.get("username") else "")
        if user.get("email"):
            meta += f"  •  {user['email']}"
        lay.addWidget(make_label(meta, "headerSub", word_wrap=True))
        actions = QHBoxLayout()
        actions.setSpacing(7)
        edit = make_button("Edit")
        edit.clicked.connect(lambda: self._edit_staff(sid))
        grant = make_button("Revoke admin" if admin else "Grant admin")
        grant.clicked.connect(lambda: self._toggle_admin(sid, not admin))
        toggle = make_button("Enable" if disabled else "Disable")
        toggle.clicked.connect(lambda: self._toggle_active(sid, disabled))
        remove = make_button("Remove", danger="true")
        remove.clicked.connect(lambda: self._remove_staff(sid))
        for btn in (edit, grant, toggle, remove):
            actions.addWidget(btn)
        actions.addStretch()
        lay.addLayout(actions)
        return card

    def _run(self, fn, action: str):
        try:
            fn()
            self.changed.emit()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, action, str(exc))

    def _add_staff(self):
        dlg = StaffDialog(self.db, self.backend, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._run(dlg.save, "Could not add staff")

    def _edit_staff(self, sid: str):
        dlg = StaffDialog(self.db, self.backend, sid, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._run(dlg.save, "Could not update staff")

    def _toggle_admin(self, sid: str, enabled: bool):
        if not hasattr(self.backend, "set_admin_flag"):
            self._run(lambda: self.backend.save_user(sid, {"isAdmin": enabled}), "Could not change admin access")
        else:
            self._run(lambda: self.backend.set_admin_flag(sid, enabled), "Could not change admin access")

    def _toggle_active(self, sid: str, active: bool):
        self._run(lambda: self.backend.save_user(sid, {"active": active}), "Could not update staff")

    def _remove_staff(self, sid: str):
        name = self.db.get("users", {}).get(sid, {}).get("name", sid)
        reply = QMessageBox.question(self, "Remove staff", f"Remove {name} from the staff list?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._run(lambda: self.backend.delete_user(sid), "Could not remove staff")
