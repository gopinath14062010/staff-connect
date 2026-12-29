"""Backend abstraction: offline demo mode and Firebase Realtime Database mode."""

from __future__ import annotations

import json
import os
import threading
import time
from urllib.parse import quote

import requests

from .core import DB_VERSION, demo_seed, empty_db, hash_code, HOSTED_URL, now_iso, uid, verify_code

_TIMEOUT = 12


class BackendError(Exception):
    pass


class AuthError(Exception):
    pass


class Backend:
    """Common interface used by the desktop app and the web client's data model."""

    mode = "base"

    def fetch_all(self) -> dict:
        raise NotImplementedError

    def save_department(self, dept_id: str, data: dict) -> None:
        raise NotImplementedError

    def delete_department(self, dept_id: str) -> None:
        raise NotImplementedError

    def save_user(self, user_id: str, data: dict) -> None:
        raise NotImplementedError

    def delete_user(self, user_id: str) -> None:
        raise NotImplementedError

    def save_channel(self, channel_id: str, data: dict) -> None:
        raise NotImplementedError

    def delete_channel(self, channel_id: str) -> None:
        raise NotImplementedError

    def post_message(self, channel_id: str, message: dict) -> None:
        raise NotImplementedError

    def delete_message(self, channel_id: str, message_id: str) -> None:
        raise NotImplementedError

    def update_message(self, channel_id: str, message_id: str, patch: dict) -> None:
        raise NotImplementedError

    def ensure_dm(self, uid1: str, uid2: str) -> str:
        raise NotImplementedError

    def post_dm_message(self, dm_id: str, message: dict) -> None:
        raise NotImplementedError

    def save_task(self, task_id: str, data: dict) -> None:
        raise NotImplementedError

    def delete_task(self, task_id: str) -> None:
        raise NotImplementedError

    def set_school_name(self, name: str) -> None:
        raise NotImplementedError

    def save_timetable_grid(self, grid: dict) -> None:
        raise NotImplementedError

    def get_admin_code_meta(self) -> dict | None:
        raise NotImplementedError

    def setup_admin_code(self, code: str, admin_uid: str) -> None:
        raise NotImplementedError

    def claim_admin(self, code: str, admin_uid: str) -> bool:
        raise NotImplementedError

    def is_admin(self, user_id: str) -> bool:
        db = self.fetch_all()
        return bool(db.get("adminUids", {}).get(user_id)) or \
            db.get("users", {}).get(user_id, {}).get("role") == "admin"


