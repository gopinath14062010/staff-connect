"""One-command deploy of Staff Connect to Render.com.

Requires:
  GITHUB_TOKEN    - GitHub classic PAT with 'repo' scope
  RENDER_API_KEY  - Render account API key (Dashboard -> Account Settings -> API Keys)

Put them in environment variables, or in D:\\Temp\\opencode\\deploy_keys.env:
  GITHUB_TOKEN=ghp_...
  RENDER_API_KEY=rnd_...

Run: python deploy_render.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = r"D:\Temp\opencode\deploy_keys.env"
REPO_NAME = "staff-connect"
ADMIN_CODE = os.environ.get("STAFF_ADMIN_CODE") or "ADMIN123"
SCHOOL_NAME = os.environ.get("STAFF_SCHOOL_NAME") or "Greenwood School"
GH = "https://api.github.com"
RENDER = "https://api.render.com/v1"


def load_keys() -> tuple[str, str]:
    gh = os.environ.get("GITHUB_TOKEN", "")
    rnd = os.environ.get("RENDER_API_KEY", "")
    if (not gh or not rnd) and os.path.exists(KEY_FILE):
        with open(KEY_FILE, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    key, value = line.split("=", 1)
                    if key.strip() == "GITHUB_TOKEN" and not gh:
                        gh = value.strip().strip('"').strip("'")
                    elif key.strip() == "RENDER_API_KEY" and not rnd:
                        rnd = value.strip().strip('"').strip("'")
    if not gh or not rnd:
        raise SystemExit(
            "Missing tokens. Set GITHUB_TOKEN and RENDER_API_KEY in the environment,\n"
            f"or save them to {KEY_FILE} (see top of deploy_render.py)."
        )
    return gh, rnd


def gh_call(token: str, method: str, path: str, payload: dict | None = None) -> requests.Response:
    return requests.request(
        method, GH + path,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        json=payload, timeout=30,
    )


def rnd_call(token: str, method: str, path: str, payload: dict | None = None) -> requests.Response:
    return requests.request(
        method, RENDER + path,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json",
                 "Content-Type": "application/json"},
        json=payload, timeout=30,
    )


def ensure_github_repo(token: str) -> tuple[str, str]:
    user = gh_call(token, "GET", "/user")
    if not user.ok:
        raise SystemExit(f"GitHub auth failed: {user.status_code} {user.text[:200]}")
    username = user.json()["login"]
    r = gh_call(token, "GET", f"/repos/{username}/{REPO_NAME}")
    if r.status_code == 404:
        # Public so Render can clone it without a GitHub OAuth connection.
        # No secrets live in the repo (config.json is gitignored).
        r = gh_call(token, "POST", "/user/repos", {
            "name": REPO_NAME,
            "private": False,
            "description": "School staff communication and task dispatch app",
            "auto_init": False,
        })
    if not r.ok:
        raise SystemExit(f"Could not create/find GitHub repo: {r.status_code} {r.text[:300]}")
    repo = r.json()
    url = repo["html_url"]
    print(f"[1/5] GitHub repo: {url}")

    subprocess.run(["git", "branch", "-M", "main"], cwd=ROOT, check=True, capture_output=True)
    remote = f"https://x-access-token:{token}@github.com/{username}/{REPO_NAME}.git"
    subprocess.run(["git", "remote", "remove", "origin"], cwd=ROOT, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", remote], cwd=ROOT, check=True, capture_output=True)
    push = subprocess.run(["git", "push", "-u", "origin", "main", "--force"],
                          cwd=ROOT, capture_output=True, text=True)
    if push.returncode != 0:
        raise SystemExit("Git push failed:\n" + push.stderr.replace(token, "<TOKEN>")[-800:])
    print("[2/5] Code pushed to GitHub")
    return username, url


def unwrap(item, key: str) -> dict:
    """Render API returns either {'<key>': {...}} or the object directly."""
    return item[key] if isinstance(item, dict) and key in item else item


def render_deploy(token: str, repo_url: str):
    owners = rnd_call(token, "GET", "/owners")
    if not owners.ok:
        raise SystemExit(f"Render auth failed: {owners.status_code} {owners.text[:300]}")
    owner_data = owners.json()
    owner_list = owner_data if isinstance(owner_data, list) else owner_data.get("owners", [owner_data])
    owner_id = unwrap(owner_list[0], "owner")["id"]

    services_data = rnd_call(token, "GET", f"/services?ownerId={owner_id}").json()
    service_list = services_data if isinstance(services_data, list) else services_data.get("services", [])
    svc = next((unwrap(s, "service") for s in service_list
                if unwrap(s, "service").get("name") == "staff-connect"), None)
    if svc:
        print(f"[3/5] Render service already exists: {svc.get('serviceDetails', {}).get('url')}")
    else:
        # Create free Postgres
        dbs_data = rnd_call(token, "GET", f"/postgres?ownerId={owner_id}").json()
        db_list = dbs_data if isinstance(dbs_data, list) else dbs_data.get("postgres", [])
        db = next((unwrap(d, "postgres") for d in db_list
                   if unwrap(d, "postgres").get("name") == "staff-connect-db"), None)
        if db is None:
            print("[3/5] Creating Render Postgres (free, expires after 30 days)...")
            r = rnd_call(token, "POST", "/postgres", {
                "name": "staff-connect-db", "ownerId": owner_id,
                "plan": "free", "region": "singapore", "version": "17",
                "databaseName": "staff_connect",
            })
            if not r.ok:
                raise SystemExit(f"Postgres creation failed: {r.status_code} {r.text[:400]}")
            db = unwrap(r.json(), "postgres")
        db_id = db["id"]
        for _ in range(60):
            info = unwrap(rnd_call(token, "GET", f"/postgres/{db_id}").json(), "postgres")
            if info["status"] == "available":
                break
            time.sleep(5)
        conn = rnd_call(token, "GET", f"/postgres/{db_id}/connection-info")
        if not conn.ok:
            raise SystemExit(f"Could not get DB connection string: {conn.status_code} {conn.text[:300]}")
        conn_info = conn.json()
        # Internal private-network URL avoids external SSL issues on Render.
        db_url = conn_info.get("internalConnectionString") or conn_info["externalConnectionString"]

        print("[4/5] Creating Render Web Service (free)...")
        r = rnd_call(token, "POST", "/services", {
            "type": "web_service",
            "name": "staff-connect",
            "ownerId": owner_id,
            "repo": repo_url,
            "branch": "main",
            "serviceDetails": {
                "runtime": "python",
                "plan": "free",
                "region": "singapore",
                "healthCheckPath": "/api/health",
                "envSpecificDetails": {
                    "buildCommand": "pip install -r requirements-web.txt",
                    "startCommand": "uvicorn server:app --host 0.0.0.0 --port $PORT",
                },
            },
            "envVars": [
                {"key": "DATABASE_URL", "value": db_url},
                {"key": "STAFF_ADMIN_CODE", "value": ADMIN_CODE},
                {"key": "STAFF_SCHOOL_NAME", "value": SCHOOL_NAME},
            ],
        })
        if not r.ok:
            raise SystemExit(f"Service creation failed: {r.status_code} {r.text[:400]}")
        svc = r.json()["service"]

    sid = svc["id"]
    url = svc.get("serviceDetails", {}).get("url", "")
    print(f"[5/5] Deploying and waiting... {url}")
    trigger = rnd_call(token, "POST", f"/services/{sid}/deploys")
    if not trigger.ok:
        raise SystemExit(f"Deploy trigger failed: {trigger.status_code} {trigger.text[:300]}")
    for _ in range(60):
        deploys = rnd_call(token, "GET", f"/services/{sid}/deploys?limit=1").json()
        status = unwrap(deploys[0], "deploy")["status"] if deploys else ""
        if status == "live":
            try:
                if requests.get(url.rstrip("/") + "/api/health", timeout=10).ok:
                    print("\nLIVE: " + url)
                    print("Admin code: " + ADMIN_CODE)
                    return
            except requests.RequestException:
                pass
        elif status in ("update_failed", "build_failed"):
            raise SystemExit("Render deploy failed — check " + svc.get("dashboardUrl", "https://dashboard.render.com"))
        time.sleep(10)
    print("Deploy still building — check " + svc.get("dashboardUrl", "https://dashboard.render.com"))


def main():
    gh, rnd = load_keys()
    _, repo_url = ensure_github_repo(gh)
    render_deploy(rnd, repo_url)


if __name__ == "__main__":
    main()
