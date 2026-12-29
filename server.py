"""Shared web server for hosting Staff Connect as a live multi-device web app.

Serves the mobile web client and a small REST API backed by one shared database
(local JSON file, or PostgreSQL when DATABASE_URL is set — as on Render), so
phones and PCs see each other's messages and task updates within ~3 seconds.

Run locally:  python server.py
Deploy on Render: use render.yaml (Blueprint) — it provisions Postgresql + web.
"""

from __future__ import annotations

import copy
import json
import os
import secrets
import threading

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from staff_connect.core import (
    APP_NAME, DAYS, DB_VERSION, DEMO_ADMIN_CODE, ROLES, TASK_STATUSES, can_assign_task,
    can_change_status, can_create_task, demo_seed, empty_db, hash_code, now_iso,
    verify_code,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "hosted_db.json")
ADMIN_CODE = os.environ.get("STAFF_ADMIN_CODE") or DEMO_ADMIN_CODE

# Profile cards shown on the landing page. Each profile maps to staff roles.
PROFILES = [
    {"id": "front_desk", "label": "Front Desk", "icon": "🛎️", "color": "#F59E0B",
     "desc": "Reception, visitors and calls", "roles": ["front_desk"]},
    {"id": "office", "label": "Office & Admin", "icon": "🏢", "color": "#4F46E5",
     "desc": "Coordinator, office staff and admin", "roles": ["admin", "coordinator"]},
    {"id": "teacher", "label": "Teacher", "icon": "📚", "color": "#10B981",
     "desc": "Faculty and department staff", "roles": ["teacher"]},
    {"id": "non_teaching", "label": "Non-Teaching Staff", "icon": "🧰", "color": "#8B5CF6",
     "desc": "Support, clerical and campus staff", "roles": ["non_teaching", "front_desk", "peon", "gate", "coordinator"]},
    {"id": "transport", "label": "Transport", "icon": "🚶", "color": "#0EA5E9",
     "desc": "Peon, runner and dispatch", "roles": ["peon"]},
    {"id": "security", "label": "Security", "icon": "🛡️", "color": "#EF4444",
     "desc": "Gate security and campus safety", "roles": ["gate"]},
]
PROFILE_BY_ID = {p["id"]: p for p in PROFILES}

# Starter credentials; the admin can change or replace these from the Staff panel.
DEFAULT_CREDENTIALS = {
    "usr_office": ("frontdesk", "office123"),
    "usr_coord": ("office", "office123"),
    "usr_math": ("teacher1", "teacher123"),
    "usr_sci": ("teacher2", "teacher123"),
    "usr_eng": ("teacher3", "teacher123"),
    "usr_it": ("teacher4", "teacher123"),
    "usr_support": ("support", "support123"),
    "usr_peon1": ("transport", "transport123"),
    "usr_peon2": ("suresh", "transport123"),
    "usr_gate": ("security", "security123"),
}


def public_snapshot(db: dict) -> dict:
    """Strip private password hashes, admin code hash, and login sessions."""
    out = copy.deepcopy(db)
    out.pop("credentials", None)
    out.pop("sessions", None)
    out.get("settings", {}).pop("adminCode", None)
    return out


def norm_username(value: str) -> str:
    return str(value or "").strip().lower()


def set_credentials(db: dict, uid_: str, username: str, password: str) -> None:
    """Admin operation: assign or reset a staff login (hashed, never plaintext)."""
    name = norm_username(username)
    pwd = str(password or "")
    if not name or len(name) < 2:
        raise HTTPException(status_code=400, detail="Username must be at least 2 characters")
    if name == "admin":
        raise HTTPException(status_code=400, detail="'admin' is reserved for the admin code login")
    if pwd:
        if len(pwd) < 4:
            raise HTTPException(status_code=400, detail="Password must be at least 4 characters")
    elif uid_ not in db.get("credentials", {}):
        raise HTTPException(status_code=400, detail="Password is required")
    for other_uid, cred in db.get("credentials", {}).items():
        if other_uid != uid_ and cred.get("username") == name:
            raise HTTPException(status_code=409, detail="That username is already assigned to another staff member")
    existing = db.setdefault("credentials", {}).get(uid_, {})
    db["credentials"][uid_] = {"username": name, **(hash_code(pwd) if pwd else
                                               {"salt": existing["salt"], "hash": existing["hash"]})}
    if uid_ in db.get("users", {}):
        db["users"][uid_]["username"] = name


