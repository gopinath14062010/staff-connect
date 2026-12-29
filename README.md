# Staff Connect

A department-based communication and **staff task dispatch** app for school staff, aligned with the *School Administration App* prototype (MVP 1: Peon/Runner Dispatch).

- **Your laptop** runs the Windows desktop app with **admin access** (choose *Office & Admin*, username `admin`, then your secret code).
- **Staff on PCs** run the same desktop app with their admin-assigned username and password.
- **Staff on phones** open the live web app (installable on Android home screen).
- Everyone — laptops, PCs and phones — shares the **same hosted database on Render**, so messages, tasks, timetable and staff changes appear within ~3 seconds on every device.
- An **offline demo mode** works immediately with no account or setup.

Features:
- **Dispatch Board (MVP 1):** front desk/coordinator creates a task → peon/runner gets it on their screen → 1-tap **Accept → Start → Done / Report issue** → everyone sees the live status board, overload/overdue indicators, and a full audit history.
- **Department channels:** all-staff channel, department channels, admin announcements with pinning, and direct messages.
- **Admin controls:** staff, job roles, departments, channels, announcements, task assignment/deletion, and an admin secret code.
- **School-branded design:** custom school crest, academic navy/gold/blue theme, role-based sign-in portal, and consistent layout on phones, PCs and the Windows desktop app.

---

## 1. Try it right now (Demo mode, no setup)

Double-click `run.bat` in this folder (or run `python -m staff_connect`). By default the desktop app connects to the live hosted server (`config.json` → `"mode": "hosted"`), so it shares data with phones immediately. To try it fully offline, use **Settings & backend → Demo / offline test mode**.

Demo mode comes preloaded with 5 departments, 7 channels, 10 staff across all prototype roles, announcements, a direct message, and 4 dispatch tasks in different statuses.

- Demo admin code: **ADMIN123**
- Click **Dispatch Board** in the sidebar to try the MVP 1 workflow: create a task, assign it to Ravi or Suresh (Peon/Runner), then use `...` → **Act as staff** → **Ravi (Peon)** to tap **Accept → Start → Done**.
- To test channel visibility: **Act as staff** → pick a teacher. They will only see their department's channels. Switch back to **You (Admin)** any time.
- Settings and demo data live in `%LOCALAPPDATA%\StaffConnect\`.

---

## 1b. Host on Render (LIVE NOW)

- **Live app URL:** `https://staff-connect-bv7i.onrender.com`
- **Admin secret code:** `ADMIN123` (set `STAFF_ADMIN_CODE` in `D:\Temp\opencode\deploy_keys.env` and rerun `python deploy_render.py` to change it)
- **GitHub repo:** `https://github.com/gopinath14062010/staff-connect`
- **Render dashboard:** https://dashboard.render.com/web/srv-dcp5ivmi0phs73bttpjg

**Sign-in on the main page:**
1. Staff see six profile cards — **Front Desk**, **Office & Admin**, **Teacher**, **Non-Teaching Staff**, **Transport**, **Security**.
2. They tap their profile, then enter the **username and password** assigned by the admin.
3. **Admin:** choose **Office & Admin**, enter username `admin` and the secret code `ADMIN123` (set by you via `STAFF_ADMIN_CODE` in `deploy_keys.env`, or changed live from **Admin panel → Security → Change admin secret code**).
4. Admin assigns or resets any staff login from **Admin panel (⋮ / shield icon) → Staff → Set login**, or when adding a new staff member. Starter logins seeded for testing: `frontdesk`/`office123`, `office`/`office123`, `security`/`security123`, `transport`/`transport123`, `teacher1`…`teacher4`/`teacher123` — change these before giving the app to staff.

Starter non-teaching login: `support`/`support123` (also accepts any non-teacher staff login).

