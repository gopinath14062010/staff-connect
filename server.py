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
import threading

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from staff_connect.core import (
    APP_NAME, DB_VERSION, DEMO_ADMIN_CODE, ROLES, TASK_STATUSES, can_assign_task,
    can_change_status, can_create_task, demo_seed, empty_db, hash_code, now_iso,
    verify_code,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "hosted_db.json")
ADMIN_CODE = os.environ.get("STAFF_ADMIN_CODE") or DEMO_ADMIN_CODE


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
                    return base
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
        return base

    def snapshot(self) -> dict:
        with self._connect() as conn:
            row = conn.execute(f"SELECT data FROM {self.TABLE} WHERE id = 1").fetchone()
        data = row[0] if row else {}
        if isinstance(data, str):
            data = json.loads(data)
        base = empty_db()
        base.update(data or {})
        return base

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


def apply_action(body: dict) -> dict:
    op = body.get("op")
    path = str(body.get("path", "")).strip("/")
    parts = [p for p in path.split("/") if p]
    value = body.get("value")
    actor = str(body.get("uid", ""))
    code = str(body.get("code", ""))

    def handler(db: dict):
        me = get_user(db, actor)
        admin = is_admin(db, actor)
        role = me.get("role", "") if me else ""

        if op == "claim_admin":
            if not me or not verify_code(code, db["settings"].get("adminCode")):
                raise HTTPException(status_code=403, detail="Incorrect admin secret code")
            db["adminUids"][actor] = True
            me["role"] = "admin"
            return "claimed"

        if not me:
            raise HTTPException(status_code=401, detail="Select a staff identity first")
        root = parts[0] if parts else ""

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
                if len(parts) >= 2 and parts[1] not in ("schoolName",):
                    raise HTTPException(status_code=403, detail="Setting is read-only")
                if op == "put":
                    db["settings"][parts[1]] = value
                else:
                    raise HTTPException(status_code=400, detail="Invalid settings operation")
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

        raise HTTPException(status_code=400, detail=f"Unsupported path: {path}")

    try:
        result, snapshot = store.update(handler)
        return {"ok": True, "result": result, "db": snapshot}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/health")
def health():
    return {"ok": True, "name": APP_NAME, "version": DB_VERSION}


@app.get("/api/config")
def config():
    return {"mode": "hosted", "schoolName": store.snapshot()["settings"].get("schoolName", "School Staff"), "roles": ROLES}


@app.get("/api/state")
def state():
    return store.snapshot()


@app.post("/api/action")
async def action(request: Request):
    body = await request.json()
    return apply_action(body)


@app.get("/config.js")
def web_config():
    cfg = {
        "mode": "hosted",
        "schoolName": store.snapshot()["settings"].get("schoolName", "School Staff"),
        "demoAdminCode": ADMIN_CODE,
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