def seed_timetable(db: dict) -> None:
    from staff_connect.core import demo_seed
    db["timetable"] = copy.deepcopy(demo_seed()["timetable"])


def ensure_schema(db: dict) -> dict:
    """Add login credentials/sessions and newer seed data to existing databases."""
    db.setdefault("sessions", {})
    if not db.get("settings", {}).get("timetableSeeded"):
        if not db.get("timetable"):
            seed_timetable(db)
        db.setdefault("settings", {})["timetableSeeded"] = True
    if not db.get("settings", {}).get("timetableGrid"):
        from staff_connect.core import grid_config
        db["settings"]["timetableGrid"] = grid_config(db)
    if not db.get("settings", {}).get("nonTeachingSeeded"):
        db["users"].setdefault("usr_support", {
            "name": "Ms. Joseph (Support Staff)", "email": "", "department": "dept_office",
            "role": "non_teaching", "active": True, "createdAt": now_iso(),
        })
        db.setdefault("settings", {})["nonTeachingSeeded"] = True
    creds = db.setdefault("credentials", {})
    for uid_, (username, password) in DEFAULT_CREDENTIALS.items():
        if uid_ in db.get("users", {}) and uid_ not in creds:
            set_credentials(db, uid_, username, password)
    return db


def profile_matches(db: dict, user: dict, profile: str) -> bool:
    spec = PROFILE_BY_ID.get(profile)
    if not spec:
        return False
    role = user.get("role", "")
    if profile == "non_teaching":
        return role != "teacher"
    if role in spec["roles"]:
        return True
    # Office profile also includes any staff member in the Administration department.
    return profile == "office" and user.get("department") == "dept_office"