class LocalBackend(Backend):
    """Thread-safe JSON store for offline testing on this PC."""

    mode = "demo"

    def __init__(self, path: str | None = None):
        if path is None:
            folder = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "StaffConnect")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "demo_db.json")
        self.path = path
        self._lock = threading.RLock()
        self._db = self._load()
        self.active_uid = "usr_admin"

    def _load(self) -> dict:
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if isinstance(data, dict) and "users" in data and data.get("version") == DB_VERSION:
                    base = empty_db()
                    base.update(data)
                    return base
            except (OSError, ValueError):
                pass
        db = demo_seed()
        self._write(db)
        return db

    def _write(self, db: dict) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(db, handle, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def _mutate(self, fn):
        with self._lock:
            result = fn(self._db)
            self._write(self._db)
            return result

    def reset_demo(self) -> None:
        with self._lock:
            self._db = demo_seed()
            self._write(self._db)
            self.active_uid = "usr_admin"

    def fetch_all(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._db))

    def save_department(self, dept_id: str, data: dict) -> None:
        def op(db):
            existing = db["departments"].get(dept_id, {"createdAt": now_iso()})
            existing.update(data)
            db["departments"][dept_id] = existing
        self._mutate(op)

    def delete_department(self, dept_id: str) -> None:
        def op(db):
            db["departments"].pop(dept_id, None)
            for key in list(db["channels"]):
                if db["channels"][key].get("department") == dept_id:
                    db["channels"].pop(key, None)
                    db["messages"].pop(key, None)
            for u in db["users"].values():
                if u.get("department") == dept_id:
                    u["department"] = ""
        self._mutate(op)

    def save_user(self, user_id: str, data: dict) -> None:
        def op(db):
            existing = db["users"].get(user_id, {"createdAt": now_iso(), "active": True, "role": "user"})
            existing.update(data)
            db["users"][user_id] = existing
            flag = data.get("isAdmin")
            if flag is True or (flag is None and data.get("role") == "admin"):
                db["adminUids"][user_id] = True
            elif flag is False:
                db["adminUids"].pop(user_id, None)
        self._mutate(op)

    def delete_user(self, user_id: str) -> None:
        def op(db):
            db["users"].pop(user_id, None)
            db["adminUids"].pop(user_id, None)
            for dm_id, dm in list(db["dms"].items()):
                if user_id in dm.get("participants", []):
                    db["dms"].pop(dm_id, None)
                    db["dmMessages"].pop(dm_id, None)
            for task in db.get("tasks", {}).values():
                if task.get("assignedTo") == user_id:
                    task["assignedTo"] = ""
                    task["assignedToName"] = ""
                    if task.get("status") not in ("done",):
                        task["status"] = "unassigned"
        self._mutate(op)

    def save_task(self, task_id: str, data: dict) -> None:
        def op(db):
            existing = db["tasks"].get(task_id, {})
            existing.update(data)
            db["tasks"][task_id] = existing
        self._mutate(op)

    def delete_task(self, task_id: str) -> None:
        def op(db):
            db["tasks"].pop(task_id, None)
        self._mutate(op)

    def save_channel(self, channel_id: str, data: dict) -> None:
        def op(db):
            existing = db["channels"].get(channel_id, {"createdAt": now_iso()})
            existing.update(data)
            db["channels"][channel_id] = existing
            db["messages"].setdefault(channel_id, {})
        self._mutate(op)

    def delete_channel(self, channel_id: str) -> None:
        def op(db):
            db["channels"].pop(channel_id, None)
            db["messages"].pop(channel_id, None)
        self._mutate(op)

    def post_message(self, channel_id: str, message: dict) -> None:
        def op(db):
            db["messages"].setdefault(channel_id, {})[message["id"]] = message
        self._mutate(op)

    def delete_message(self, channel_id: str, message_id: str) -> None:
        def op(db):
            db["messages"].get(channel_id, {}).pop(message_id, None)
        self._mutate(op)

    def update_message(self, channel_id: str, message_id: str, patch: dict) -> None:
        def op(db):
            msg = db["messages"].get(channel_id, {}).get(message_id)
            if msg:
                msg.update(patch)
        self._mutate(op)

    def ensure_dm(self, uid1: str, uid2: str) -> str:
        def op(db):
            for dm_id, dm in db["dms"].items():
                if set(dm.get("participants", [])) == {uid1, uid2}:
                    return dm_id
            dm_id = uid("dm")
            db["dms"][dm_id] = {"participants": [uid1, uid2], "createdAt": now_iso()}
            db["dmMessages"][dm_id] = {}
            return dm_id
        return self._mutate(op)

    def post_dm_message(self, dm_id: str, message: dict) -> None:
        def op(db):
            db["dmMessages"].setdefault(dm_id, {})[message["id"]] = message
        self._mutate(op)

    def set_school_name(self, name: str) -> None:
        def op(db):
            db["settings"]["schoolName"] = name
        self._mutate(op)

    def save_timetable_grid(self, grid: dict) -> None:
        def op(db):
            db["settings"]["timetableGrid"] = grid
        self._mutate(op)

    def get_admin_code_meta(self) -> dict | None:
        return self.fetch_all().get("settings", {}).get("adminCode")

    def setup_admin_code(self, code: str, admin_uid: str) -> None:
        def op(db):
            db["settings"]["adminCode"] = hash_code(code)
            db["settings"]["adminConfigured"] = True
            db["adminUids"][admin_uid] = True
            if admin_uid in db["users"]:
                db["users"][admin_uid]["role"] = "admin"
        self._mutate(op)

    def claim_admin(self, code: str, admin_uid: str) -> bool:
        if not verify_code(code, self.get_admin_code_meta()):
            return False
        def op(db):
            db["adminUids"][admin_uid] = True
            if admin_uid in db["users"]:
                db["users"][admin_uid]["role"] = "admin"
        self._mutate(op)
        return True


