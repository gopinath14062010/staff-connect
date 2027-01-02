/**
 * Staff Connect — mobile web / PWA client.
 * Shares the exact Firebase Realtime Database structure and rules with the desktop app.
 */
(() => {
  'use strict';

  const CFG = window.STAFF_CONNECT_CONFIG || {
    mode: 'demo', schoolName: 'School Staff', demoAdminCode: 'ADMIN123',
    firebase: { apiKey: '', databaseURL: '', projectId: '' }
  };
  const SESSION_KEY = 'staffConnectSession_v1';
  const DEMO_KEY = 'staffConnectDemoDb_v1';
  const $ = (id) => document.getElementById(id);

  const ROLES = {
    admin: 'Admin / Front Desk', front_desk: 'Front Desk',
    coordinator: 'Coordinator / Principal', teacher: 'Teacher',
    non_teaching: 'Non-Teaching Staff', peon: 'Peon / Runner', gate: 'Gate Security',
  };
  const TASK_TYPES = ['Call a student', 'Deliver file / circular', 'Escort visitor', 'Carry materials', 'Other'];
  const TASK_STATUSES = {
    unassigned: 'Unassigned', assigned: 'Assigned', accepted: 'Accepted',
    in_progress: 'In progress', done: 'Done', issue: 'Issue reported',
  };
  const STATUS_COLORS = {
    unassigned: '#64748B', assigned: '#F59E0B', accepted: '#0EA5E9',
    in_progress: '#6366F1', done: '#10B981', issue: '#EF4444',
  };

  const DB_VERSION = 2;
  const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  const DEFAULT_SLOTS = [
    ['08:30', '09:15'], ['09:20', '10:05'], ['10:20', '11:05'],
    ['11:30', '12:15'], ['13:30', '14:15'], ['14:30', '15:15'],
  ];
  const state = {
    mode: CFG.mode === 'hosted' ? 'hosted'
      : (CFG.mode === 'firebase' && CFG.firebase.apiKey && CFG.firebase.databaseURL ? 'firebase' : 'demo'),
    db: emptyDb(),
    uid: '',
    token: '',      // hosted session token
    profile: '',    // selected profile card
    profiles: [],
    auth: null,
    selected: null, // { kind: 'channel'|'dm', id }
    view: 'chat',
    canEditTimetable: false,
    poll: null,
    toastTimer: null,
  };

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------
  function emptyDb() {
    return {
      version: DB_VERSION,
      settings: { schoolName: CFG.schoolName || 'School Staff', adminCode: null, adminConfigured: false },
      adminUids: {}, departments: {}, users: {}, channels: {},
      messages: {}, dms: {}, dmMessages: {}, tasks: {}, timetable: {},
    };
  }
  const nowIso = () => new Date().toISOString();
  const uid = (p = 'id') => `${p}_${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36).slice(-4)}`;
  const slug = (s) => (s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || uid('x'));
  const fmtTime = (iso) => {
    try { return new Date(iso).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }); }
    catch { return ''; }
  };
  const escapeHtml = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ageText = (iso) => {
    const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
    if (!isFinite(mins) || mins < 1) return 'just now';
    if (mins < 60) return `${mins} min ago`;
    if (mins < 1440) return `${Math.floor(mins / 60)} hr ago`;
    return `${Math.floor(mins / 1440)} day(s) ago`;
  };
  const isOverdue = (t) => t.status !== 'done' && t.createdAt && (Date.now() - new Date(t.createdAt).getTime()) >= 4 * 3600000;
  const canCreateTask = (role, admin) => admin || ['admin', 'front_desk', 'coordinator'].includes(role);
  const canAssignTask = (role, admin) => canCreateTask(role, admin);
  const canChangeStatus = (task, uid0, role, admin) => admin || role === 'coordinator' || (role === 'peon' && task.assignedTo === uid0);

  function toast(text) {
    const el = $('toast');
    el.textContent = text;
    el.classList.remove('hidden');
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => el.classList.add('hidden'), 3200);
  }
  function errMsg(exc) {
    const raw = String(exc && exc.message || exc);
    const map = {
      EMAIL_EXISTS: 'That email is already registered.',
      INVALID_EMAIL: 'That email is not valid.',
      INVALID_PASSWORD: 'Incorrect password.',
      EMAIL_NOT_FOUND: 'No account found for that email.',
      WEAK_PASSWORD: 'Password must be at least 6 characters.',
      INVALID_ID_TOKEN: 'Your session expired. Sign in again.',
      USER_NOT_FOUND: 'Your session expired. Sign in again.',
    };
    if (raw.includes('permission_denied') || raw.includes('PERMISSION_DENIED')) return 'Permission denied. Check the admin code or database rules.';
    for (const [k, v] of Object.entries(map)) if (raw.includes(k)) return v;
    return raw;
  }

  // ------------------------------------------------------------------
  // Demo dataset (offline, stored in this browser only)
  // ------------------------------------------------------------------
  function demoSeed() {
    const db = emptyDb();
    db.settings.schoolName = CFG.schoolName || 'Greenwood School';
    db.settings.adminCode = CFG.demoAdminCode || 'ADMIN123';
    db.settings.adminConfigured = true;
    db.settings.timetableGrid = {
      classes: ['Grade 8 A', 'Grade 8 B', 'Grade 9 A', 'Grade 9 B', 'Grade 10 A', 'Grade 10 B'],
      slots: DEFAULT_SLOTS.map(([start, end]) => ({ start, end })),
    };
    const t = nowIso();
    const admin = 'usr_admin';
    db.adminUids = { [admin]: true };
    [
      [admin, 'You (Admin)', 'dept_office', 'admin'],
      ['usr_coord', 'Mrs. Nair (Coordinator)', 'dept_office', 'coordinator'],
      ['usr_office', 'Mr. Patel (Front Desk)', 'dept_office', 'front_desk'],
      ['usr_math', 'Ms. Rivera', 'dept_math', 'teacher'],
      ['usr_sci', 'Mr. Okafor', 'dept_science', 'teacher'],
      ['usr_eng', 'Mrs. Chen', 'dept_english', 'teacher'],
      ['usr_it', 'Mr. Brooks', 'dept_it', 'teacher'],
      ['usr_support', 'Ms. Joseph (Support Staff)', 'dept_office', 'non_teaching'],
      ['usr_peon1', 'Ravi (Peon)', '', 'peon'],
      ['usr_peon2', 'Suresh (Runner)', '', 'peon'],
      ['usr_gate', 'Gate Officer', '', 'gate'],
    ].forEach(([id, name, department, role]) => {
      db.users[id] = { name, email: '', department, role, active: true, createdAt: t };
    });
    [
      ['dept_math', 'Mathematics', '#4F46E5'],
      ['dept_science', 'Science', '#0EA5E9'],
      ['dept_english', 'English', '#10B981'],
      ['dept_office', 'Administration', '#F59E0B'],
      ['dept_it', 'IT', '#8B5CF6'],
    ].forEach(([id, name, color]) => { db.departments[id] = { name, color, description: '', createdAt: t }; });
    [
      ['ch_general', 'All Staff', 'all', 'discussion'],
      ['ch_announcements', 'School Announcements', 'all', 'announcement'],
      ['ch_math', 'Mathematics', 'dept_math', 'discussion'],
      ['ch_science', 'Science', 'dept_science', 'discussion'],
      ['ch_english', 'English', 'dept_english', 'discussion'],
      ['ch_office', 'Administration', 'dept_office', 'discussion'],
      ['ch_it', 'IT', 'dept_it', 'discussion'],
    ].forEach(([id, name, department, type]) => { db.channels[id] = { name, department, type, description: '', createdAt: t }; });
    const say = (cid, senderId, text, pinned = false) => {
      const mid = uid('msg');
      (db.messages[cid] ||= {})[mid] = {
        text, senderId, senderName: db.users[senderId].name, createdAt: t, pinned,
      };
    };
    say('ch_announcements', admin, 'Welcome to Staff Connect! Check this channel for official notices.', true);
    say('ch_general', admin, 'Good morning everyone — happy to have the whole team here.');
    say('ch_general', 'usr_math', 'The new term timetable is posted in the office.');
    say('ch_math', 'usr_math', 'Department planning is after school on Tuesday.');
    say('ch_science', 'usr_sci', 'Please label all lab kits with your class period.');
    db.dms.dm_1 = { participants: [admin, 'usr_math'], createdAt: t };
    db.dmMessages.dm_1 = {};
    say('dm_1', admin, 'Hi! Could you cover my playground duty on Thursday?');
    say('dm_1', 'usr_math', 'Of course, no problem at all.');
    const demoTask = (title, assignee, type, details, location, status, priority = 'normal') => {
      const id = uid('task');
      db.tasks[id] = {
        id, title, details, type, location, priority,
        createdBy: admin, createdByName: db.users[admin].name,
        assignedTo: assignee, assignedToName: db.users[assignee]?.name || '',
        status, createdAt: t, updatedAt: t,
        acceptedAt: status !== 'assigned' ? t : '', completedAt: status === 'done' ? t : '',
        history: [{ at: t, by: admin, byName: db.users[admin].name, action: 'created', text: 'Task created' }],
      };
    };
    demoTask('Call Aarav Sharma to the front office', 'usr_peon1', 'Call a student', 'Parent is waiting at reception.', 'Class 7B', 'assigned', 'urgent');
    demoTask('Deliver Grade 9 circular to staff room', 'usr_peon2', 'Deliver file / circular', 'Signed circulars for all teachers.', 'Staff Room', 'accepted');
    demoTask('Carry science lab kits to Room 204', 'usr_peon1', 'Carry materials', 'Two boxes, handle with care.', 'Science Lab', 'in_progress');
    demoTask('Escort visitor to Principal office', 'usr_peon2', 'Escort visitor', 'Appointment at 11 AM.', 'Main Gate', 'done');
    [
      ['Monday', '08:30', '09:15', 'Mathematics', 'Grade 9 A', 'usr_math', 'Room 101'],
      ['Monday', '09:20', '10:05', 'English', 'Grade 8 B', 'usr_eng', 'Room 103'],
      ['Monday', '10:20', '11:05', 'Science', 'Grade 10 A', 'usr_sci', 'Science Lab'],
      ['Tuesday', '08:30', '09:15', 'Science', 'Grade 9 A', 'usr_sci', 'Science Lab'],
      ['Tuesday', '09:20', '10:05', 'Mathematics', 'Grade 10 B', 'usr_math', 'Room 101'],
      ['Wednesday', '08:30', '09:15', 'English', 'Grade 9 A', 'usr_eng', 'Room 103'],
      ['Wednesday', '10:20', '11:05', 'IT', 'Grade 8 A', 'usr_it', 'Computer Lab'],
      ['Thursday', '09:20', '10:05', 'Mathematics', 'Grade 8 B', 'usr_math', 'Room 101'],
      ['Friday', '08:30', '09:15', 'Science', 'Grade 8 A', 'usr_sci', 'Science Lab'],
      ['Friday', '10:20', '11:05', 'IT', 'Grade 9 B', 'usr_it', 'Computer Lab'],
    ].forEach(([day, start, end, subject, klass, teacherId, room], i) => {
      const id = 'tt_demo_' + (i + 1);
      db.timetable[id] = { id, day, start, end, subject, class: klass, teacherId, room, createdAt: t };
    });
    return db;
  }
  // remove accidental dm messages from messages map generated by `say`
  function cleanDemoSeed() {
    const db = demoSeed();
    delete db.messages.dm_1;
    return db;
  }

  const localStore = {
    load() {
      try {
        const raw = localStorage.getItem(DEMO_KEY);
        if (raw) {
          const db = JSON.parse(raw);
          if (db && db.users && db.version === DB_VERSION) return Object.assign(emptyDb(), db);
        }
      } catch {}
      const db = cleanDemoSeed();
      localStorage.setItem(DEMO_KEY, JSON.stringify(db));
      return db;
    },
    write(db) { localStorage.setItem(DEMO_KEY, JSON.stringify(db)); },
    async fetchAll() { return localStore.load(); },
    async put(path, value) {
      const db = localStore.load();
      const parts = path.split('/').filter(Boolean);
      if (path === 'settings/adminSecret') { db.settings.adminCode = value; }
      else if (path === 'settings/adminConfigured') { db.settings.adminConfigured = true; }
      else if (path === 'settings/timetableGrid') { db.settings.timetableGrid = value; }
      else if (parts[0] === 'adminClaims') { db._claim = value; }
      else if (parts[0] === 'adminUids') { db.adminUids[parts[1]] = value; }
      else if (parts[0] === 'users') { db.users[parts[1]] = Object.assign(db.users[parts[1]] || {}, value); }
      else if (parts[0] === 'departments') { db.departments[parts[1]] = Object.assign(db.departments[parts[1]] || {}, value); }
      else if (parts[0] === 'channels') { db.channels[parts[1]] = Object.assign(db.channels[parts[1]] || {}, value); }
      else if (parts[0] === 'messages') { (db.messages[parts[1]] ||= {})[parts[2]] = value; }
      else if (parts[0] === 'dmMessages') { (db.dmMessages[parts[1]] ||= {})[parts[2]] = value; }
      else if (parts[0] === 'dms') { db.dms[parts[1]] = value; }
      else if (parts[0] === 'tasks') { db.tasks[parts[1]] = Object.assign(db.tasks[parts[1]] || {}, value); }
      else if (parts[0] === 'timetable') { db.timetable[parts[1]] = Object.assign(db.timetable[parts[1]] || {}, value); }
      else if (parts[0] === 'credentials') {
        if (db.users[parts[1]]) db.users[parts[1]].username = value.username;
      }
      localStore.write(db);
      return value;
    },
    async patch(path, value) {
      const db = localStore.load();
      const parts = path.split('/').filter(Boolean);
      const target = parts.length === 2 && db[parts[0]] ? (db[parts[0]][parts[1]] ||= {})
        : parts.length === 3 && db[parts[0]] && db[parts[0]][parts[1]] ? (db[parts[0]][parts[1]][parts[2]] ||= {}) : null;
      if (target) Object.assign(target, value);
      localStore.write(db);
    },
    async del(path) {
      const db = localStore.load();
      const parts = path.split('/').filter(Boolean);
      if (parts[0] === 'adminClaims') delete db._claim;
      else if (parts.length === 2 && db[parts[0]]) delete db[parts[0]][parts[1]];
      else if (parts.length === 3 && db[parts[0]] && db[parts[0]][parts[1]]) delete db[parts[0]][parts[1]][parts[2]];
      localStore.write(db);
    },
    async reset() { localStorage.removeItem(DEMO_KEY); },
  };

  // ------------------------------------------------------------------
  // Firebase REST store
  // ------------------------------------------------------------------
  function loadSession() {
    try { return JSON.parse(localStorage.getItem(SESSION_KEY) || '{}'); } catch { return {}; }
  }
  function saveSession(data) { localStorage.setItem(SESSION_KEY, JSON.stringify(data)); }

  function authReq(path, payload) {
    const url = `https://identitytoolkit.googleapis.com/v1/${path}?key=${encodeURIComponent(CFG.firebase.apiKey)}`;
    return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
      .then(async (r) => {
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data.error?.message || `Auth error ${r.status}`);
        return data;
      });
  }
  function storeAuth(data) {
    state.auth = {
      idToken: data.idToken || state.auth?.idToken || '',
      refreshToken: data.refreshToken || state.auth?.refreshToken || '',
      localId: data.localId || state.auth?.localId || '',
      email: data.email || state.auth?.email || '',
      displayName: data.displayName || state.auth?.displayName || '',
      expiresAt: Date.now() + Number(data.expiresIn || 3600) * 1000 - 120000,
    };
    state.uid = state.auth.localId;
    saveSession({ ...sessionBase(), auth: state.auth });
  }
  function sessionBase() { return { mode: state.mode }; }

  async function ensureToken() {
    if (!state.auth) throw new Error('Sign in first');
    if (state.auth.expiresAt && Date.now() >= state.auth.expiresAt && state.auth.refreshToken) {
      const r = await fetch(`https://securetoken.googleapis.com/v1/token?key=${encodeURIComponent(CFG.firebase.apiKey)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ grant_type: 'refresh_token', refresh_token: state.auth.refreshToken }),
      });
      if (!r.ok) throw new Error('Session expired. Please sign in again.');
      storeAuth(await r.json());
    }
    return state.auth.idToken;
  }

  async function fbReq(method, path, body) {
    const token = await ensureToken();
    const url = `${CFG.firebase.databaseURL.replace(/\/$/, '')}/${path.replace(/^\/|\/$/g, '')}.json?auth=${encodeURIComponent(token)}`;
    const opts = { method, headers: {} };
    if (body !== undefined && body !== null) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(url, opts);
    const text = await r.text();
    if (!r.ok) throw new Error(text || `Database error ${r.status}`);
    return text ? JSON.parse(text) : null;
  }

  const firebaseStore = {
    async fetchAll() {
      const data = await fbReq('GET', '');
      return Object.assign(emptyDb(), data && typeof data === 'object' ? data : {});
    },
    put: (path, value) => fbReq('PUT', path, value),
    patch: (path, value) => fbReq('PATCH', path, value),
    del: (path) => fbReq('DELETE', path),
  };

  const hostedHeaders = () => ({
    'Content-Type': 'application/json',
    'Authorization': 'Bearer ' + state.token,
  });

  async function hostedAction(op, path, value) {
    const r = await fetch('/api/action', {
      method: 'POST', headers: hostedHeaders(),
      body: JSON.stringify({ op, path, value, uid: state.uid }),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.detail || `Request failed (${r.status})`);
    if (data.db) { state.db = data.db; render(); }
    return data;
  }
  const hostedStore = {
    async fetchAll() {
      // Render's free web service takes ~1 minute to wake after idle spin-down.
      for (let attempt = 0; attempt < 18; attempt++) {
        try {
          const r = await fetch('/api/state', { headers: hostedHeaders() });
          if (r.ok) return Object.assign(emptyDb(), await r.json());
          if (r.status < 500) throw new Error(`Server error (${r.status})`);
        } catch (exc) {
          if (String(exc.message).startsWith('Server error')) throw exc;
        }
        if (attempt === 0) toast('Server is waking up — please wait a moment…');
        await new Promise((resolve) => setTimeout(resolve, 5000));
      }
      throw new Error('Server is still waking up. Please reload in a minute.');
    },
    put: (path, value) => hostedAction('put', path, value),
    patch: (path, value) => hostedAction('patch', path, value),
    del: (path) => hostedAction('del', path),
  };
  const store = () => (state.mode === 'firebase' ? firebaseStore : state.mode === 'hosted' ? hostedStore : localStore);

  // ------------------------------------------------------------------
  // Unified operations
  // ------------------------------------------------------------------
  async function fetchAll() { return store().fetchAll(); }
  async function put(path, value) { await store().put(path, value); await sync(); }
  async function patch(path, value) { await store().patch(path, value); await sync(); }
  async function del(path) { await store().del(path); await sync(); }

  async function setupAdminCode(code) {
    const uid0 = state.uid || 'usr_admin';
    await store().put('settings/adminSecret', code);
    await store().put('settings/adminConfigured', true);
    await store().put(`adminClaims/${uid0}`, code);
    await store().put(`adminUids/${uid0}`, true);
    await store().del(`adminClaims/${uid0}`);
    await store().patch(`users/${uid0}`, { role: 'admin' });
    await sync();
  }
  async function claimAdmin(code) {
    if (state.mode === 'hosted') {
      const r = await fetch('/api/action', {
        method: 'POST', headers: hostedHeaders(),
        body: JSON.stringify({ op: 'claim_admin', code, uid: state.uid }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) return false;
      if (data.db) { state.db = data.db; render(); }
      return true;
    }
    if (state.mode === 'demo') {
      const db = await fetchAll();
      if (String(db.settings.adminCode || '') !== code) return false;
      await put(`adminUids/${state.uid}`, true);
      await patch(`users/${state.uid}`, { role: 'admin' });
      return true;
    }
    try { await store().put(`adminClaims/${state.uid}`, code); }
    catch { return false; }
    try {
      await store().put(`adminUids/${state.uid}`, true);
      await store().patch(`users/${state.uid}`, { role: 'admin' });
    } finally {
      await store().del(`adminClaims/${state.uid}`);
    }
    await sync();
    return true;
  }

  const isAdmin = () => Boolean(state.db.adminUids?.[state.uid]) || state.db.users?.[state.uid]?.role === 'admin';
  const userDept = () => state.db.users?.[state.uid]?.department || '';
  const deptName = (did) => state.db.departments?.[did]?.name || (did === 'all' ? 'All Staff' : 'Unassigned');

  function visibleChannels() {
    const role = state.db.users?.[state.uid]?.role || '';
    const broad = isAdmin() || ['front_desk', 'coordinator'].includes(role);
    return Object.entries(state.db.channels || {})
      .filter(([, ch]) => broad || ['all', userDept()].includes(ch.department || 'all'))
      .sort((a, b) => (a[1].department === 'all' ? 0 : 1) - (b[1].department === 'all' ? 0 : 1) || (a[1].name || '').localeCompare(b[1].name || ''));
  }
  function visibleDms() {
    return Object.entries(state.db.dms || {})
      .filter(([, dm]) => (dm.participants || []).includes(state.uid))
      .sort((a, b) => String(b[1].createdAt || '').localeCompare(String(a[1].createdAt || '')));
  }
  function dmPartner(dm) {
    const other = (dm.participants || []).find((p) => p !== state.uid);
    return state.db.users?.[other]?.name || 'Staff member';
  }
  function sortedMsgs(map) {
    return Object.entries(map || {}).sort((a, b) => String(a[1].createdAt || '').localeCompare(String(b[1].createdAt || '')) || a[0].localeCompare(b[0]));
  }

  // ------------------------------------------------------------------
  // Rendering
  // ------------------------------------------------------------------
  async function sync() {
    try {
      state.db = await fetchAll();
      if (state.mode === 'demo' && !state.uid) state.uid = 'usr_admin';
      if (state.mode === 'firebase' && state.auth && !state.db.users?.[state.uid]) {
        const dept = Object.keys(state.db.departments || {}).sort()[0] || '';
        await store().patch(`users/${state.uid}`, {
          name: state.auth.displayName || (state.auth.email || 'Staff').split('@')[0],
          email: state.auth.email, department: dept, role: 'user', active: true, createdAt: nowIso(),
        });
        state.db = await fetchAll();
      }
      render();
    } catch (exc) {
      if (String(exc.message).includes('Session expired') || String(exc.message).includes('INVALID_ID_TOKEN')) {
        state.auth = null; saveSession({ mode: 'firebase' }); showLogin();
      } else toast(errMsg(exc));
    }
  }

  function render() {
    const db = state.db;
    const schoolTitle = db.settings?.schoolName || CFG.schoolName || 'School Staff';
    $('schoolName').textContent = schoolTitle;
    $('headerSchool').textContent = schoolTitle;
    $('adminBadge').classList.toggle('hidden', !isAdmin());
    $('btnAdminPanel').classList.toggle('hidden', !isAdmin());
    $('btnUnlock').classList.toggle('hidden', isAdmin());
    $('btnAddChannel').classList.toggle('hidden', !isAdmin());
    $('btnAnnounce').classList.toggle('hidden', !isAdmin());
    const me = db.users?.[state.uid] || {};
    $('userName').textContent = me.name || 'Staff';
    const cleanName = (me.name || '').replace(/\(.*?\)/g, '').trim();
    const initials = cleanName && cleanName.toLowerCase() !== 'you'
      ? cleanName.split(/\s+/).slice(0, 2).map((w) => w[0] || '').join('').toUpperCase() : 'SC';
    $('userAvatar').textContent = initials || 'SC';
    $('userRole').textContent = `${isAdmin() ? 'Admin • ' : ''}${ROLES[me.role] || 'Staff'} • ${deptName(me.department)}`;
    const tasks = db.tasks || {};
    const openCount = Object.values(tasks).filter((t) => t.status !== 'done').length;
    const mineCount = Object.values(tasks).filter((t) => t.assignedTo === state.uid && t.status !== 'done').length;
    $('taskCount').textContent = mineCount || openCount;
    $('sideTaskCount').textContent = mineCount || openCount;
    $('btnNewTask').classList.toggle('hidden', !canCreateTask(me.role, isAdmin()));
    const canEditTimetable = isAdmin();
    state.canEditTimetable = canEditTimetable;
    $('viewTimetable').classList.remove('hidden');
    $('sideTimetable').classList.remove('hidden');
    $('btnAddPeriod').classList.toggle('hidden', !canEditTimetable);
    $('btnAddClass').classList.toggle('hidden', !canEditTimetable);
    $('btnAddSlot').classList.toggle('hidden', !canEditTimetable);
    $('ttStaffWrap').classList.toggle('hidden', !canEditTimetable);
    $('ttMine').closest('label').classList.toggle('hidden', canEditTimetable);
    if (canEditTimetable) populateStaffFilter();
    const canStaff = isAdmin();
    $('viewStaff').classList.toggle('hidden', !canStaff);
    $('sideStaff').classList.toggle('hidden', !canStaff);
    $('btnAddStaff').classList.toggle('hidden', !canStaff);
    $('sideStaffCount').textContent = Object.keys(db.users || {}).length;
    if (!canStaff && state.view === 'staff') state.view = 'chat';

    if (!state.selected || !selectionValid()) {
      const first = visibleChannels()[0];
      state.selected = first ? { kind: 'channel', id: first[0] } : null;
    }
    renderSidebar();
    renderChat();
    renderTasks();
    renderTimetable();
    renderStaffView();
  }

  function switchView(view) {
    state.view = view;
    $('chatView').classList.toggle('hidden', view !== 'chat');
    $('tasksView').classList.toggle('hidden', view !== 'tasks');
    $('timetableView').classList.toggle('hidden', view !== 'timetable');
    $('staffView').classList.toggle('hidden', view !== 'staff');
    $('viewChat').classList.toggle('active', view === 'chat');
    $('viewTasks').classList.toggle('active', view === 'tasks');
    $('viewTimetable').classList.toggle('active', view === 'timetable');
    $('viewStaff').classList.toggle('active', view === 'staff');
    $('sideChat').classList.toggle('active', view === 'chat');
    $('sideTasks').classList.toggle('active', view === 'tasks');
    $('sideTimetable').classList.toggle('active', view === 'timetable');
    $('sideStaff').classList.toggle('active', view === 'staff');
    if (view === 'timetable') renderTimetable();
    if (view === 'staff') renderStaffView();
  }

  function activeStaff() {
    return Object.entries(state.db.users || {})
      .filter(([, u]) => u.active !== false)
      .sort((a, b) => String(a[1].name || a[0]).localeCompare(String(b[1].name || b[0])));
  }

  function staffOptionsHtml(selectedId) {
    return activeStaff().map(([id, u]) => {
      const role = ROLES[u.role] || 'Staff';
      return `<option value="${escapeHtml(id)}" ${selectedId === id ? 'selected' : ''}>${escapeHtml(u.name || id)} — ${escapeHtml(role)}</option>`;
    }).join('');
  }

  function populateStaffFilter() {
    const sel = $('ttStaffFilter');
    const current = sel.value || 'all';
    sel.innerHTML = '<option value="all">All staff</option>' + staffOptionsHtml('');
    sel.value = activeStaff().some(([id]) => id === current) ? current : 'all';
  }

  function gridSettings() {
    const g = state.db.settings?.timetableGrid || {};
    const configured = Array.isArray(g.classes)
      ? g.classes.map((c) => String(c).trim()).filter(Boolean) : [];
    const classes = configured.length
      ? configured
      : [...new Set(Object.values(state.db.timetable || {}).map((p) => p.class).filter(Boolean))].sort();
    const slots = Array.isArray(g.slots) && g.slots.length
      ? g.slots : DEFAULT_SLOTS.map(([start, end]) => ({ start, end }));
    return { classes, slots };
  }

  async function saveGrid(next, msg = 'Timetable grid updated.') {
    await put('settings/timetableGrid', next);
    toast(msg);
  }

  function wirePresets() {
    document.querySelectorAll('.tt-preset').forEach((btn) => {
      btn.onclick = () => {
        const form = $('modalRoot').querySelector('form');
        form.start.value = btn.dataset.start;
        form.end.value = btn.dataset.end;
      };
    });
  }

  function presetsHtml() {
    return '<div class="hint">Quick presets: ' + DEFAULT_SLOTS
      .map(([s, e]) => `<button type="button" class="btn small tt-preset" data-start="${s}" data-end="${e}">${s}–${e}</button>`).join(' ')
      + '</div>';
  }

  function renderTimetable() {
    const db = state.db;
    const admin = isAdmin();
    const { classes, slots } = gridSettings();
    const day = $('ttDay').value || 'Monday';
    const staffFilter = admin ? ($('ttStaffFilter').value || 'all') : 'all';
    const mineOnly = !admin && $('ttMine').checked;
    const dayPeriods = Object.values(db.timetable || {}).filter((p) => p.day === day);
    const cellKey = (klass, s) => `${klass}|${s.start}|${s.end}`;
    const byCell = new Map();
    dayPeriods.forEach((p) => byCell.set(cellKey(p.class || '', p), p));
    const slotSet = new Set(slots.map((s) => `${s.start}|${s.end}`));
    const classSet = new Set(classes);
    const outside = dayPeriods.filter((p) => !slotSet.has(`${p.start}|${p.end}`) || !classSet.has(p.class || ''));

    $('ttStats').innerHTML = `<span class="stat">${escapeHtml(day)}</span>`
      + `<span class="stat">Classes: ${classes.length}</span>`
      + `<span class="stat">Time slots: ${slots.length}</span>`
      + `<span class="stat">Periods: ${dayPeriods.length}</span>`;

    const wrap = $('timetableList');
    let html = (slots.length > 3
      ? '<div class="grid-hint mobile-only">Swipe sideways to see more time slots →</div>' : '')
      + '<table id="timetableGrid" class="tt-grid"><thead><tr><th class="grid-corner">Class / Time</th>';
    slots.forEach((s, i) => {
      html += `<th class="grid-slot${admin ? ' editable' : ''}" data-slot="${i}"`
        + `${admin ? ' title="Click to edit or remove this time column"' : ''}>`
        + `<span class="slot-time">${escapeHtml(s.start)} – ${escapeHtml(s.end)}</span>`
        + (admin ? '<span class="grid-pencil" aria-hidden="true">✎</span>' : '') + '</th>';
    });
    html += '</tr></thead><tbody>';
    classes.forEach((klass, r) => {
      html += `<tr><th class="grid-class${admin ? ' editable' : ''}" data-class="${escapeHtml(klass)}" data-row="${r}"`
        + `${admin ? ' title="Click to rename or remove this class row"' : ''}>`
        + `<span>${escapeHtml(klass)}</span>`
        + (admin ? '<span class="grid-pencil" aria-hidden="true">✎</span>' : '') + '</th>';
      slots.forEach((s, c) => {
        const p = byCell.get(cellKey(klass, s));
        const dim = (staffFilter !== 'all' && (!p || p.teacherId !== staffFilter))
          || (mineOnly && (!p || p.teacherId !== state.uid));
        const own = p && p.teacherId === state.uid;
        html += `<td class="grid-cell${dim ? ' dim' : ''}${own ? ' mine' : ''}"`
          + ` data-row="${r}" data-col="${c}" data-class="${escapeHtml(klass)}" data-slot="${c}"`
          + `${admin ? ' title="Click to assign or edit this period"' : ''}>`;
        if (p) {
          const staff = db.users?.[p.teacherId];
          const staffName = staff?.name || 'Unassigned';
          html += `<div class="grid-period${own ? ' mine' : ''}">`
            + `<div class="gp-subject">${escapeHtml(p.subject || 'Period')}</div>`
            + `<div class="gp-staff">${escapeHtml(staffName)}</div>`
            + (p.room ? `<div class="gp-room">${escapeHtml(p.room)}</div>` : '')
            + (admin ? '<button type="button" class="gp-del" aria-label="Delete period">×</button>' : '')
            + '</div>';
        } else if (admin) {
          html += '<button type="button" class="grid-add" aria-label="Assign period">+</button>';
        } else {
          html += '<span class="grid-dash">—</span>';
        }
        html += '</td>';
      });
      html += '</tr>';
    });
    html += '</tbody></table>';
    if (admin && outside.length) {
      html += `<div class="tt-outside"><b>${outside.length} period(s) outside the grid</b> — open one to align it with a class row and time column, or delete it.<div class="tt-outside-list">`
        + outside.map((p) => `<button type="button" class="btn small tt-outside-btn" data-id="${escapeHtml(p.id)}">${escapeHtml(p.day)} ${escapeHtml(p.start)}–${escapeHtml(p.end)} · ${escapeHtml(p.class || 'No class')} · ${escapeHtml(p.subject || 'Period')}</button>`).join(' ')
        + '</div></div>';
    }
    wrap.innerHTML = html;

    wrap.querySelectorAll('th.grid-slot').forEach((th) => {
      th.onclick = () => { if (admin) showSlotDialog(Number(th.dataset.slot)); };
    });
    wrap.querySelectorAll('th.grid-class').forEach((th) => {
      th.onclick = () => { if (admin) showClassDialog(Number(th.dataset.row)); };
    });
    wrap.querySelectorAll('td.grid-cell').forEach((td) => {
      td.onclick = (ev) => {
        if (!admin || ev.target.closest('.gp-del')) return;
        const r = Number(td.dataset.row), c = Number(td.dataset.col);
        const klass = classes[r], s = slots[c];
        showPeriodDialog(byCell.get(cellKey(klass, s)), { day, class: klass, start: s.start, end: s.end });
      };
    });
    wrap.querySelectorAll('.gp-del').forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        const td = btn.closest('td');
        const p = byCell.get(cellKey(classes[Number(td.dataset.row)], slots[Number(td.dataset.col)]));
        if (p && confirm(`Delete ${p.subject || 'this period'}?`)) del(`timetable/${p.id}`).catch(showErr);
      };
    });
    wrap.querySelectorAll('.tt-outside-btn').forEach((btn) => {
      btn.onclick = () => {
        const p = Object.values(state.db.timetable || {}).find((x) => x.id === btn.dataset.id);
        if (p) showPeriodDialog(p);
      };
    });
  }

  function showSlotDialog(index) {
    if (!isAdmin()) return;
    const { classes, slots } = gridSettings();
    const editing = index != null;
    const slot = editing ? slots[index] : null;
    openFormModal(editing ? 'Edit time column' : 'Add time column', `
      ${editing ? '<div class="hint">Changing this timing updates the column across all days. Delete removes the column and its periods.</div>'
        : '<div class="hint">Time columns are shared across every day of the timetable grid.</div>'}
      <div class="row"><label style="flex:1">Start time<input name="start" type="time" value="${escapeHtml(slot?.start || '15:30')}" required></label>
      <label style="flex:1">End time<input name="end" type="time" value="${escapeHtml(slot?.end || '16:15')}" required></label></div>
      ${presetsHtml()}
      ${editing ? '<button type="button" class="btn danger full" id="btnDelSlot">Delete this time column</button>' : ''}
    `, async (form) => {
      const next = { classes, slots: slots.map((s) => ({ ...s })) };
      if (editing) next.slots[index] = { start: form.start.value, end: form.end.value };
      else next.slots.push({ start: form.start.value, end: form.end.value });
      next.slots.sort((a, b) => a.start.localeCompare(b.start));
      await saveGrid(next, editing ? 'Time column updated.' : 'Time column added.');
    });
    wirePresets();
    const delBtn = $('btnDelSlot');
    if (delBtn) delBtn.onclick = async () => {
      if (!confirm('Delete this time column and all periods scheduled in it?')) return;
      const gone = slots[index];
      const matching = Object.values(state.db.timetable || {})
        .filter((p) => p.start === gone.start && p.end === gone.end);
      for (const p of matching) await del(`timetable/${p.id}`);
      await saveGrid({ classes, slots: slots.filter((_, i) => i !== index) }, 'Time column removed.');
    };
  }

  function showClassDialog(index) {
    if (!isAdmin()) return;
    const { classes, slots } = gridSettings();
    const editing = index != null;
    const klass = editing ? classes[index] : '';
    openFormModal(editing ? 'Edit class row' : 'Add class row', `
      ${editing ? '<div class="hint">Renaming updates this row on every device. Delete removes the row and its periods.</div>'
        : '<div class="hint">Classes appear as rows in the timetable grid on every device.</div>'}
      <label>Class name<input name="label" value="${escapeHtml(klass)}" required maxlength="60" placeholder="e.g. Grade 11 A"></label>
      ${editing ? '<button type="button" class="btn danger full" id="btnDelClass">Delete this class row</button>' : ''}
    `, async (form) => {
      const name = form.label.value.trim();
      const nextClasses = [...classes];
      if (editing) nextClasses[index] = name;
      else nextClasses.push(name);
      await saveGrid({ classes: [...new Set(nextClasses)], slots }, editing ? 'Class row updated.' : 'Class row added.');
    });
    const delBtn = $('btnDelClass');
    if (delBtn) delBtn.onclick = async () => {
      if (!confirm(`Delete class "${klass}" and all periods scheduled for it?`)) return;
      const matching = Object.values(state.db.timetable || {}).filter((p) => p.class === klass);
      for (const p of matching) await del(`timetable/${p.id}`);
      await saveGrid({ classes: classes.filter((_, i) => i !== index), slots }, 'Class row removed.');
    };
  }

  function showPeriodDialog(period, prefill = {}) {
    if (!isAdmin()) return;
    const editing = Boolean(period);
    const { classes, slots } = gridSettings();
    const day = period?.day || prefill.day || $('ttDay').value || 'Monday';
    const klass = period?.class || prefill.class || classes[0] || '';
    const defaultStaff = period?.teacherId || activeStaff()[0]?.[0] || state.uid;
    openFormModal(editing ? 'Edit period' : 'Assign period to class & time', `
      <label>Class (row)<input name="class" list="ttClassList" value="${escapeHtml(klass)}" required placeholder="e.g. Grade 9 A" maxlength="60"></label>
      <datalist id="ttClassList">${classes.map((c) => `<option value="${escapeHtml(c)}">`).join('')}</datalist>
      <label>Day<select name="day">${DAYS.map((d) => `<option ${day === d ? 'selected' : ''}>${d}</option>`).join('')}</select></label>
      <div class="row"><label style="flex:1">Start time<input name="start" type="time" value="${escapeHtml(period?.start || prefill.start || '08:30')}" required></label>
      <label style="flex:1">End time<input name="end" type="time" value="${escapeHtml(period?.end || prefill.end || '09:15')}" required></label></div>
      ${presetsHtml()}
      <label>Subject<input name="subject" value="${escapeHtml(period?.subject || '')}" required placeholder="e.g. Mathematics"></label>
      <div class="row"><label style="flex:1">Assigned staff<select name="teacherId">${staffOptionsHtml(defaultStaff)}</select></label>
      <label style="flex:1">Room<input name="room" value="${escapeHtml(period?.room || '')}" placeholder="e.g. Room 101"></label></div>
      ${editing ? '<button type="button" class="btn danger full" id="btnDelPeriod">Delete this period</button>' : ''}
    `, async (form) => {
      const name = form.class.value.trim();
      const start = form.start.value, end = form.end.value;
      const nextClasses = classes.includes(name) ? classes : [...classes, name];
      const nextSlots = slots.some((s) => s.start === start && s.end === end)
        ? slots : [...slots, { start, end }].sort((a, b) => a.start.localeCompare(b.start));
      if (nextClasses.length !== classes.length || nextSlots.length !== slots.length) {
        await saveGrid({ classes: nextClasses, slots: nextSlots });
      }
      const entry = {
        day: form.day.value, start, end,
        subject: form.subject.value.trim(), class: name,
        room: form.room.value.trim(),
        teacherId: form.teacherId.value,
        createdAt: period?.createdAt || nowIso(),
      };
      const id = editing ? period.id : 'tt_' + Math.random().toString(36).slice(2, 10);
      await put(`timetable/${id}`, entry);
      toast(editing ? 'Period updated.' : 'Period assigned.');
    });
    wirePresets();
    const delBtn = $('btnDelPeriod');
    if (delBtn) delBtn.onclick = () => {
      if (confirm('Delete this period?')) {
        $('modalRoot').classList.add('hidden');
        del(`timetable/${period.id}`).catch(showErr);
      }
    };
  }

  // ------------------------------------------------------------------
  // Staff management (admin only)
  // ------------------------------------------------------------------
  function renderStaffView() {
    const db = state.db;
    const users = Object.entries(db.users || {});
    const active = users.filter(([, u]) => u.active !== false).length;
    const admins = users.filter(([id, u]) => db.adminUids?.[id] || u.role === 'admin').length;
    $('staffStats').innerHTML = `<span class="stat">Total staff: ${users.length}</span>`
      + `<span class="stat">Active: ${active}</span>`
      + `<span class="stat">Admins: ${admins}</span>`
      + `<span class="stat">Departments: ${Object.keys(db.departments || {}).length}</span>`;

    const deptSel = $('staffDeptFilter');
    const roleSel = $('staffRoleFilter');
    const deptVal = deptSel.value || '';
    const roleVal = roleSel.value || '';
    deptSel.innerHTML = '<option value="">All departments</option>' + Object.entries(db.departments || {})
      .map(([id, d]) => `<option value="${escapeHtml(id)}">${escapeHtml(d.name || id)}</option>`).join('');
    roleSel.innerHTML = '<option value="">All roles</option>' + Object.entries(ROLES)
      .map(([id, label]) => `<option value="${escapeHtml(id)}">${escapeHtml(label)}</option>`).join('');
    deptSel.value = deptVal;
    roleSel.value = roleVal;

    const q = ($('staffSearch').value || '').trim().toLowerCase();
    let items = users.filter(([id, u]) => {
      if (deptVal && u.department !== deptVal) return false;
      if (roleVal && u.role !== roleVal) return false;
      if (q && !`${u.name || ''} ${u.username || ''} ${u.email || ''} ${id}`.toLowerCase().includes(q)) return false;
      return true;
    });
    items.sort((a, b) => String(a[1].name || a[0]).localeCompare(String(b[1].name || b[0])));

    const list = $('staffList');
    list.innerHTML = '';
    if (!items.length) {
      list.innerHTML = '<p class="empty-chat">No staff match this filter.</p>';
      return;
    }
    items.forEach(([id, u]) => {
      const admin = Boolean(db.adminUids?.[id]);
      const card = document.createElement('div');
      card.className = 'staff-card' + (u.active === false ? ' disabled' : '');
      const chips = `<span class="staff-chip">${escapeHtml(ROLES[u.role] || 'Staff')}</span>`
        + (admin ? '<span class="staff-chip admin">Admin</span>' : '')
        + (u.active === false ? '<span class="staff-chip off">Disabled</span>' : '');
      card.innerHTML = `<div class="staff-top"><span class="staff-name">${escapeHtml(u.name || id)}</span>${chips}</div>`
        + `<div class="staff-meta">${escapeHtml(deptName(u.department))}${u.username ? ' • login: ' + escapeHtml(u.username) : ''}${u.email ? ' • ' + escapeHtml(u.email) : ''}</div>`;
      const acts = document.createElement('div');
      acts.className = 'staff-actions';
      const button = (label, cls, fn) => {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'btn small ' + cls; b.textContent = label; b.onclick = fn;
        acts.appendChild(b);
      };
      const run = (fn) => () => { try { fn().catch(showErr); } catch (e) { showErr(e); } };
      button('Edit', '', () => showStaffDialog(u, id));
      button(admin ? 'Revoke admin' : 'Grant admin', '', run(async () => {
        if (admin) await del(`adminUids/${id}`);
        else await put(`adminUids/${id}`, true);
        toast(admin ? 'Admin access revoked.' : 'Admin access granted.');
      }));
      button(u.active === false ? 'Enable' : 'Disable', '', run(() =>
        patch(`users/${id}`, { active: u.active === false })));
      button('Remove', 'danger', run(async () => {
        if (!confirm(`Remove ${u.name || id} from the staff list?`)) return;
        await del(`users/${id}`);
        toast('Staff member removed.');
      }));
      card.appendChild(acts);
      list.appendChild(card);
    });
  }

  function showStaffDialog(existing, id) {
    const db = state.db;
    const editing = Boolean(existing);
    const hosted = state.mode === 'hosted';
    const roleKeys = Object.keys(ROLES);
    const deptOptions = '<option value="">Unassigned</option>' + Object.entries(db.departments || {})
      .map(([did, d]) => `<option value="${escapeHtml(did)}" ${existing?.department === did ? 'selected' : ''}>${escapeHtml(d.name || did)}</option>`).join('');
    const roleOptions = roleKeys.map((r) =>
      `<option value="${escapeHtml(r)}" ${(existing?.role || 'teacher') === r ? 'selected' : ''}>${escapeHtml(ROLES[r])}</option>`).join('');
    openFormModal(editing ? `Edit ${existing.name || id}` : 'Add staff member', `
      <label>Full name<input name="fullName" value="${escapeHtml(existing?.name || '')}" required placeholder="e.g. Anita Sharma"></label>
      <div class="row"><label style="flex:1">Department<select name="department">${deptOptions}</select></label>
      <label style="flex:1">Job role<select name="role">${roleOptions}</select></label></div>
      ${hosted ? `<label>Login username<input name="username" value="${escapeHtml(existing?.username || '')}" required placeholder="Used on the sign-in screen"></label>
      <label>${editing ? 'New password (leave blank to keep current)' : 'Login password'}<input name="password" type="password" autocomplete="new-password" ${editing ? '' : 'required'} placeholder="At least 4 characters"></label>` : ''}
      <label class="tt-check"><input name="active" type="checkbox" ${existing?.active !== false ? 'checked' : ''}> Active staff member</label>
    `, async (form) => {
      const details = {
        name: form.fullName.value.trim(),
        department: form.department.value,
        role: form.role.value,
        active: form.active.checked,
      };
      if (editing) {
        await patch(`users/${id}`, details);
        if (hosted) {
          const username = form.username.value.trim();
          const password = form.password.value;
          if (username !== (existing.username || '') || password) {
            await put(`credentials/${id}`, { username, ...(password ? { password } : {}) });
          }
        }
        toast('Staff details updated.');
      } else {
        let newId;
        if (hosted) {
          const username = form.username.value.trim().toLowerCase();
          newId = 'usr_' + slug(username);
          if (db.users?.[newId]) throw new Error('A staff member with that login username already exists');
          await put(`users/${newId}`, { ...details, createdAt: nowIso(),
            username, password: form.password.value });
        } else if (state.mode === 'firebase') {
          newId = prompt('Firebase Auth UID (Firebase Console > Authentication > Users):');
          if (!newId || !newId.trim()) throw new Error('A Firebase Auth UID is required');
          newId = newId.trim();
          await put(`users/${newId}`, { ...details, email: '', createdAt: nowIso() });
        } else {
          newId = 'usr_' + slug(details.name) + '_' + uid('s').slice(-4);
          await put(`users/${newId}`, { ...details, email: '', createdAt: nowIso() });
        }
        toast('Staff member added.');
      }
    });
  }

  function renderTasks() {
    const db = state.db;
    const tasks = db.tasks || {};
    const stats = $('taskStats');
    stats.innerHTML = Object.entries(TASK_STATUSES)
      .map(([key, label]) => {
        const count = Object.values(tasks).filter((t) => t.status === key).length;
        return `<span class="stat" style="border-color:${STATUS_COLORS[key]}66;color:${STATUS_COLORS[key]}">${escapeHtml(label)}: ${count}</span>`;
      }).join('');
    const filter = $('taskFilter').value || 'open';
    let items = Object.values(tasks);
    if (filter === 'open') items = items.filter((t) => t.status !== 'done');
    else if (filter === 'mine') items = items.filter((t) => t.assignedTo === state.uid && t.status !== 'done');
    else if (filter === 'done') items = items.filter((t) => t.status === 'done');
    else if (filter === 'issue') items = items.filter((t) => t.status === 'issue');
    items.sort((a, b) => (a.priority === 'urgent' ? 0 : 1) - (b.priority === 'urgent' ? 0 : 1) || String(a.createdAt).localeCompare(String(b.createdAt)));
    const list = $('taskList');
    list.innerHTML = '';
    if (!items.length) { list.innerHTML = '<p class="empty-chat">No tasks in this view.</p>'; return; }
    const role = db.users?.[state.uid]?.role || 'user';
    const admin = isAdmin();
    for (const task of items) {
      const status = task.status || 'assigned';
      const color = STATUS_COLORS[status] || '#64748B';
      const card = document.createElement('div');
      card.className = 'task-card' + (task.priority === 'urgent' ? ' urgent' : '');
      const hist = (task.history || []).slice(-5).reverse().map((h) => `• ${String(h.at || '').slice(0, 16).replace('T', ' ')} — ${h.byName || ''}: ${h.text || ''}`).join('\n');
      card.innerHTML =
        `<div class="task-top">${task.priority === 'urgent' ? '<strong style="color:#B91C1C">URGENT</strong>' : ''}` +
        `<span>${escapeHtml(task.type || 'Task')}</span>` +
        `<span class="status" style="background:${color}1A;color:${color}">${escapeHtml(TASK_STATUSES[status] || status)}</span></div>` +
        `<div class="task-title">${escapeHtml(task.title || '')}</div>` +
        (task.details ? `<div class="task-details">${escapeHtml(task.details)}</div>` : '') +
        `<div class="task-meta">Assigned: ${escapeHtml(task.assignedToName || 'Open pool')} • Location: ${escapeHtml(task.location || '—')} • By ${escapeHtml(task.createdByName || 'Admin')}, ${escapeHtml(ageText(task.createdAt || ''))}` +
        (isOverdue(task) ? ' <span class="overdue">• OVERDUE</span>' : '') + '</div>';
      const actions = document.createElement('div');
      actions.className = 'task-actions';
      const addAction = (label, fn, cls = '') => {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'btn small ' + cls; b.textContent = label;
        b.onclick = () => fn().catch(showErr);
        actions.appendChild(b);
      };
      const setStatus = (next, label) => addAction(label, () => {
        const patch = { status: next, updatedAt: nowIso() };
        if (next === 'accepted') patch.acceptedAt = nowIso();
        if (next === 'done') { patch.completedAt = nowIso(); if (!task.acceptedAt) patch.acceptedAt = nowIso(); }
        patch.history = [...(task.history || []), { at: nowIso(), by: state.uid, byName: db.users?.[state.uid]?.name || 'Staff', action: next, text: label }];
        return put(`tasks/${task.id}`, patch);
      }, 'primary');
      if (canChangeStatus(task, state.uid, role, admin)) {
        if (status === 'assigned' || status === 'unassigned') setStatus('accepted', 'Accept');
        if (status === 'accepted') setStatus('in_progress', 'Start');
        if (['accepted', 'in_progress', 'issue'].includes(status)) setStatus('done', 'Done');
        if (!['done', 'issue'].includes(status)) setStatus('issue', 'Report issue', 'danger');
      }
      if (canAssignTask(role, admin) && status !== 'done') {
        addAction('Assign / Reassign', () => showAssignDialog(task));
      }
      if (admin) addAction('Delete', () => del(`tasks/${task.id}`), 'danger');
      addAction('History', () => alert(hist || 'No history yet'));
      card.appendChild(actions);
      list.appendChild(card);
    }
  }

  function selectionValid() {
    if (!state.selected) return false;
    return state.selected.kind === 'channel'
      ? visibleChannels().some(([id]) => id === state.selected.id)
      : visibleDms().some(([id]) => id === state.selected.id);
  }

  function renderSidebar() {
    const chBox = $('channelList');
    chBox.innerHTML = '';
    for (const [id, ch] of visibleChannels()) {
      const color = ch.type === 'announcement' ? '#818CF8' : (state.db.departments?.[ch.department]?.color || '#64748B');
      chBox.appendChild(sideItem((ch.type === 'announcement' ? '[A] ' : '') + (ch.name || id), color,
        state.selected?.kind === 'channel' && state.selected.id === id,
        () => select('channel', id)));
    }
    const dmBox = $('dmList');
    dmBox.innerHTML = '';
    for (const [id, dm] of visibleDms()) {
      dmBox.appendChild(sideItem(dmPartner(dm), '#34D399',
        state.selected?.kind === 'dm' && state.selected.id === id,
        () => select('dm', id)));
    }
  }
  function sideItem(label, color, active, onClick) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'side-item' + (active ? ' active' : '');
    btn.innerHTML = `<span class="dot" style="background:${escapeHtml(color)}"></span><span>${escapeHtml(label)}</span>`;
    btn.addEventListener('click', () => { onClick(); closeDrawer(); });
    return btn;
  }
  function select(kind, id) {
    state.selected = { kind, id };
    state.chatSig = '';
    state.chatStickBottom = true;
    render();
    const sc = $('chatScroll');
    sc.scrollTop = sc.scrollHeight;
  }

  function renderChat() {
    const box = $('chatContainer');
    const pinnedBar = $('pinnedBar');
    const sc = $('chatScroll');
    if (!state.selected) {
      const sig = 'none';
      if (state.chatSig === sig) return;
      state.chatSig = sig;
      box.innerHTML = '';
      pinnedBar.classList.add('hidden');
      $('btnAnnounce').classList.add('hidden');
      $('headerTitle').textContent = 'No channels yet';
      $('headerSub').textContent = 'Ask your admin to create channels and departments.';
      $('headerPill').classList.add('hidden');
      box.innerHTML = '<p class="empty-chat">No channels to show yet.</p>';
      return;
    }
    const { kind, id } = state.selected;
    const admin = isAdmin();
    let messages;
    let headerTitle = '';
    let headerSub = '';
    let pillText = '';
    let showAnnounce = false;
    let pinnedText = '';
    if (kind === 'channel') {
      const ch = state.db.channels?.[id] || {};
      headerTitle = ch.name || id;
      headerSub = ch.description || '';
      pillText = ch.type === 'announcement' ? 'ANNOUNCEMENT' : deptName(ch.department);
      showAnnounce = admin;
      messages = state.db.messages?.[id] || {};
      const pinned = sortedMsgs(messages).filter(([, m]) => m.pinned);
      pinnedText = pinned.length ? pinned.slice(0, 3).map(([, m]) => m.text).join('  •  ') : '';
    } else {
      const dm = state.db.dms?.[id] || {};
      headerTitle = dmPartner(dm);
      headerSub = 'Private conversation';
      pillText = 'DIRECT';
      messages = state.db.dmMessages?.[id] || {};
    }
    const entries = sortedMsgs(messages);
    const sig = JSON.stringify([kind, id, admin, state.uid, headerTitle, headerSub, pillText, showAnnounce, pinnedText,
      entries.map(([mid, m]) => [mid, m.senderId, m.senderName, m.text, m.createdAt, !!m.pinned])]);
    if (state.chatSig === sig) return;

    const wasNearBottom = state.chatStickBottom || (sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80);
    const prevTop = sc.scrollTop;
    state.chatSig = sig;

    $('headerTitle').textContent = headerTitle;
    $('headerSub').textContent = headerSub;
    $('headerPill').textContent = pillText;
    $('headerPill').classList.remove('hidden');
    $('btnAnnounce').classList.toggle('hidden', !showAnnounce);
    if (pinnedText) {
      $('pinnedText').textContent = pinnedText;
      pinnedBar.classList.remove('hidden');
    } else {
      pinnedBar.classList.add('hidden');
    }

    box.innerHTML = '';
    if (!entries.length) box.innerHTML = '<p class="empty-chat">No messages yet. Say hello!</p>';
    for (const [mid, msg] of entries) {
      const mine = msg.senderId === state.uid;
      const isAnn = kind === 'channel' && state.db.channels?.[id]?.type === 'announcement';
      const row = document.createElement('div');
      row.className = 'bubble-row' + (mine ? ' mine' : '');
      const bubble = document.createElement('div');
      bubble.className = 'bubble' + (mine ? ' mine' : isAnn ? ' announce' : '');
      const top = document.createElement('div');
      top.className = 'bubble-top';
      top.innerHTML = `<span class="sender">${escapeHtml(mine ? 'You' : msg.senderName || 'Staff')}</span>`
        + (msg.pinned && !isAnn ? '<span class="pin-flag">PINNED</span>' : '')
        + `<span class="time">${escapeHtml(fmtTime(msg.createdAt))}</span>`;
      bubble.appendChild(top);
      const text = document.createElement('div');
      text.className = 'bubble-text';
      text.textContent = msg.text || '';
      bubble.appendChild(text);
      if (admin && kind === 'channel') {
        const acts = document.createElement('div');
        acts.className = 'bubble-actions';
        const pinBtn = document.createElement('button');
        pinBtn.type = 'button';
        pinBtn.textContent = msg.pinned ? 'Unpin' : 'Pin';
        pinBtn.onclick = () => patch(`messages/${id}/${mid}`, { pinned: !msg.pinned }).catch(showErr);
        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.textContent = 'Delete';
        delBtn.onclick = () => { if (confirm('Delete this message?')) del(`messages/${id}/${mid}`).catch(showErr); };
        acts.append(pinBtn, delBtn);
        bubble.appendChild(acts);
      }
      row.appendChild(bubble);
      box.appendChild(row);
    }
    sc.scrollTop = wasNearBottom ? sc.scrollHeight : prevTop;
    state.chatStickBottom = false;
  }
  function showErr(exc) { toast(errMsg(exc)); }

  // ------------------------------------------------------------------
  // Login
  // ------------------------------------------------------------------
  function showLogin() {
    if (state.mode === 'hosted') { showProfileScreen(); return; }
    $('profileScreen').classList.add('hidden');
    $('loginScreen').classList.remove('hidden');
    $('appShell').classList.add('hidden');
    $('loginError').textContent = '';
    $('loginSubtitle').textContent = 'Sign in with your school staff account';
    document.querySelectorAll('.tabs, #signInForm, #signUpForm').forEach((el) =>
      el.classList.toggle('hidden', el.id === 'signUpForm'));
    $('upDept').innerHTML = '<option value="">Unassigned</option>' + Object.entries(state.db.departments || {})
      .map(([id, d]) => `<option value="${escapeHtml(id)}">${escapeHtml(d.name || id)}</option>`).join('');
  }

  const FALLBACK_PROFILES = [
    { id: 'front_desk', label: 'Front Desk', icon: '🛎️', color: '#F59E0B', desc: 'Reception, visitors and calls' },
    { id: 'office', label: 'Office & Admin', icon: '🏢', color: '#4F46E5', desc: 'Coordinator, office staff and admin' },
    { id: 'teacher', label: 'Teacher', icon: '📚', color: '#10B981', desc: 'Faculty and department staff' },
    { id: 'non_teaching', label: 'Non-Teaching Staff', icon: '🧰', color: '#8B5CF6', desc: 'Support, clerical and campus staff' },
    { id: 'transport', label: 'Transport', icon: '🚶', color: '#0EA5E9', desc: 'Peon, runner and dispatch' },
    { id: 'security', label: 'Security', icon: '🛡️', color: '#EF4444', desc: 'Gate security and campus safety' },
  ];

  async function showProfileScreen() {
    $('loginScreen').classList.add('hidden');
    $('appShell').classList.add('hidden');
    $('profileScreen').classList.remove('hidden');
    $('profileError').textContent = '';
    $('hostedRetry').classList.add('hidden');
    $('credentialCard').classList.add('hidden');
    $('profileCards').classList.remove('hidden');
    $('profileSchool').textContent = state.db.settings?.schoolName || CFG.schoolName || 'Staff Connect';
    if (!state.profiles.length) {
      try {
        const r = await fetch('/api/profiles');
        if (r.ok) {
          const data = await r.json();
          state.profiles = data.profiles || FALLBACK_PROFILES;
          $('profileSchool').textContent = data.schoolName || $('profileSchool').textContent;
        } else throw new Error('Cannot reach server');
      } catch {
        state.profiles = FALLBACK_PROFILES;
        $('profileError').textContent = 'Server is waking up — please tap Retry connection in a moment.';
        $('hostedRetry').classList.remove('hidden');
      }
    }
    renderProfileCards();
  }

  function renderProfileCards() {
    $('profileCards').innerHTML = (state.profiles.length ? state.profiles : FALLBACK_PROFILES).map((p) => `
      <button class="profile-card" type="button" data-profile="${escapeHtml(p.id)}">
        <div class="profile-icon" style="background:${escapeHtml(p.color || '#4F46E5')}">${escapeHtml(p.icon || '👤')}</div>
        <div class="profile-title">${escapeHtml(p.label)}</div>
        <div class="profile-desc">${escapeHtml(p.desc || '')}</div>
        <div class="profile-go">Sign in →</div>
      </button>`).join('');
    $('profileCards').querySelectorAll('.profile-card').forEach((card) => {
      card.onclick = () => openCredentials(card.dataset.profile);
      card.onpointermove = (ev) => {
        const box = card.getBoundingClientRect();
        card.style.setProperty('--mx', `${ev.clientX - box.left}px`);
        card.style.setProperty('--my', `${ev.clientY - box.top}px`);
      };
    });
  }

  function openCredentials(profileId) {
    const p = (state.profiles.length ? state.profiles : FALLBACK_PROFILES)
      .find((x) => x.id === profileId) || FALLBACK_PROFILES[0];
    state.profile = profileId;
    $('profileError').textContent = '';
    $('credentialTitle').textContent = `${p.icon || ''} ${p.label} sign in`;
    $('credentialHint').textContent = profileId === 'office'
      ? 'Enter your office username and password, or username admin with the secret code.'
      : 'Enter the username and password assigned to you by the admin.';
    $('profileCards').classList.add('hidden');
    $('credentialCard').classList.remove('hidden');
    $('loginUsername').value = '';
    $('loginPassword').value = '';
    $('loginUsername').focus();
  }

  $('profileBack').onclick = () => {
    $('credentialCard').classList.add('hidden');
    $('profileCards').classList.remove('hidden');
    $('profileError').textContent = '';
  };
  $('credentialForm').onsubmit = async (e) => {
    e.preventDefault();
    $('profileError').textContent = '';
    const btn = $('credentialForm').querySelector('button[type="submit"]');
    btn.disabled = true; btn.textContent = 'Signing in…';
    try {
      const r = await fetch('/api/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          profile: state.profile,
          username: $('loginUsername').value.trim(),
          password: $('loginPassword').value,
        }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || `Sign in failed (${r.status})`);
      state.token = data.token;
      state.uid = data.uid;
      state.db = data.db;
      saveSession({ ...sessionBase(), token: state.token, uid: state.uid, profile: state.profile });
      $('credentialCard').classList.add('hidden');
      showApp();
    } catch (exc) {
      $('profileError').textContent = errMsg(exc);
    } finally {
      btn.disabled = false; btn.textContent = 'Sign in';
    }
  };
  $('hostedRetry').onclick = () => {
    state.profiles = [];
    showProfileScreen();
  };
  function showApp() {
    $('loginScreen').classList.add('hidden');
    $('profileScreen').classList.add('hidden');
    $('appShell').classList.remove('hidden');
    sync();
    if (!state.poll) state.poll = setInterval(sync, 3000);
  }

  $('tabSignIn').onclick = () => {
    $('tabSignIn').classList.add('active'); $('tabSignUp').classList.remove('active');
    $('signInForm').classList.remove('hidden'); $('signUpForm').classList.add('hidden');
    $('loginError').textContent = '';
  };
  $('tabSignUp').onclick = () => {
    $('tabSignUp').classList.add('active'); $('tabSignIn').classList.remove('active');
    $('signUpForm').classList.remove('hidden'); $('signInForm').classList.add('hidden');
    $('loginError').textContent = '';
  };
  $('signInForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      const data = await authReq('accounts:signInWithPassword', {
        email: $('inEmail').value.trim(), password: $('inPassword').value, returnSecureToken: true
      });
      storeAuth(data);
      state.uid = data.localId;
      showApp();
    } catch (exc) { $('loginError').textContent = errMsg(exc); }
  };
  $('signUpForm').onsubmit = async (e) => {
    e.preventDefault();
    const name = $('upName').value.trim();
    const department = $('upDept').value;
    try {
      const data = await authReq('accounts:signUp', {
        email: $('upEmail').value.trim(), password: $('upPassword').value, returnSecureToken: true
      });
      storeAuth({ ...data, displayName: name });
      state.uid = data.localId;
      await authReq('accounts:update', { idToken: state.auth.idToken, displayName: name, returnSecureToken: true });
      await store().patch(`users/${state.uid}`, {
        name, email: state.auth.email, department, role: 'user', active: true, createdAt: nowIso(),
      });
      showApp();
    } catch (exc) { $('loginError').textContent = errMsg(exc); }
  };

  // ------------------------------------------------------------------
  // Composer & navigation
  // ------------------------------------------------------------------
  $('composer').onsubmit = async (e) => {
    e.preventDefault();
    const input = $('messageInput');
    const text = input.value.trim();
    if (!text || !state.selected) return;
    input.value = '';
    const me = state.db.users?.[state.uid] || {};
    const msg = { id: uid('msg'), text, senderId: state.uid, senderName: me.name || 'Staff', createdAt: nowIso(), pinned: false };
    try {
      if (state.selected.kind === 'channel') await put(`messages/${state.selected.id}/${msg.id}`, msg);
      else await put(`dmMessages/${state.selected.id}/${msg.id}`, msg);
    } catch (exc) { input.value = text; showErr(exc); }
  };
  $('messageInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('composer').requestSubmit(); }
  });

  $('openDrawer').onclick = () => { $('sidebar').classList.add('open'); $('backdrop').classList.remove('hidden'); };
  function closeDrawer() { $('sidebar').classList.remove('open'); $('backdrop').classList.add('hidden'); }
  $('closeDrawer').onclick = closeDrawer;
  $('backdrop').onclick = closeDrawer;

  $('btnAnnounce').onclick = async () => {
    const text = prompt('Announcement text:');
    if (!text || !text.trim()) return;
    let target = state.selected?.kind === 'channel' && state.db.channels[state.selected.id]?.type === 'announcement'
      ? state.selected.id
      : Object.entries(state.db.channels || {}).find(([, c]) => c.type === 'announcement' && c.department === 'all')?.[0];
    if (!target) { toast('Create an announcement channel in the Admin Panel first.'); return; }
    const me = state.db.users?.[state.uid] || {};
    const msg = { id: uid('msg'), text: text.trim(), senderId: state.uid, senderName: me.name || 'Admin', createdAt: nowIso(), pinned: true };
    try { await put(`messages/${target}/${msg.id}`, msg); } catch (exc) { showErr(exc); }
  };

  $('btnNewDm').onclick = () => {
    const choices = Object.entries(state.db.users || {}).filter(([id, u]) => id !== state.uid && u.active !== false);
    if (!choices.length) { toast('No other staff members yet.'); return; }
    const target = prompt('Direct message with which staff member?\n' + choices.map(([id, u], i) => `${i + 1}. ${u.name || id}`).join('\n'), '1');
    const idx = parseInt(target, 10) - 1;
    if (!choices[idx]) return;
    const other = choices[idx][0];
    const existing = Object.entries(state.db.dms || {}).find(([, dm]) =>
      (dm.participants || []).includes(state.uid) && (dm.participants || []).includes(other));
    const task = async () => {
      const dmId = existing ? existing[0] : uid('dm');
      if (!existing) await put(`dms/${dmId}`, { participants: [state.uid, other], createdAt: nowIso() });
      select('dm', dmId);
    };
    task().catch(showErr);
  };

  $('btnAddChannel').onclick = () => showAdminPanel('Channels');

  $('btnUnlock').onclick = async () => {
    const code = prompt(`Enter the admin secret code${state.mode === 'demo' ? ` (demo: ${CFG.demoAdminCode})` : ''}:`);
    if (code === null) return;
    try {
      if (await claimAdmin(code.trim())) toast('Admin access unlocked.');
      else toast('Incorrect admin code.');
    } catch (exc) { showErr(exc); }
  };

  $('btnAdminPanel').onclick = () => showAdminPanel('Staff');

  $('btnMenu').onclick = () => {
    const items = [];
    if (state.mode === 'demo') {
      for (const [id, u] of Object.entries(state.db.users || {})) {
        items.push({ label: `Act as: ${u.name || id}`, fn: () => {
          state.uid = id; state.selected = null; localStorage.setItem(SESSION_KEY, JSON.stringify({ mode: 'demo', uid: id })); sync();
        }});
      }
      items.push({ label: 'Reset demo data', fn: async () => {
        if (!confirm('Restore the original sample school data?')) return;
        await localStore.reset(); state.uid = 'usr_admin'; state.selected = null; sync();
      }});
    } else if (state.mode === 'hosted') {
      items.push({ label: 'Sign out / switch profile', fn: async () => {
        if (state.poll) clearInterval(state.poll);
        state.poll = null;
        fetch('/api/logout', { method: 'POST', headers: hostedHeaders() }).catch(() => {});
        state.token = ''; state.uid = ''; state.selected = null;
        saveSession({ mode: 'hosted' });
        showProfileScreen();
      }});
      items.push({ label: 'Unlock admin with code', fn: () => $('btnUnlock').click() });
    } else {
      items.push({ label: 'Sign out', fn: () => {
        state.auth = null; saveSession({ mode: 'firebase' }); if (state.poll) clearInterval(state.poll);
        state.poll = null; showLogin();
      }});
    }
    if (state.mode !== 'hosted') {
      items.push({ label: state.mode === 'demo' ? 'Switch to Firebase mode' : 'Demo mode info', fn: () => {
        alert(state.mode === 'demo'
          ? 'Paste your Firebase keys into web/config.js (the desktop Settings screen can do this automatically), then reload to sync with staff phones and PCs.'
          : 'Live mode: this app shares data with your desktop app through Firebase Realtime Database.');
      }});
    }
    openMenu(items);
  };

  function openMenu(items) {
    const root = $('modalRoot');
    root.innerHTML = '';
    root.classList.remove('hidden');
    const box = document.createElement('div');
    box.className = 'modal';
    box.style.maxWidth = '340px';
    const head = document.createElement('div');
    head.className = 'modal-head';
    head.innerHTML = '<h2>Options</h2>';
    head.appendChild(closeBtn(() => root.classList.add('hidden')));
    box.appendChild(head);
    const body = document.createElement('div');
    body.className = 'modal-body';
    for (const item of items) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'btn full'; b.textContent = item.label;
      b.onclick = () => { root.classList.add('hidden'); item.fn(); };
      body.appendChild(b);
    }
    box.appendChild(body);
    root.appendChild(box);
  }
  function closeBtn(fn) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'icon-btn'; b.textContent = '✕'; b.onclick = fn;
    return b;
  }

  // ------------------------------------------------------------------
  // Dispatch actions
  // ------------------------------------------------------------------
  $('viewChat').onclick = () => switchView('chat');
  $('viewTasks').onclick = () => switchView('tasks');
  $('viewTimetable').onclick = () => switchView('timetable');
  $('viewStaff').onclick = () => switchView('staff');
  $('sideChat').onclick = () => { switchView('chat'); closeDrawer(); };
  $('sideTasks').onclick = () => { switchView('tasks'); closeDrawer(); };
  $('sideTimetable').onclick = () => { switchView('timetable'); closeDrawer(); };
  $('sideStaff').onclick = () => { switchView('staff'); closeDrawer(); };
  $('staffSearch').oninput = renderStaffView;
  $('staffDeptFilter').onchange = renderStaffView;
  $('staffRoleFilter').onchange = renderStaffView;
  $('btnAddStaff').onclick = () => showStaffDialog(null);
  $('taskFilter').onchange = renderTasks;
  $('btnNewTask').onclick = () => showNewTaskDialog();
  $('ttDay').onchange = renderTimetable;
  $('ttStaffFilter').onchange = renderTimetable;
  $('ttMine').onchange = renderTimetable;
  $('btnAddPeriod').onclick = () => showPeriodDialog(null);
  $('btnAddClass').onclick = () => showClassDialog(null);
  $('btnAddSlot').onclick = () => showSlotDialog(null);

  function openFormModal(title, fieldsHtml, onSubmit) {
    const root = $('modalRoot');
    root.classList.remove('hidden');
    root.innerHTML = '';
    const box = document.createElement('div');
    box.className = 'modal';
    box.style.maxWidth = '460px';
    const head = document.createElement('div');
    head.className = 'modal-head';
    head.innerHTML = `<h2>${escapeHtml(title)}</h2>`;
    head.appendChild(closeBtn(() => root.classList.add('hidden')));
    box.appendChild(head);
    const body = document.createElement('div');
    body.className = 'modal-body';
    const form = document.createElement('form');
    form.className = 'form-fields';
    form.innerHTML = fieldsHtml;
    const bar = document.createElement('div');
    bar.className = 'row';
    const save = document.createElement('button');
    save.type = 'submit'; save.className = 'btn primary'; save.textContent = 'Save';
    bar.appendChild(save);
    form.appendChild(bar);
    form.onsubmit = async (e) => {
      e.preventDefault();
      try { await onSubmit(form); root.classList.add('hidden'); } catch (exc) { showErr(exc); }
    };
    body.appendChild(form);
    box.appendChild(body);
    root.appendChild(box);
    form.querySelector('input')?.focus();
  }

  function showNewTaskDialog() {
    const staffOptions = Object.entries(state.db.users || {})
      .filter(([, u]) => u.active !== false)
      .sort((a, b) => String(a[1].name).localeCompare(String(b[1].name)))
      .map(([id, u]) => `<option value="${escapeHtml(id)}">${escapeHtml(u.name || id)} — ${escapeHtml(ROLES[u.role] || 'Staff')}</option>`).join('');
    openFormModal('New dispatch task', `
      <label>Task<input name="title" required placeholder="e.g. Call Aarav to front office"></label>
      <label>Type<select name="type">${TASK_TYPES.map((t) => `<option>${escapeHtml(t)}</option>`).join('')}</select></label>
      <label>Assign to<select name="assignee"><option value="">Unassigned (open pool)</option>${staffOptions}</select></label>
      <label>Location<input name="location" placeholder="Room / class / gate"></label>
      <label>Priority<select name="priority"><option value="normal">Normal</option><option value="urgent">Urgent</option></select></label>
      <label>Details<textarea name="details" placeholder="Any extra instructions..."></textarea></label>
    `, async (form) => {
      const f = new FormData(form);
      const assignee = String(f.get('assignee') || '');
      const me = state.db.users?.[state.uid] || {};
      const t = nowIso();
      const task = {
        id: uid('task'), title: String(f.get('title')).trim(),
        details: String(f.get('details') || '').trim(), type: String(f.get('type')),
        location: String(f.get('location') || '').trim(), priority: String(f.get('priority')),
        createdBy: state.uid, createdByName: me.name || 'Admin',
        assignedTo: assignee, assignedToName: state.db.users?.[assignee]?.name || '',
        status: assignee ? 'assigned' : 'unassigned',
        createdAt: t, updatedAt: t, acceptedAt: '', completedAt: '',
        history: [{ at: t, by: state.uid, byName: me.name || 'Admin', action: 'created', text: 'Task created' }],
      };
      await put(`tasks/${task.id}`, task);
      toast('Task created.');
    });
  }

  function showAssignDialog(task) {
    const staffOptions = Object.entries(state.db.users || {})
      .filter(([, u]) => u.active !== false)
      .sort((a, b) => String(a[1].name).localeCompare(String(b[1].name)))
      .map(([id, u]) => `<option value="${escapeHtml(id)}" ${id === task.assignedTo ? 'selected' : ''}>${escapeHtml(u.name || id)} — ${escapeHtml(ROLES[u.role] || 'Staff')}</option>`).join('');
    openFormModal('Assign task', `
      <p class="hint">${escapeHtml(task.title)}</p>
      <label>Assign to<select name="assignee"><option value="">Unassigned (open pool)</option>${staffOptions}</select></label>
    `, async (form) => {
      const assignee = String(new FormData(form).get('assignee') || '');
      const name = state.db.users?.[assignee]?.name || '';
      const me = state.db.users?.[state.uid] || {};
      await put(`tasks/${task.id}`, {
        assignedTo: assignee, assignedToName: name,
        status: assignee ? 'assigned' : 'unassigned', updatedAt: nowIso(),
        history: [...(task.history || []), { at: nowIso(), by: state.uid, byName: me.name || 'Admin', action: 'assigned', text: `Assigned to ${name || 'open pool'}` }],
      });
    });
  }

  // ------------------------------------------------------------------
  // Admin panel
  // ------------------------------------------------------------------
  const TABS = ['Staff', 'Departments', 'Channels', 'Announcements', 'Security'];
  function showAdminPanel(tab = 'Staff') {
    const root = $('modalRoot');
    root.classList.remove('hidden');
    root.innerHTML = '';
    const box = document.createElement('div');
    box.className = 'modal';
    const head = document.createElement('div');
    head.className = 'modal-head';
    head.innerHTML = '<h2>Administration</h2>';
    head.appendChild(closeBtn(() => root.classList.add('hidden')));
    box.appendChild(head);
    const tabBar = document.createElement('div');
    tabBar.className = 'modal-tabs';
    const body = document.createElement('div');
    body.className = 'modal-body';
    for (const name of TABS) {
      const t = document.createElement('button');
      t.type = 'button'; t.textContent = name; t.className = name === tab ? 'active' : '';
      t.onclick = () => {
        [...tabBar.children].forEach((x) => x.classList.remove('active'));
        t.classList.add('active');
        renderTab(body, name);
      };
      tabBar.appendChild(t);
    }
    box.append(tabBar, body);
    root.appendChild(box);
    renderTab(body, tab);
  }

  function renderTab(body, tab) {
    body.innerHTML = '';
    const db = state.db;
    const addCard = (title, meta, buttons) => {
      const row = document.createElement('div');
      row.className = 'list-card';
      const info = document.createElement('div');
      info.innerHTML = `<div>${escapeHtml(title)}</div><div class="meta">${escapeHtml(meta || '')}</div>`;
      const actions = document.createElement('div');
      actions.className = 'row';
      for (const [label, cls, fn] of buttons) {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'btn small ' + cls; b.textContent = label; b.onclick = fn;
        actions.appendChild(b);
      }
      row.append(info, actions);
      body.appendChild(row);
    };
    const wrap = (title, controls, rows) => {
      const h = document.createElement('div');
      h.className = 'row';
      h.innerHTML = `<strong style="flex:1">${escapeHtml(title)}</strong>`;
      for (const [label, cls, fn] of controls) {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'btn small ' + cls; b.textContent = label; b.onclick = fn;
        h.appendChild(b);
      }
      body.appendChild(h);
      rows();
    };
    const run = (fn) => () => { try { fn().catch(showErr); } catch (e) { showErr(e); } };

    if (tab === 'Staff') {
      const roleKeys = Object.keys(ROLES);
      wrap('Staff members', [['Add', 'primary', () => showStaffDialog(null)]], () => {
        Object.entries(db.users || {}).forEach(([id, u]) => {
          addCard(u.name || id, `${deptName(u.department)} • ${ROLES[u.role] || 'Staff'}${u.username ? ' • login: ' + u.username : ''} • ${db.adminUids?.[id] ? 'Admin' : 'User'} • ${u.active === false ? 'Disabled' : 'Active'}`, [
            ['Edit', '', () => showStaffDialog(u, id)],
            ['Dept', '', run(async () => {
              const ids = Object.keys(db.departments || {});
              const choice = prompt('Assign department:\n0. Unassigned\n' + ids.map((d, i) => `${i + 1}. ${db.departments[d].name}`).join('\n'), '0');
              const idx = parseInt(choice, 10) - 1;
              await patch(`users/${id}`, { department: ids[idx] || '' });
            })],
            ['Role', '', run(async () => {
              const choice = prompt('Job role:\n' + roleKeys.map((r, i) => `${i + 1}. ${ROLES[r]}`).join('\n'),
                String(roleKeys.indexOf(u.role) + 1 || 4));
              const jobRole = roleKeys[parseInt(choice, 10) - 1];
              if (jobRole) await patch(`users/${id}`, { role: jobRole });
            })],
            [db.adminUids?.[id] ? 'Revoke admin' : 'Grant admin', '', run(async () => {
              if (db.adminUids?.[id]) await del(`adminUids/${id}`);
              else await put(`adminUids/${id}`, true);
            })],
            [u.active === false ? 'Enable' : 'Disable', '', run(() => patch(`users/${id}`, { active: u.active === false }))],
            ['Remove', 'danger', run(async () => {
              if (!confirm(`Remove ${u.name || id}?`)) return;
              await del(`users/${id}`); await del(`adminUids/${id}`);
            })],
          ]);
        });
      });
    } else if (tab === 'Departments') {
      wrap('Departments', [['Add', 'primary', () => {
        const name = prompt('Department name:');
        if (!name || !name.trim()) return;
        const colors = ['#4F46E5', '#0EA5E9', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6'];
        run(() => put(`departments/${slug(name)}_${uid('d').slice(-4)}`, {
          name: name.trim(), color: colors[Object.keys(db.departments || {}).length % colors.length],
          description: '', createdAt: nowIso(),
        }))();
      }]], () => {
        Object.entries(db.departments || {}).forEach(([id, d]) => {
          const count = Object.values(db.users || {}).filter((u) => u.department === id).length;
          addCard(d.name || id, `${count} staff`, [
            ['Rename', '', run(async () => {
              const name = prompt('New name:', d.name || id);
              if (name && name.trim()) await patch(`departments/${id}`, { name: name.trim() });
            })],
            ['Delete', 'danger', run(async () => {
              if (!confirm(`Delete ${d.name} and its channels?`)) return;
              await del(`departments/${id}`);
              for (const [cid, ch] of Object.entries(db.channels || {})) {
                if (ch.department === id) { await del(`channels/${cid}`); await del(`messages/${cid}`); }
              }
              for (const [uid0, u] of Object.entries(db.users || {})) {
                if (u.department === id) await patch(`users/${uid0}`, { department: '' });
              }
            })],
          ]);
        });
      });
    } else if (tab === 'Channels') {
      wrap('Channels', [['Add', 'primary', () => {
        const name = prompt('Channel name:');
        if (!name || !name.trim()) return;
        const scope = prompt('Scope: 0 = All Staff\n' + Object.keys(db.departments || {}).map((d, i) => `${i + 1}. ${db.departments[d].name}`).join('\n'), '0');
        const type = confirm('Is this an Announcement channel? (OK = Announcement, Cancel = Discussion)') ? 'announcement' : 'discussion';
        const ids = ['all', ...Object.keys(db.departments || {})];
        run(() => put(`channels/${slug(name)}_${uid('c').slice(-4)}`, {
          name: name.trim(), department: ids[parseInt(scope, 10)] || 'all', type, description: '', createdAt: nowIso(),
        }))();
      }]], () => {
        Object.entries(db.channels || {}).forEach(([id, ch]) => {
          addCard((ch.type === 'announcement' ? '[A] ' : '') + (ch.name || id),
            `${deptName(ch.department)} • ${ch.type === 'announcement' ? 'Announcement' : 'Discussion'}`, [
              ['Type', '', run(() => patch(`channels/${id}`, { type: ch.type === 'announcement' ? 'discussion' : 'announcement' }))],
              ['Delete', 'danger', run(async () => {
                if (!confirm(`Delete ${ch.name} and all its messages?`)) return;
                await del(`channels/${id}`); await del(`messages/${id}`);
              })],
            ]);
        });
      });
    } else if (tab === 'Announcements') {
      const row = document.createElement('div');
      row.className = 'row';
      const input = document.createElement('input');
      input.placeholder = 'Broadcast an official notice...';
      const send = document.createElement('button');
      send.type = 'button'; send.className = 'btn primary'; send.textContent = 'Broadcast';
      send.onclick = run(async () => {
        const text = input.value.trim();
        if (!text) return;
        const target = Object.entries(db.channels || {}).find(([, c]) => c.type === 'announcement' && c.department === 'all')?.[0];
        if (!target) { toast('Create an announcement channel first.'); return; }
        const me = db.users?.[state.uid] || {};
        await put(`messages/${target}/${uid('msg')}`, {
          text, senderId: state.uid, senderName: me.name || 'Admin', createdAt: nowIso(), pinned: true,
        });
        input.value = '';
      });
      row.append(input, send);
      body.appendChild(row);
      const all = [];
      Object.entries(db.messages || {}).forEach(([cid, msgs]) => {
        const isAnn = db.channels?.[cid]?.type === 'announcement';
        Object.entries(msgs || {}).forEach(([mid, m]) => { if (isAnn || m.pinned) all.push([cid, mid, m]); });
      });
      for (const [cid, mid, m] of all) {
        addCard(m.text, `${db.channels?.[cid]?.name || cid} • ${m.senderName || ''}`, [
          [m.pinned ? 'Unpin' : 'Pin', '', run(() => patch(`messages/${cid}/${mid}`, { pinned: !m.pinned }))],
          ['Delete', 'danger', run(() => del(`messages/${cid}/${mid}`))],
        ]);
      }
    } else if (tab === 'Security') {
      const hint = document.createElement('p');
      hint.className = 'hint';
      hint.textContent = 'The admin secret code unlocks admin tools on any device where it is entered. Change it if it may have been shared.';
      body.appendChild(hint);
      const btn = document.createElement('button');
      btn.type = 'button'; btn.className = 'btn primary'; btn.textContent = 'Change admin secret code';
      btn.onclick = () => {
        const code = prompt('New admin secret code (at least 4 characters):');
        if (!code || code.trim().length < 4) return;
        run(() => state.mode === 'hosted'
          ? hostedAction('set_admin_code', '', code.trim()).then(() => toast('Admin code updated.'))
          : setupAdminCode(code.trim()))();
      };
      body.appendChild(btn);
    }
  }

  // ------------------------------------------------------------------
  // Startup
  // ------------------------------------------------------------------
  async function init() {
    if ('serviceWorker' in navigator && location.protocol.startsWith('http')) {
      navigator.serviceWorker.addEventListener('message', (event) => {
        if (event.data && event.data.type === 'STAFF_CONNECT_UPDATED') {
          $('updateBanner').classList.remove('hidden');
        }
      });
      $('btnUpdateNow').addEventListener('click', () => location.reload());
      navigator.serviceWorker.register('sw.js').catch(() => {});
    }
    if (state.mode === 'demo') {
      state.uid = loadSession().uid || 'usr_admin';
      state.db = await fetchAll();
      showApp();
    } else if (state.mode === 'hosted') {
      const sess = loadSession();
      state.token = sess.token || '';
      state.uid = sess.uid || '';
      state.profile = sess.profile || '';
      if (state.token) {
        try {
          state.db = await fetchAll();
          if (state.uid && state.db.users?.[state.uid]) { showApp(); return; }
        } catch { /* token expired or server waking — fall back to profile screen */ }
        state.token = '';
        state.uid = '';
        saveSession({ ...sessionBase() });
      }
      state.db = emptyDb();
      showProfileScreen();
    } else {
      const sess = loadSession();
      if (sess.auth?.idToken) {
        state.auth = sess.auth;
        state.uid = sess.auth.localId;
      }
      state.db = await fetchAll().catch(() => emptyDb());
      await showLogin();
    }
  }
  init().finally(() => document.getElementById('bootSplash')?.classList.add('hidden'));
})();