class SharedDB:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self.lock = threading.RLock()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = self._load()

    def _load(self) -> dict:
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if isinstance(data, dict) and data.get("version") == DB_VERSION and "users" in data:
                    base = empty_db()
                    base.update(data)
                    return ensure_schema(base)
            except (OSError, ValueError):
                pass
        db = _seed()
        self._write(db)
        return db

    def _write(self, db: dict) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(db, handle, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def snapshot(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.db)

    def update(self, fn):
        with self.lock:
            result = fn(self.db)
            self._write(self.db)
            return result, copy.deepcopy(self.db)

    def set_admin_code(self, code: str) -> None:
        with self.lock:
            self.db["settings"]["adminCode"] = hash_code(code)
            self._write(self.db)


def _seed() -> dict:
    db = demo_seed()
    db["settings"]["adminCode"] = hash_code(ADMIN_CODE)
    db["settings"]["schoolName"] = os.environ.get("STAFF_SCHOOL_NAME", "Greenwood School")
    db["users"]["usr_admin"]["username"] = "admin"
    db["credentials"] = {}
    for uid_, (username, password) in DEFAULT_CREDENTIALS.items():
        set_credentials(db, uid_, username, password)
    db["sessions"] = {}
    return db


class PostgresDB:
    """Persistent shared state on Render / any PostgreSQL host.

    The full database document is stored as JSONB in a single row, with
    SELECT ... FOR UPDATE giving atomic read-modify-write across requests.
    """

    TABLE = "staff_connect_state"

    def __init__(self, dsn: str):
        import psycopg

        self.dsn = dsn
        self._connect = lambda: psycopg.connect(dsn)
        with self._connect() as conn:
            conn.execute(f"CREATE TABLE IF NOT EXISTS {self.TABLE} (id INTEGER PRIMARY KEY, data JSONB NOT NULL)")
            row = conn.execute(f"SELECT data FROM {self.TABLE} WHERE id = 1").fetchone()
            if row is None:
                conn.execute(f"INSERT INTO {self.TABLE} (id, data) VALUES (1, %s)", (json.dumps(_seed()),))
                conn.commit()

    def _read(self, conn) -> dict:
        row = conn.execute(f"SELECT data FROM {self.TABLE} WHERE id = 1 FOR UPDATE").fetchone()
        data = row[0] if row else {}
        if isinstance(data, str):
            data = json.loads(data)
        base = empty_db()
        base.update(data or {})
        return ensure_schema(base)

    def snapshot(self) -> dict:
        with self._connect() as conn:
            row = conn.execute(f"SELECT data FROM {self.TABLE} WHERE id = 1").fetchone()
        data = row[0] if row else {}
        if isinstance(data, str):
            data = json.loads(data)
        base = empty_db()
        base.update(data or {})
        return ensure_schema(base)

    def update(self, fn):
        with self._connect() as conn:
            db = self._read(conn)
            result = fn(db)
            conn.execute(f"UPDATE {self.TABLE} SET data = %s WHERE id = 1", (json.dumps(db),))
            conn.commit()
            return result, copy.deepcopy(db)

    def set_admin_code(self, code: str) -> None:
        def op(db):
            db["settings"]["adminCode"] = hash_code(code)
        self.update(op)


store = PostgresDB(os.environ["DATABASE_URL"]) if os.environ.get("DATABASE_URL") else SharedDB()
app = FastAPI(title=APP_NAME + " Web")


def get_user(db: dict, uid: str) -> dict | None:
    user = db.get("users", {}).get(uid)
    return user if user and user.get("active", True) else None


def is_admin(db: dict, uid: str) -> bool:
    return bool(db.get("adminUids", {}).get(uid)) or db.get("users", {}).get(uid, {}).get("role") == "admin"


def apply_action(body: dict, actor: str) -> dict:
    op = body.get("op")
    path = str(body.get("path", "")).strip("/")
    parts = [p for p in path.split("/") if p]
    value = body.get("value")
    code = str(body.get("code", ""))

    def handler(db: dict):
        me = get_user(db, actor)
        admin = is_admin(db, actor)
        role = me.get("role", "") if me else ""

        if op == "claim_admin":
            if not me or not verify_code(code, db["settings"].get("adminCode")):
                raise HTTPException(status_code=403, detail="Incorrect admin secret code")
            db["adminUids"][actor] = True
            return "claimed"

        if not me:
            raise HTTPException(status_code=401, detail="Select a staff identity first")

        if op == "set_admin_code":
            if not admin:
                raise HTTPException(status_code=403, detail="Only admins can change the admin code")
            new_code = str(value or "")
            if len(new_code) < 4:
                raise HTTPException(status_code=400, detail="Admin code must be at least 4 characters")
            db["settings"]["adminCode"] = hash_code(new_code)
            return "ok"

        root = parts[0] if parts else ""

        if root == "credentials":
            if not admin:
                raise HTTPException(status_code=403, detail="Only admins can assign staff logins")
            target = parts[1] if len(parts) > 1 else ""
            if target not in db.get("users", {}):
                raise HTTPException(status_code=404, detail="Staff member not found")
            if op == "del":
                db.get("credentials", {}).pop(target, None)
                db["users"][target].pop("username", None)
            elif op == "put":
                payload = dict(value or {})
                set_credentials(db, target, payload.get("username", ""), payload.get("password", ""))
            else:
                raise HTTPException(status_code=400, detail="Invalid credentials operation")
            return "ok"

        if root == "adminUids":
            if not admin:
                raise HTTPException(status_code=403, detail="Only admins can change admin access")
            target = parts[1] if len(parts) > 1 else ""
            if op == "del":
                db["adminUids"].pop(target, None)
            elif op == "put":
                db["adminUids"][target] = True
            else:
                raise HTTPException(status_code=400, detail="Invalid adminUids operation")
            return "ok"

        if root in ("settings", "departments", "channels"):
            if not admin:
                raise HTTPException(status_code=403, detail="Admin access required")
            if root == "settings":
                key_name = parts[1] if len(parts) >= 2 else ""
                if key_name not in ("schoolName", "timetableGrid"):
                    raise HTTPException(status_code=403, detail="Setting is read-only")
                if op != "put":
                    raise HTTPException(status_code=400, detail="Invalid settings operation")
                if key_name == "timetableGrid":
                    import re
                    payload = dict(value or {})
                    classes = [str(c).strip() for c in (payload.get("classes") or []) if str(c).strip()]
                    classes = list(dict.fromkeys(classes))[:40]
                    if any(len(c) > 60 for c in classes):
                        raise HTTPException(status_code=400, detail="Class names must be 60 characters or fewer")
                    slots = []
                    for s in (payload.get("slots") or [])[:20]:
                        start, end = str(s.get("start", "")), str(s.get("end", ""))
                        clock = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
                        if not clock.fullmatch(start) or not clock.fullmatch(end) or end <= start:
                            raise HTTPException(status_code=400, detail="Enter valid time slots (HH:MM, end after start)")
                        slots.append({"start": start, "end": end})
                    slots.sort(key=lambda s: s["start"])
                    db["settings"]["timetableGrid"] = {"classes": classes, "slots": slots}
                else:
                    db["settings"][key_name] = value
            elif root == "departments":
                did = parts[1] if len(parts) > 1 else ""
                if op == "del":
                    db["departments"].pop(did, None)
                    for cid, ch in list(db["channels"].items()):
                        if ch.get("department") == did:
                            db["channels"].pop(cid, None)
                            db["messages"].pop(cid, None)
                    for u in db["users"].values():
                        if u.get("department") == did:
                            u["department"] = ""
                else:
                    db["departments"][did] = {**db["departments"].get(did, {"createdAt": now_iso()}), **value}
            elif root == "channels":
                cid = parts[1] if len(parts) > 1 else ""
                if op == "del":
                    db["channels"].pop(cid, None)
                    db["messages"].pop(cid, None)
                else:
                    db["channels"][cid] = {**db["channels"].get(cid, {"createdAt": now_iso()}), **value}
            return "ok"

        if root == "users":
            if not admin:
                raise HTTPException(status_code=403, detail="Only admins can manage staff")
            uid_ = parts[1] if len(parts) > 1 else ""
            if op == "del":
                db["users"].pop(uid_, None)
                db["credentials"].pop(uid_, None)
                db["adminUids"].pop(uid_, None)
                for dm_id, dm in list(db["dms"].items()):
                    if uid_ in dm.get("participants", []):
                        db["dms"].pop(dm_id, None)
                        db["dmMessages"].pop(dm_id, None)
                for t in db.get("tasks", {}).values():
                    if t.get("assignedTo") == uid_:
                        t["assignedTo"] = ""
                        t["assignedToName"] = ""
                        if t.get("status") != "done":
                            t["status"] = "unassigned"
            else:
                patch = dict(value or {})
                new_username = patch.pop("username", None)
                new_password = patch.pop("password", None)
                if new_username is not None:
                    patch["username"] = norm_username(new_username)
                if new_password:
                    current = db.get("credentials", {}).get(uid_, {}).get("username", "")
                    set_credentials(db, uid_, new_username or current, new_password)
                if "isAdmin" in patch:
                    if patch.pop("isAdmin"):
                        db["adminUids"][uid_] = True
                    else:
                        db["adminUids"].pop(uid_, None)
                db["users"][uid_] = {**db["users"].get(uid_, {"createdAt": now_iso(), "active": True}), **patch}
            return "ok"

        if root == "messages":
            cid = parts[1] if len(parts) > 1 else ""
            mid = parts[2] if len(parts) > 2 else ""
            if op == "del":
                if not admin:
                    raise HTTPException(status_code=403, detail="Only admins can delete messages")
                db["messages"].get(cid, {}).pop(mid, None)
            elif op == "put":
                msg = dict(value or {})
                if msg.get("senderId") != actor:
                    raise HTTPException(status_code=403, detail="Sender mismatch")
                db["messages"].setdefault(cid, {})[msg["id"]] = msg
            elif op == "patch":
                if not admin:
                    raise HTTPException(status_code=403, detail="Only admins can pin messages")
                db["messages"].get(cid, {}).get(mid, {}).update(value or {})
            else:
                raise HTTPException(status_code=400, detail="Invalid message operation")
            return "ok"

        if root == "dms":
            dm_id = parts[1] if len(parts) > 1 else ""
            if op == "put":
                payload = dict(value or {})
                if actor not in payload.get("participants", []):
                    raise HTTPException(status_code=403, detail="Invalid participants")
                db["dms"][dm_id] = payload
                db["dmMessages"].setdefault(dm_id, {})
            return "ok"

        if root == "dmMessages":
            dm_id = parts[1] if len(parts) > 1 else ""
            dm = db["dms"].get(dm_id, {})
            if actor not in dm.get("participants", []):
                raise HTTPException(status_code=403, detail="Not a participant")
            msg = dict(value or {})
            if msg.get("senderId") != actor:
                raise HTTPException(status_code=403, detail="Sender mismatch")
            db["dmMessages"].setdefault(dm_id, {})[msg["id"]] = msg
            return "ok"

        if root == "tasks":
            task_id = parts[1] if len(parts) > 1 else ""
            if op == "del":
                if not admin:
                    raise HTTPException(status_code=403, detail="Only admins can delete tasks")
                db["tasks"].pop(task_id, None)
                return "ok"
            existing = db["tasks"].get(task_id)
            patch = dict(value or {})
            if existing is None:
                if not can_create_task(role, admin):
                    raise HTTPException(status_code=403, detail="Your role cannot create dispatch tasks")
                db["tasks"][task_id] = patch
            else:
                if "status" in patch or "acceptedAt" in patch or "completedAt" in patch:
                    if not can_change_status(existing, actor, role, admin):
                        raise HTTPException(status_code=403, detail="You cannot change this task's status")
                if "assignedTo" in patch or "assignedToName" in patch:
                    if not can_assign_task(role, admin):
                        raise HTTPException(status_code=403, detail="Your role cannot assign tasks")
                existing.update(patch)
            return "ok"

        if root == "timetable":
            if not admin:
                raise HTTPException(status_code=403, detail="Only the school admin can manage the timetable")
            entry_id = parts[1] if len(parts) > 1 else ""
            if op == "del":
                db.get("timetable", {}).pop(entry_id, None)
                return "ok"
            if op == "put":
                import re
                entry = dict(value or {})
                day = str(entry.get("day", ""))
                if day not in DAYS:
                    raise HTTPException(status_code=400, detail="Choose a valid day")
                for key in ("start", "end"):
                    clock = str(entry.get(key, ""))
                    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
                        raise HTTPException(status_code=400, detail=f"Enter a valid {key} time (HH:MM)")
                if str(entry["end"]) <= str(entry["start"]):
                    raise HTTPException(status_code=400, detail="End time must be after start time")
                staff_id = str(entry.get("teacherId", ""))
                if staff_id and staff_id not in db.get("users", {}):
                    raise HTTPException(status_code=404, detail="Assigned staff member not found")
                entry["id"] = entry_id or entry.get("id") or f"tt_{secrets.token_hex(5)}"
                entry.setdefault("createdAt", now_iso())
                db.setdefault("timetable", {})[entry["id"]] = entry
                return "ok"
            raise HTTPException(status_code=400, detail="Invalid timetable operation")

        raise HTTPException(status_code=400, detail=f"Unsupported path: {path}")

    try:
        result, snapshot = store.update(handler)
        return {"ok": True, "result": result, "db": public_snapshot(snapshot)}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc))