class FirebaseAuth:
    """Firebase Identity Toolkit REST client (email/password)."""

    def __init__(self, api_key: str):
        if not api_key:
            raise AuthError("Firebase apiKey is missing in config.json")
        self.api_key = api_key
        self.id_token = ""
        self.refresh_token = ""
        self.local_id = ""
        self.email = ""
        self.display_name = ""
        self.expires_at = 0.0

    @property
    def signed_in(self) -> bool:
        return bool(self.id_token)

    def _post(self, path: str, payload: dict) -> dict:
        url = f"https://identitytoolkit.googleapis.com/v1/{path}?key={quote(self.api_key, safe='')}"
        try:
            resp = requests.post(url, json=payload, timeout=_TIMEOUT)
        except requests.RequestException as exc:
            raise AuthError(f"Cannot reach Firebase Auth: {exc}") from exc
        data = self._parse(resp)
        return data

    @staticmethod
    def _parse(resp: requests.Response) -> dict:
        try:
            data = resp.json()
        except ValueError:
            raise AuthError(f"Unexpected response from Firebase ({resp.status_code})")
        if resp.status_code >= 400:
            message = data.get("error", {}).get("message", resp.text)
            friendly = {
                "EMAIL_EXISTS": "That email is already registered. Sign in instead.",
                "INVALID_EMAIL": "That email address is not valid.",
                "INVALID_PASSWORD": "Incorrect password.",
                "EMAIL_NOT_FOUND": "No account found for that email.",
                "WEAK_PASSWORD": "Password must be at least 6 characters.",
                "TOO_MANY_ATTEMPTS_TRY_LATER": "Too many attempts. Please try again later.",
                "INVALID_ID_TOKEN": "Your session expired. Please sign in again.",
                "USER_NOT_FOUND": "Your session expired. Please sign in again.",
            }.get(message, message)
            raise AuthError(friendly)
        return data

    def _store(self, data: dict) -> None:
        self.id_token = data.get("idToken", "")
        self.refresh_token = data.get("refreshToken", "")
        self.local_id = data.get("localId", "")
        self.email = data.get("email", "")
        self.expires_at = time.time() + int(data.get("expiresIn", 3600)) - 120

    def sign_up(self, email: str, password: str, display_name: str) -> None:
        data = self._post("accounts:signUp", {
            "email": email.strip(), "password": password, "returnSecureToken": True
        })
        self._store(data)
        self.display_name = display_name.strip()
        self._post("accounts:update", {
            "idToken": self.id_token, "displayName": self.display_name, "returnSecureToken": True
        })

    def sign_in(self, email: str, password: str) -> None:
        data = self._post("accounts:signInWithPassword", {
            "email": email.strip(), "password": password, "returnSecureToken": True
        })
        self._store(data)
        self.display_name = data.get("displayName", "")

    def refresh(self) -> bool:
        if not self.refresh_token:
            return False
        url = f"https://securetoken.googleapis.com/v1/token?key={quote(self.api_key, safe='')}"
        try:
            resp = requests.post(url, json={
                "grant_type": "refresh_token", "refresh_token": self.refresh_token
            }, timeout=_TIMEOUT)
        except requests.RequestException:
            return False
        if resp.status_code >= 400:
            return False
        self._store(resp.json())
        return True

    def ensure_token(self) -> str:
        if self.expires_at and time.time() >= self.expires_at:
            self.refresh()
        return self.id_token

    def sign_out(self) -> None:
        self.id_token = ""
        self.refresh_token = ""
        self.local_id = ""
        self.expires_at = 0.0

    def to_dict(self) -> dict:
        return {
            "idToken": self.id_token, "refreshToken": self.refresh_token,
            "localId": self.local_id, "email": self.email,
            "displayName": self.display_name, "expiresAt": self.expires_at,
        }

    @classmethod
    def from_dict(cls, api_key: str, data: dict) -> "FirebaseAuth":
        auth = cls(api_key)
        auth.id_token = data.get("idToken", "")
        auth.refresh_token = data.get("refreshToken", "")
        auth.local_id = data.get("localId", "")
        auth.email = data.get("email", "")
        auth.display_name = data.get("displayName", "")
        auth.expires_at = float(data.get("expiresAt", 0))
        return auth


