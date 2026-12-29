"""Shared data model, helpers, and demo seed for Staff Connect."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import uuid
from datetime import datetime, timezone

APP_NAME = "Staff Connect"
DEMO_ADMIN_CODE = "ADMIN123"
HOSTED_URL = "https://staff-connect-bv7i.onrender.com"
CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.json")

PROFILES = [
    {"id": "front_desk", "label": "Front Desk"},
    {"id": "office", "label": "Office & Admin"},
    {"id": "teacher", "label": "Teacher"},
    {"id": "non_teaching", "label": "Non-Teaching Staff"},
    {"id": "transport", "label": "Transport"},
    {"id": "security", "label": "Security"},
]

DEPARTMENT_COLORS = [
    "#4F46E5", "#0EA5E9", "#10B981", "#F59E0B",
    "#EF4444", "#8B5CF6", "#EC4899", "#14B8A6",
]

# Roles from the School Administration App prototype
ROLES = {
    "admin": "Admin / Front Desk",
    "front_desk": "Front Desk",
    "coordinator": "Coordinator / Principal",
    "teacher": "Teacher",
    "non_teaching": "Non-Teaching Staff",
    "peon": "Peon / Runner",
    "gate": "Gate Security",
}

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
DEFAULT_TIME_SLOTS = [
    ("08:30", "09:15"), ("09:20", "10:05"), ("10:20", "11:05"),
    ("11:30", "12:15"), ("13:30", "14:15"), ("14:30", "15:15"),
]


def grid_config(db: dict) -> dict:
    """Class rows and time-slot columns that define the timetable grid."""
    grid = (db.get("settings", {}) or {}).get("timetableGrid") or {}
    classes = [str(c).strip() for c in grid.get("classes", []) if str(c).strip()]
    if not classes:
        classes = sorted({str(p.get("class", "")).strip() for p in db.get("timetable", {}).values()
                          if p.get("class")}) or ["Grade 9 A", "Grade 10 A"]
    slots = [
        {"start": str(s["start"]), "end": str(s["end"])}
        for s in grid.get("slots", [])
        if isinstance(s, dict) and s.get("start") and s.get("end")
    ]
    if not slots:
        slots = [{"start": a, "end": b} for a, b in DEFAULT_TIME_SLOTS]
    return {"classes": classes, "slots": slots}

TASK_TYPES = [
    "Call a student",
    "Deliver file / circular",
    "Escort visitor",
    "Carry materials",
    "Other",
]

TASK_STATUSES = {
    "unassigned": "Unassigned",
    "assigned": "Assigned",
    "accepted": "Accepted",
    "in_progress": "In progress",
    "done": "Done",
    "issue": "Issue reported",
}

STATUS_COLORS = {
    "unassigned": "#64748B",
    "assigned": "#F59E0B",
    "accepted": "#0EA5E9",
    "in_progress": "#6366F1",
    "done": "#10B981",
    "issue": "#EF4444",
}


def make_task(
    title: str,
    created_by: str,
    created_by_name: str,
    assigned_to: str = "",
    assigned_to_name: str = "",
    task_type: str = "Other",
    details: str = "",
    location: str = "",
    priority: str = "normal",
) -> dict:
    stamp = now_iso()
    return {
        "id": uid("task"),
        "title": title.strip(),
        "details": details.strip(),
        "type": task_type,
        "location": location.strip(),
        "priority": priority,
        "createdBy": created_by,
        "createdByName": created_by_name,
        "assignedTo": assigned_to,
        "assignedToName": assigned_to_name,
        "status": "assigned" if assigned_to else "unassigned",
        "createdAt": stamp,
        "updatedAt": stamp,
        "acceptedAt": "",
        "completedAt": "",
        "history": [{"at": stamp, "by": created_by, "byName": created_by_name, "action": "created", "text": "Task created"}],
    }


def can_create_task(role: str, is_admin: bool = False) -> bool:
    return is_admin or role in ("admin", "front_desk", "coordinator")


def can_assign_task(role: str, is_admin: bool = False) -> bool:
    return is_admin or role in ("admin", "front_desk", "coordinator")


def can_change_status(task: dict, user_id: str, role: str, is_admin: bool = False) -> bool:
    if is_admin or role == "coordinator":
        return True
    return role == "peon" and task.get("assignedTo") == user_id


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def uid(prefix: str = "id") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or uid("item")


def hash_code(code: str, salt: str | None = None) -> dict:
    """PBKDF2 hash for the shared admin secret code."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), bytes.fromhex(salt), 120_000).hex()
    return {"salt": salt, "hash": digest}


def verify_code(code: str, meta: dict | None) -> bool:
    if not isinstance(meta, dict) or not meta.get("salt") or not meta.get("hash"):
        return False
    expected = hash_code(code, meta["salt"])["hash"]
    return hmac.compare_digest(expected, meta["hash"])