**Admin Staff tab + Timetable tab:**
- **Staff** (admin only): top tab bar on PC and phone, plus **👥 Manage Staff** in the ☰ menu. Search, filter by department/role, add or edit staff (name, department, role, login username/password, active), grant/revoke admin, disable or remove.
- **Timetable grid** (visible to every profile on PC and phone): **rows are classes, columns are timings**. Only the **admin** defines class rows (**+ Add class**) and time columns (**+ Add time**), and fills cells (**+ Assign period** or click any cell) to set subject, assigned staff and room; clicking a row/column header renames, edits times or deletes it. All staff see the full grid read-only with their own periods highlighted (plus a **My classes only** toggle).
- **Windows desktop app:** defaults to **Hosted (live, all devices)** with the same profile-card sign-in and the same **Messages | Dispatch Board | Timetable | Manage Staff** tabs. Choose **Demo / offline** or **Firebase** any time from **Settings & backend**.

Share the live URL with staff. On Android Chrome: **⋮ → Add to Home screen**.

`render.yaml` is a Render Blueprint that deploys the entire web app + API (`server.py`) with a managed **PostgreSQL** database (`DATABASE_URL`). Data persists across restarts and deploys, and staff on phones and PCs sync within ~3 seconds.

**Automated deploy (one command):**
1. Create a GitHub classic PAT with `repo` scope (https://github.com/settings/tokens/new) and a Render API Key (https://dashboard.render.com/account/api-keys).
2. Save them to `D:\Temp\opencode\deploy_keys.env` as `GITHUB_TOKEN=...` and `RENDER_API_KEY=...` (optionally `STAFF_ADMIN_CODE=YourSecret`).
3. Run `python deploy_render.py` — it creates the GitHub repo, pushes the code, creates the free Postgres + web service on Render, and prints the live URL.

**Manual deploy in 3 steps:**
1. Push this folder to a new **GitHub** repository (make it private if you prefer).
2. Go to [dashboard.render.com](https://dashboard.render.com) → **New → Blueprint** → connect that repo → select **`render.yaml`** → **Apply**.
3. When prompted for `STAFF_ADMIN_CODE`, choose your private admin secret code (or leave blank for `ADMIN123`). Render gives you a permanent URL like `https://staff-connect-xxxx.onrender.com`.

Share that `onrender.com` URL with staff. On Android Chrome: **⋮ → Add to Home screen**. To unlock admin on the web: `⋮` → **Unlock admin with code** → enter your `STAFF_ADMIN_CODE`.

**Render free-tier notes:**
- Free web services sleep after 15 minutes of inactivity and take ~1 minute to wake. To prevent that, Windows Task Scheduler on this laptop runs `keep_awake.py` every 5 minutes (`Staff Connect Keep Awake`), so the app stays instantly available while the laptop is on. The web client also auto-retries if a wake-up happens anyway.
- Free Render Postgres expires **30 days** after creation; upgrade it (about $6/month) before then to keep all data, or switch to the Firebase setup in Section 2 for a permanently free backend.
- `DATABASE_URL` is set automatically by the Blueprint. Locally, `server.py` falls back to `data/hosted_db.json`.

## 1c. Local hosting / quick tunnel (temporary testing)

Run `run_web.bat` to start `server.py` on port 8899 and open a temporary Cloudflare Tunnel for a public HTTPS URL. Quick tunnels change every restart and some ISPs (e.g. BSNL) cannot resolve `trycloudflare.com` — use Render above for a reliable link.

---

## 2. Go live with Firebase (PC + phone sync)

### Step A — Create a Firebase project
1. Go to [Firebase Console](https://console.firebase.google.com/) → **Add project** (free Spark plan is enough).
2. Choose **Realtime Database** → **Create database** → pick a location near you → start in **locked mode** (we will add rules next).
3. Go to **Project settings → General → Your apps → Web app (`</>`)** → register the app (name it `Staff Connect`). Copy the **API key** and **Project ID**.
4. On the **Realtime Database → Data** tab, copy the database URL (looks like `https://your-project-default-rtdb.firebaseio.com`).
5. Go to **Authentication → Sign-in method** → enable **Email/Password**.
6. Go to **Realtime Database → Rules** → paste the entire contents of `database.rules.json` from this folder → **Publish**.

> **Important:** Do this setup on **your laptop first**, before giving the app to any staff member. The first account to open the app sets the admin secret code.

### Step B — Configure your laptop
1. Open the desktop app → bottom-left `...` → **Settings & backend**.
2. Choose **Firebase (live, multi-device)** and paste **API Key**, **Realtime DB URL**, and **Project ID**.
3. Click **Save & restart**. The app restarts at the sign-in screen.
4. Click **New staff account** and create **your own admin account** (your name, your email, a strong password).
5. The first-time setup box appears: choose your **admin secret code** (at least 4 characters, keep it private). This:
   - stores the secret where database rules can verify it but no client can read it,
   - marks your device/account as admin,
   - creates the default departments and channels.
6. In **Admin Panel → Staff**, assign each person their job role (Front Desk, Coordinator, Teacher, Peon/Runner, Gate Security). Peons/runners then see their tasks under **Dispatch Board / Tasks**.
6. Your laptop is now the admin device. Signing out and back in keeps admin access because your account is in `adminUids`.

### Step C — Add staff
1. On your laptop, open **Admin Panel → Staff → Add**.
2. Each staff member creates their own account on their PC or phone (Sign in → **New staff account**), using the email/password they chose.
3. Find their UID in **Firebase Console → Authentication → Users** and paste it into **Add staff member** on your laptop, assigning their name, department, and role.
   - If they pick a department during sign-up, their profile is created automatically; you can still assign or change their department in the Admin Panel.
   - Disable a staff member with **Enable / Disable** instead of removing them if you want to keep their messages.

### Step D — Put the app on staff phones
`web/config.js` is filled in automatically when you save Firebase keys in the desktop Settings screen. Host the `web/` folder on any free static host:

- **Firebase Hosting** (easiest since you already have a project): `npm install -g firebase-tools`, `firebase login`, `firebase init hosting` (public directory: `web`, single-page app: No), `firebase deploy`.
- Or **Netlify Drop**: drag the `web/` folder onto [app.netlify.com/drop](https://app.netlify.com/drop).
- Or **GitHub Pages**: push the `web/` folder contents to a repository with Pages enabled.

Then staff open the URL on Android Chrome → menu **⋮** → **Add to Home screen / Install app**. It opens full-screen like a native app.

### Step E — Put the desktop app on staff PCs
Copy the whole `staff-connect` folder (including `config.json`, which now has your Firebase keys) to each staff PC and run `run.bat`. Staff use the normal **Sign in** screen; only your account and anyone with the admin secret code see admin tools.

Optional: build a single `.exe` for easier distribution:
```bat
pip install pyinstaller
pyinstaller --noconsole --name "Staff Connect" --add-data "config.json;." staff_connect\__main__.py
```
Copy the generated `dist\Staff Connect\Staff Connect.exe` plus `config.json` and `web\config.js` together.

---

## 3. Staff roles & Dispatch Board (MVP 1)

Each staff member has one job role (set by admin in **Admin Panel → Staff → Role**), plus optional full admin access:

| Role | What they see / can do |
| --- | --- |
| **Admin / Front Desk** (your laptop) | Full admin: create/assign/close tasks, manage staff, departments, channels, announcements, admin code |
| **Front Desk** | Create and assign dispatch tasks; see all channels |
| **Coordinator / Principal** | Create, reassign, and update any task; see all channels and live board |
| **Teacher** | Department channels; read-only view of dispatch board |
| **Peon / Runner** | Own assigned tasks with one-tap **Accept → Start → Done / Report issue**, plus all-staff channel |
| **Gate Security** | All-staff channel and read-only task view |

### Dispatch workflow
1. **New task** (admin / front desk / coordinator): title, type (call student, deliver file/circular, escort visitor, carry materials), assignee or open pool, location, priority, details.
2. The assigned peon sees it immediately on their phone/PC (**Tasks** tab / **Dispatch Board**) with status chips showing Assigned, Accepted, In progress, Done, and Issue counts.
3. Peon taps **Accept**, **Start**, **Done**, or **Report issue** — each action is timestamped with the person's name in **History**.
4. Admin/coordinator can **Assign / Reassign** any task at any time. Overdue tasks (open > 4 hours) are highlighted in red.
5. Filters: Open tasks, Assigned to me, All tasks, Done, Issues.

## 4. Admin features

| Area | What you can do |
| --- | --- |
| **Channels** | Create department or all-staff discussion/announcement channels; edit and delete them |
| **Announcements** | Post pinned official notices to School Announcements or a department's announcement channel; pin/unpin or delete any notice |
| **Staff** | Add, edit, enable/disable, remove staff; assign department; grant or revoke admin role |
| **Departments** | Add, rename, delete departments (deleting a department removes its channels and unassigns its staff) |
| **Messages** | Right-click (desktop) or use Pin/Delete (phone) on any channel message |
| **Security** | Change the admin secret code at any time from Admin Panel → Security |

**Your device stays admin:** your account is recorded in `adminUids` in the database and your session is remembered on your laptop. If you ever move to a new laptop, sign in with the same account or use **Unlock admin with code** and enter your secret code.

---

## 5. How visibility works

- Staff see **All Staff** channels plus channels for **their own department**.
- Front Desk and Coordinators see all channels; Admins see everything so they can manage it.
- Direct messages are private to the two participants (enforced by database rules).
- Announcements appear in announcement channels and are pinned at the top.

## 6. Demo vs live data

| | Demo mode | Hosted mode (default) | Firebase mode |
| --- | --- | --- | --- |
| Where data is stored | `%LOCALAPPDATA%\StaffConnect\demo_db.json` on the PC (browser localStorage on phone) | Render PostgreSQL (`data/hosted_db.json` locally) | Firebase Realtime Database |
| Sync between devices | No | Yes (~3 second refresh, phones + PCs) | Yes (~3 second refresh) |
| Admin code | `ADMIN123` (changeable in Admin Panel → Security) | `ADMIN123` (changeable live from Security tab) | The code you chose at first setup |
| Accounts | Switch identities using `...` → Act as staff | Profile cards + admin-assigned username/password | Firebase Email/Password accounts |

## 7. Security notes

- The admin secret code is a **shared secret**: anyone who knows it can unlock admin tools. Keep it private and change it if it leaks.
- `settings/adminSecret` is write-only to clients (`.read: false`) and is only compared inside Firebase security rules; the app verifies a code by submitting it to a temporary `adminClaims/{uid}` path that the rules check against the secret, then deletes it.
- All admin-only writes (departments, channels, staff changes, pinning/deleting messages) are also enforced by `database.rules.json`, not just by the app UI.
- For a school handling sensitive personal data, consider enabling Firebase **App Check** and email verification before rollout.

## Files

```
staff-connect/
├── run.bat                  # double-click launcher
├── config.json              # mode + Firebase keys (created/updated by Settings)
├── database.rules.json      # paste into Firebase Realtime Database > Rules
├── requirements.txt
├── staff_connect/
│   ├── core.py              # data model, hashing, demo seed
│   ├── storage.py           # LocalBackend + HostedBackend + FirebaseBackend + FirebaseAuth
│   ├── views.py             # shared Timetable and Manage Staff desktop tabs
│   ├── ui_style.py          # Qt stylesheet
│   └── app.py               # desktop app
└── web/                     # mobile web / PWA client (host this folder)
    ├── index.html
    ├── styles.css
    ├── app.js
    ├── config.js            # auto-filled by desktop Settings
    ├── manifest.json
    └── sw.js
```