class FirebaseBackend(Backend):
    """Firebase Realtime Database REST backend with Firebase Auth tokens."""

    mode = "firebase"

    def __init__(self, config: dict, auth: FirebaseAuth):
        fb = config.get("firebase", {})
        self.api_key = fb.get("apiKey", "")
        self.database_url = fb.get("databaseURL", "").rstrip("/")
        self.project_id = fb.get("projectId", "")
        self.auth = auth
        if not self.database_url or not self.database_url.startswith("https://"):
            raise BackendError("Firebase databaseURL is missing or invalid in config.json")

    def _url(self, path: str) -> str:
        parts = [quote(str(p), safe="") for p in path.strip("/").split("/") if p]
        return f"{self.database_url}/{'/'.join(parts)}.json"

    def _params(self) -> dict:
        token = self.auth.ensure_token()
        if not token:
            raise AuthError("You are signed out. Please sign in again.")
        return {"auth": token}

    def _request(self, method: str, path: str, value=None):
        try:
            resp = requests.request(
                method, self._url(path), params=self._params(),
                json=value if value is not None else None, timeout=_TIMEOUT
            )
        except requests.RequestException as exc:
            raise BackendError(f"Cannot reach Firebase database: {exc}") from exc
        if resp.status_code >= 400:
            msg = resp.text[:200]
            if resp.status_code in (401, 403):
                raise AuthError(f"Firebase permission denied: {msg}. Check database rules and sign-in.")
            raise BackendError(f"Firebase database error ({resp.status_code}): {msg}")
        try:
            return resp.json() if resp.content else None
        except ValueError:
            return resp.text

    def fetch_all(self) -> dict:
        data = self._request("GET", "")
        base = empty_db()
        if isinstance(data, dict):
            for key in base:
                if isinstance(data.get(key), dict):
                    base[key] = data[key]
        return base

    def _set(self, path: str, value) -> None:
        self._request("PUT", path, value)

    def _delete(self, path: str) -> None:
        self._request("DELETE", path)

    def save_department(self, dept_id: str, data: dict) -> None:
        self._request("PATCH", f"departments/{dept_id}", data)

    def delete_department(self, dept_id: str) -> None:
        db = self.fetch_all()
        self._delete(f"departments/{dept_id}")
        for cid, channel in db.get("channels", {}).items():
            if channel.get("department") == dept_id:
                self._delete(f"channels/{cid}")
                self._delete(f"messages/{cid}")
        for user_id, user in db.get("users", {}).items():
            if user.get("department") == dept_id:
                self._set(f"users/{user_id}/department", "")

    def save_user(self, user_id: str, data: dict) -> None:
        self._request("PATCH", f"users/{user_id}", data)
        flag = data.get("isAdmin")
        if flag is True or (flag is None and data.get("role") == "admin"):
            self._set(f"adminUids/{user_id}", True)
        elif flag is False:
            self._delete(f"adminUids/{user_id}")

    def delete_user(self, user_id: str) -> None:
        db = self.fetch_all()
        self._delete(f"users/{user_id}")
        self._delete(f"adminUids/{user_id}")
        for task_id, task in db.get("tasks", {}).items():
            if task.get("assignedTo") == user_id:
                patch = {"assignedTo": "", "assignedToName": ""}
                if task.get("status") != "done":
                    patch["status"] = "unassigned"
                self._request("PATCH", f"tasks/{task_id}", patch)

    def save_task(self, task_id: str, data: dict) -> None:
        self._request("PATCH", f"tasks/{task_id}", data)

    def delete_task(self, task_id: str) -> None:
        self._delete(f"tasks/{task_id}")

    def save_channel(self, channel_id: str, data: dict) -> None:
        self._request("PATCH", f"channels/{channel_id}", data)

    def delete_channel(self, channel_id: str) -> None:
        self._delete(f"channels/{channel_id}")
        self._delete(f"messages/{channel_id}")

    def post_message(self, channel_id: str, message: dict) -> None:
        self._set(f"messages/{channel_id}/{message['id']}", message)

    def delete_message(self, channel_id: str, message_id: str) -> None:
        self._delete(f"messages/{channel_id}/{message_id}")

    def update_message(self, channel_id: str, message_id: str, patch: dict) -> None:
        self._request("PATCH", f"messages/{channel_id}/{message_id}", patch)

    def ensure_dm(self, uid1: str, uid2: str) -> str:
        db = self.fetch_all()
        for dm_id, dm in db.get("dms", {}).items():
            if set(dm.get("participants", [])) == {uid1, uid2}:
                return dm_id
        dm_id = uid("dm")
        self._set(f"dms/{dm_id}", {"participants": [uid1, uid2], "createdAt": now_iso()})
        return dm_id

    def post_dm_message(self, dm_id: str, message: dict) -> None:
        self._set(f"dmMessages/{dm_id}/{message['id']}", message)

    def set_school_name(self, name: str) -> None:
        self._set("settings/schoolName", name)

    def save_timetable_grid(self, grid: dict) -> None:
        self._set("settings/timetableGrid", grid)

    def get_admin_code_meta(self) -> dict | None:
        return self._request("GET", "settings/adminCode")

    def setup_admin_code(self, code: str, admin_uid: str) -> None:
        """Store the secret where rules can compare it but clients cannot read it."""
        self._set("settings/adminSecret", code)
        self._set("settings/adminConfigured", True)
        self._set(f"adminClaims/{admin_uid}", code)
        self._set(f"adminUids/{admin_uid}", True)
        self._delete(f"adminClaims/{admin_uid}")
        self._request("PATCH", f"users/{admin_uid}", {"role": "admin"})

    def claim_admin(self, code: str, admin_uid: str) -> bool:
        """Verify the code via security rules; an incorrect code is rejected."""
        try:
            self._set(f"adminClaims/{admin_uid}", code)
        except AuthError:
            return False
        try:
            self._set(f"adminUids/{admin_uid}", True)
            self._request("PATCH", f"users/{admin_uid}", {"role": "admin"})
        finally:
            self._delete(f"adminClaims/{admin_uid}")
        return True