def session_uid(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not token:
        raise HTTPException(status_code=401, detail="Please sign in first")
    session = store.snapshot().get("sessions", {}).get(token)
    if not session:
        raise HTTPException(status_code=401, detail="Session expired — please sign in again")
    return str(session["uid"])


@app.get("/api/health")
def health():
    return {"ok": True, "name": APP_NAME, "version": DB_VERSION}


@app.get("/api/config")
def config():
    return {"mode": "hosted", "schoolName": store.snapshot()["settings"].get("schoolName", "School Staff"), "roles": ROLES}


@app.get("/api/profiles")
def profiles():
    return {"profiles": PROFILES, "schoolName": store.snapshot()["settings"].get("schoolName", "School Staff")}


@app.post("/api/login")
async def login(request: Request):
    body = await request.json()
    profile = str(body.get("profile", ""))
    username = norm_username(body.get("username", ""))
    password = str(body.get("password", ""))
    if profile not in PROFILE_BY_ID:
        raise HTTPException(status_code=400, detail="Choose a profile first")

    def resolve(db: dict) -> str:
        if username == "admin":
            if profile != "office":
                raise HTTPException(status_code=403, detail="Choose the Office & Admin profile to sign in as admin")
            if not verify_code(password, db["settings"].get("adminCode")):
                raise HTTPException(status_code=401, detail="Incorrect admin secret code")
            if "usr_admin" in db.get("users", {}):
                return "usr_admin"
            return next((u for u, val in db.get("users", {}).items()
                         if db.get("adminUids", {}).get(u) or val.get("role") == "admin"), "")
        uid_ = next((u for u, c in db.get("credentials", {}).items() if c.get("username") == username), "")
        cred = db.get("credentials", {}).get(uid_)
        if not cred or not verify_code(password, cred):
            raise HTTPException(status_code=401, detail="Incorrect username or password")
        user = db.get("users", {}).get(uid_)
        if not user or user.get("active", True) is False:
            raise HTTPException(status_code=401, detail="This staff account is disabled")
        if not profile_matches(db, user, profile):
            raise HTTPException(status_code=403, detail="These credentials do not belong to the selected profile")
        return uid_

    def issue_session(db: dict):
        actor = resolve(db)
        token = secrets.token_urlsafe(32)
        db.setdefault("sessions", {})[token] = {"uid": actor, "createdAt": now_iso()}
        return actor, token

    (actor, token), _ = store.update(issue_session)
    snap = store.snapshot()
    return {"ok": True, "token": token, "uid": actor, "db": public_snapshot(snap),
            "isAdmin": bool(snap.get("adminUids", {}).get(actor))}


@app.post("/api/logout")
async def logout(request: Request):
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if token:
        store.update(lambda db: db.get("sessions", {}).pop(token, None))
    return {"ok": True}


@app.get("/api/state")
def state(request: Request):
    session_uid(request)
    return public_snapshot(store.snapshot())


@app.post("/api/action")
async def action(request: Request):
    actor = session_uid(request)
    body = await request.json()
    return apply_action(body, actor)


@app.get("/config.js")
def web_config():
    cfg = {
        "mode": "hosted",
        "schoolName": store.snapshot()["settings"].get("schoolName", "School Staff"),
        "firebase": {"apiKey": "", "databaseURL": "", "projectId": ""},
    }
    return Response("window.STAFF_CONNECT_CONFIG = " + json.dumps(cfg) + ";\n", media_type="application/javascript")


@app.get("/")
def index():
    return FileResponse(os.path.join(WEB_DIR, "index.html"))


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8899"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")