DB_VERSION = 2


def empty_db() -> dict:
    return {
        "version": DB_VERSION,
        "settings": {"schoolName": "School Staff", "adminCode": None, "adminConfigured": False},
        "adminUids": {},
        "departments": {},
        "users": {},
        "channels": {},
        "messages": {},
        "dms": {},
        "dmMessages": {},
        "tasks": {},
        "timetable": {},
    }


def demo_seed() -> dict:
    """Seed data used in offline demo mode (also useful as a Firebase starter)."""
    db = empty_db()
    db["settings"]["schoolName"] = "Greenwood School"
    db["settings"]["adminCode"] = hash_code(DEMO_ADMIN_CODE)
    db["settings"]["adminConfigured"] = True

    admin_id = "usr_admin"
    # (user_id, name, department_id, job_role)
    staff = [
        (admin_id, "You (Admin)", "dept_office", "admin"),
        ("usr_coord", "Mrs. Nair (Coordinator)", "dept_office", "coordinator"),
        ("usr_office", "Mr. Patel (Front Desk)", "dept_office", "front_desk"),
        ("usr_math", "Ms. Rivera", "dept_math", "teacher"),
        ("usr_sci", "Mr. Okafor", "dept_science", "teacher"),
        ("usr_eng", "Mrs. Chen", "dept_english", "teacher"),
        ("usr_it", "Mr. Brooks", "dept_it", "teacher"),
        ("usr_support", "Ms. Joseph (Support Staff)", "dept_office", "non_teaching"),
        ("usr_peon1", "Ravi (Peon)", "", "peon"),
        ("usr_peon2", "Suresh (Runner)", "", "peon"),
        ("usr_gate", "Gate Officer", "", "gate"),
    ]
    db["adminUids"] = {admin_id: True}

    departments = [
        ("dept_math", "Mathematics", "#4F46E5", "Math department staff"),
        ("dept_science", "Science", "#0EA5E9", "Science labs and faculty"),
        ("dept_english", "English", "#10B981", "English and literature"),
        ("dept_office", "Administration", "#F59E0B", "Front office and leadership"),
        ("dept_it", "IT", "#8B5CF6", "Technology and support"),
    ]
    for did, name, color, desc in departments:
        db["departments"][did] = {
            "name": name, "color": color, "description": desc, "createdAt": now_iso()
        }

    for user_id, name, dept_id, job_role in staff:
        db["users"][user_id] = {
            "name": name,
            "email": "",
            "department": dept_id,
            "role": job_role,
            "active": True,
            "createdAt": now_iso(),
        }

    channels = [
        ("ch_general", "All Staff", "all", "discussion", "School-wide staff discussion"),
        ("ch_announcements", "School Announcements", "all", "announcement", "Official notices from administration"),
        ("ch_math", "Mathematics", "dept_math", "discussion", "Math department chat"),
        ("ch_science", "Science", "dept_science", "discussion", "Science department chat"),
        ("ch_english", "English", "dept_english", "discussion", "English department chat"),
        ("ch_office", "Administration", "dept_office", "discussion", "Administration team chat"),
        ("ch_it", "IT", "dept_it", "discussion", "IT team chat"),
        ("ch_math_notice", "Math Notices", "dept_math", "announcement", "Announcements for Mathematics"),
    ]
    for cid, name, dept, ctype, desc in channels:
        db["channels"][cid] = {
            "name": name, "department": dept, "type": ctype,
            "description": desc, "createdAt": now_iso(),
        }

    def msg(channel_id: str, sender_id: str, text: str, pinned: bool = False) -> None:
        mid = uid("msg")
        sender = db["users"][sender_id]["name"]
        db["messages"].setdefault(channel_id, {})[mid] = {
            "text": text, "senderId": sender_id, "senderName": sender,
            "createdAt": now_iso(), "pinned": pinned,
        }

    msg("ch_announcements", admin_id,
        "Welcome to Staff Connect! Please check department channels daily for updates.", True)
    msg("ch_announcements", admin_id,
        "Staff meeting this Friday at 3:30 PM in the conference room.")
    msg("ch_general", admin_id, "Good morning everyone — happy to have the whole team here.")
    msg("ch_general", "usr_math", "Morning! The new term timetable is now posted in the office.")
    msg("ch_general", "usr_sci", "Thanks for the update. Lab supplies for next week have arrived.")
    msg("ch_math", "usr_math", "Reminder: department planning happens after school on Tuesday.")
    msg("ch_math", admin_id, "Thanks Ms. Rivera, I'll be there.")
    msg("ch_math_notice", admin_id, "Math textbooks for Grade 9 will be distributed Monday.", True)
    msg("ch_science", "usr_sci", "Please label all lab kits with your class period.")
    msg("ch_office", "usr_office", "Substitute teacher list has been updated for next week.")
    msg("ch_it", "usr_it", "Classroom projectors: report any issues in this channel.")

    dm_id = "dm_1"
    db["dms"][dm_id] = {
        "participants": [admin_id, "usr_math"], "createdAt": now_iso()
    }
    db["dmMessages"].setdefault(dm_id, {})[uid("msg")] = {
        "text": "Hi! Could you cover my playground duty on Thursday?",
        "senderId": admin_id, "senderName": "You (Admin)", "createdAt": now_iso(),
    }
    db["dmMessages"][dm_id][uid("msg")] = {
        "text": "Of course, no problem at all.",
        "senderId": "usr_math", "senderName": "Ms. Rivera", "createdAt": now_iso(),
    }

    # MVP 1: sample peon/runner dispatch tasks
    def task(title, assigned_to, task_type, details, location, status, priority="normal"):
        t = make_task(title, admin_id, "You (Admin)", assigned_to,
                      db["users"].get(assigned_to, {}).get("name", ""),
                      task_type, details, location, priority)
        t["status"] = status
        t["acceptedAt"] = now_iso() if status in ("accepted", "in_progress", "done") else ""
        t["completedAt"] = now_iso() if status == "done" else ""
        t["history"].append({
            "at": now_iso(), "by": assigned_to,
            "byName": db["users"].get(assigned_to, {}).get("name", ""),
            "action": status, "text": f"Status: {TASK_STATUSES.get(status, status)}",
        })
        db["tasks"][t["id"]] = t

    task("Call Aarav Sharma to the front office", "usr_peon1", "Call a student",
         "Parent is waiting at reception.", "Class 7B", "assigned", "urgent")
    task("Deliver Grade 9 circular to staff room", "usr_peon2", "Deliver file / circular",
         "Signed circulars for all Grade 9 teachers.", "Staff Room", "accepted")
    task("Carry science lab kits to Room 204", "usr_peon1", "Carry materials",
         "Two boxes, handle with care.", "Science Lab", "in_progress")
    task("Escort visitor to Principal's office", "usr_peon2", "Escort visitor",
         "Visitor has an appointment at 11 AM.", "Main Gate", "done")

    # Sample weekly timetable for admins and teachers
    periods = [
        ("Monday", "08:30", "09:15", "Mathematics", "Grade 9 A", "usr_math", "Room 101"),
        ("Monday", "09:20", "10:05", "English", "Grade 8 B", "usr_eng", "Room 103"),
        ("Monday", "10:20", "11:05", "Science", "Grade 10 A", "usr_sci", "Science Lab"),
        ("Tuesday", "08:30", "09:15", "Science", "Grade 9 A", "usr_sci", "Science Lab"),
        ("Tuesday", "09:20", "10:05", "Mathematics", "Grade 10 B", "usr_math", "Room 101"),
        ("Wednesday", "08:30", "09:15", "English", "Grade 9 A", "usr_eng", "Room 103"),
        ("Wednesday", "10:20", "11:05", "IT", "Grade 8 A", "usr_it", "Computer Lab"),
        ("Thursday", "09:20", "10:05", "Mathematics", "Grade 8 B", "usr_math", "Room 101"),
        ("Friday", "08:30", "09:15", "Science", "Grade 8 A", "usr_sci", "Science Lab"),
        ("Friday", "10:20", "11:05", "IT", "Grade 9 B", "usr_it", "Computer Lab"),
    ]
    for day, start, end, subject, klass, teacher_id, room in periods:
        tid = "tt_" + uid("p").replace("p_", "")
        db["timetable"][tid] = {
            "id": tid, "day": day, "start": start, "end": end,
            "subject": subject, "class": klass, "teacherId": teacher_id,
            "room": room, "createdAt": now_iso(),
        }
    db["settings"]["timetableGrid"] = {
        "classes": sorted({p[4] for p in periods}),
        "slots": [{"start": a, "end": b} for a, b in DEFAULT_TIME_SLOTS],
    }

    return db


def starter_structure() -> tuple[dict, dict]:
    """Default departments and channels for a fresh Firebase school."""
    seed = demo_seed()
    return seed["departments"], seed["channels"]


def load_config() -> dict:
    default = {
        "mode": "hosted",
        "hostedUrl": HOSTED_URL,
        "firebase": {"apiKey": "", "databaseURL": "", "projectId": ""},
        "schoolName": "School Staff",
    }
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            default.update(data if isinstance(data, dict) else {})
            fb = default.get("firebase")
            if not isinstance(fb, dict):
                default["firebase"] = {"apiKey": "", "databaseURL": "", "projectId": ""}
        except (OSError, ValueError):
            pass
    return default


def save_config(config: dict) -> None:
    with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
        json.dump(config, handle, indent=2, ensure_ascii=False)