class HostedBackend(Backend):
    """Client for the shared hosted server (Render + PostgreSQL).

    Uses the same token-based API as the web/PWA app so laptop and phones
    always read and write the exact same live database.
    """

    mode = "hosted"

    def __init__(self, config: dict, token: str = "", uid_: str = ""):
        self.url = str(config.get("hostedUrl") or HOSTED_URL).rstrip("/")
        self.token = token
        self.uid = uid_

    def _headers(self) -> dict:
        return {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}

    @staticmethod
    def _detail(response: requests.Response, fallback: str) -> str:
        try:
            return str(response.json().get("detail") or fallback)
        except Exception:  # noqa: BLE001
            return fallback

    def login(self, profile: str, username: str, password: str) -> dict:
        try:
            r = requests.post(
                f"{self.url}/api/login",
                json={"profile": profile, "username": username, "password": password},
                timeout=_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise BackendError(f"Cannot reach the hosted server: {exc}") from exc
        if not r.ok:
            raise AuthError(self._detail(r, "Sign in failed"))
        data = r.json()
        self.token = data["token"]
        self.uid = data["uid"]
        return data

    def logout(self) -> None:
        if self.token:
            try:
                requests.post(f"{self.url}/api/logout", headers=self._headers(), timeout=_TIMEOUT)
            except requests.RequestException:
                pass
        self.token = ""
        self.uid = ""

    def _action(self, op: str, path: str, value=None, code: str | None = None) -> dict:
        payload = {"op": op, "path": path, "uid": self.uid}
        if value is not None:
            payload["value"] = value
        if code is not None:
            payload["code"] = code
        try:
            r = requests.post(f"{self.url}/api/action", json=payload, headers=self._headers(), timeout=_TIMEOUT)
        except requests.RequestException as exc:
            raise BackendError(f"Cannot reach the hosted server: {exc}") from exc
        if r.status_code == 401:
            raise AuthError("Session expired — please sign in again")
        if not r.ok:
            raise BackendError(self._detail(r, f"Request failed ({r.status_code})"))
        return r.json()

    def fetch_all(self) -> dict:
        try:
            r = requests.get(f"{self.url}/api/state", headers=self._headers(), timeout=_TIMEOUT)
        except requests.RequestException as exc:
            raise BackendError(f"Cannot reach the hosted server: {exc}") from exc
        if r.status_code == 401:
            raise AuthError("Session expired — please sign in again")
        if not r.ok:
            raise BackendError(self._detail(r, f"Sync failed ({r.status_code})"))
        return r.json()

    def save_department(self, dept_id: str, data: dict) -> None:
        self._action("put", f"departments/{dept_id}", data)

    def delete_department(self, dept_id: str) -> None:
        self._action("del", f"departments/{dept_id}")

    def save_user(self, user_id: str, data: dict) -> None:
        self._action("put", f"users/{user_id}", data)

    def delete_user(self, user_id: str) -> None:
        self._action("del", f"users/{user_id}")

    def set_admin_flag(self, user_id: str, enabled: bool) -> None:
        if enabled:
            self._action("put", f"adminUids/{user_id}", True)
        else:
            self._action("del", f"adminUids/{user_id}")

    def set_credentials(self, user_id: str, username: str, password: str = "") -> None:
        self._action("put", f"credentials/{user_id}", {"username": username, "password": password})

    def save_channel(self, channel_id: str, data: dict) -> None:
        self._action("put", f"channels/{channel_id}", data)

    def delete_channel(self, channel_id: str) -> None:
        self._action("del", f"channels/{channel_id}")

    def post_message(self, channel_id: str, message: dict) -> None:
        self._action("put", f"messages/{channel_id}/{message['id']}", message)

    def delete_message(self, channel_id: str, message_id: str) -> None:
        self._action("del", f"messages/{channel_id}/{message_id}")

    def update_message(self, channel_id: str, message_id: str, patch: dict) -> None:
        self._action("patch", f"messages/{channel_id}/{message_id}", patch)

    def ensure_dm(self, uid1: str, uid2: str) -> str:
        db = self.fetch_all()
        for dm_id, dm in db.get("dms", {}).items():
            if set(dm.get("participants", [])) == {uid1, uid2}:
                return dm_id
        dm_id = "dm_" + uid("d")
        self._action("put", f"dms/{dm_id}", {"participants": [uid1, uid2], "createdAt": now_iso()})
        return dm_id

    def post_dm_message(self, dm_id: str, message: dict) -> None:
        self._action("put", f"dmMessages/{dm_id}/{message['id']}", message)

    def save_task(self, task_id: str, data: dict) -> None:
        self._action("put", f"tasks/{task_id}", data)

    def delete_task(self, task_id: str) -> None:
        self._action("del", f"tasks/{task_id}")

    def save_period(self, period_id: str, data: dict) -> None:
        self._action("put", f"timetable/{period_id}", data)

    def delete_period(self, period_id: str) -> None:
        self._action("del", f"timetable/{period_id}")

    def set_school_name(self, name: str) -> None:
        self._action("put", "settings/schoolName", name)

    def save_timetable_grid(self, grid: dict) -> None:
        self._action("put", "settings/timetableGrid", grid)

    def get_admin_code_meta(self) -> dict | None:
        return None  # hosted admin secret is verified server-side, never exposed

    def setup_admin_code(self, code: str, admin_uid: str) -> None:
        self._action("set_admin_code", "", code)

    def claim_admin(self, code: str, admin_uid: str) -> bool:
        try:
            self._action("claim_admin", "", code=code)
            return True
        except BackendError:
            return False


def make_backend(config: dict, auth: FirebaseAuth | None = None,
                 token: str = "", uid_: str = "") -> Backend:
    if config.get("mode") == "hosted":
        return HostedBackend(config, token, uid_)
    if config.get("mode") == "firebase":
        if auth is None:
            auth = FirebaseAuth(config.get("firebase", {}).get("apiKey", ""))
        return FirebaseBackend(config, auth)
    return LocalBackend()
