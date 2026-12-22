(() => {
'use strict';

const CATEGORY_LABELS = {
  LECTURE_NOTES: 'Lecture Notes',
  QUESTION_PAPER: 'Question Paper',
  QUESTION_BANK: 'Question Bank',
  ASSIGNMENT: 'Assignment',
  REFERENCE: 'Reference',
  SYLLABUS: 'Syllabus',
  CIRCULAR: 'Circular'
};

const PUB_LABELS = {
  PRIVATE: 'Private',
  PENDING_REVIEW: 'Pending Review',
  RETURNED: 'Returned',
  PUBLISHED: 'Published',
  ARCHIVED: 'Archived'
};

const ROLE_LABELS = {
  ADMIN: 'Administrator',
  FACULTY: 'Faculty',
  STUDENT: 'Student'
};

const CONFIG = {
  API_BASE: '',
  endpoints: {
    me:       '/api/auth/me',
    login:    '/api/auth/login',
    register: '/api/auth/register',
    logout:   '/api/auth/logout',
    list:     '/api/documents',
    detail:   id => `/api/documents/${encodeURIComponent(id)}`,
    upload:   '/api/upload',
    search:   '/api/search',
    audit:    '/api/audit',
    users:    '/api/admin/users',
    userMod:  u => `/api/admin/users/${encodeURIComponent(u)}`,
    publish:  id => `/api/documents/${encodeURIComponent(id)}/publish`,
    ret:      id => `/api/documents/${encodeURIComponent(id)}/return`,
    archive:  id => `/api/documents/${encodeURIComponent(id)}/archive`,
    resubmit: id => `/api/documents/${encodeURIComponent(id)}/resubmit`,
    remove:   id => `/api/documents/${encodeURIComponent(id)}`,
    download: id => `/api/documents/${encodeURIComponent(id)}/download`
  },
  maxBytes: 5 * 1024 * 1024,
  allowed: ['pdf', 'txt', 'md', 'csv', 'docx', 'pptx'],
  suggestions: ['TCP congestion control', 'slow start', 'deadlock', 'normalization']
};

const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const extOf = n => (String(n).split('.').pop() || '').toLowerCase();
const fmtSize = b => b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(b < 10240 ? 1 : 0)} KB` : `${(b / 1048576).toFixed(2)} MB`;
const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
const dtf = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' });
function ago(iso) {
  const d = new Date(iso); if (isNaN(d)) return '—';
  const s = (d - Date.now()) / 1000, a = Math.abs(s);
  if (a < 45) return 'just now';
  if (a < 3600) return rtf.format(Math.round(s / 60), 'minute');
  if (a < 86400) return rtf.format(Math.round(s / 3600), 'hour');
  if (a < 2592000) return rtf.format(Math.round(s / 86400), 'day');
  return dtf.format(d);
}
const termsOf = q => [...new Set(String(q).toLowerCase().split(/[^\p{L}\p{N}_-]+/u).filter(t => t.length > 0))];
function highlight(text, terms) {
  const safe = esc(text);
  if (!terms.length) return safe;
  const re = new RegExp(`(${terms.map(t => esc(t).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi');
  return safe.replace(re, '<mark class="hit">$1</mark>');
}
const ICONS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  download: '<path d="M12 4v12"/><path d="m7 11 5 5 5-5"/><path d="M4 20h16"/>',
  trash: '<path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="M6 7l1 12a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-12"/><path d="M9 7V4h6v3"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  alert: '<circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5v.01"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h8"/>',
  file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'
};
const ic = (n, s = 16) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[n]}</svg>`;
const tile = name => {
  const e = extOf(name);
  const cls = ['pdf', 'docx', 'pptx', 'md', 'csv'].includes(e) ? e : 'txt';
  return `<span class="ftile ${cls}" aria-hidden="true">${esc((e || 'TXT').toUpperCase())}</span>`;
};
const pubBadge = s => `<span class="badge ${esc((s || 'published').toLowerCase())}">${PUB_LABELS[s] || esc(s)}</span>`;

function toast(msg, kind = 'ok') {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.innerHTML = `${ic(kind === 'err' ? 'alert' : 'check', 18)}<span>${esc(msg)}</span>`;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 240); }, 3600);
}

function normalizeDoc(d) {
  const name = d.filename ?? d.name ?? 'untitled';
  return {
    id: String(d.document_id ?? d.id ?? name),
    name,
    title: d.title || name,
    type: extOf(name) === 'pdf' ? 'pdf' : 'txt',
    size: Number(d.file_size ?? 0),
    sha256: d.sha256 || '',
    branch: d.branch || 'CSE',
    semester: Number(d.semester ?? 5),
    subjectCode: d.subject_code || 'CN',
    subjectName: d.subject_name || 'Computer Networks',
    category: d.document_category || 'LECTURE_NOTES',
    academicYear: d.academic_year || '2025-2026',
    unit: d.unit ?? null,
    tags: Array.isArray(d.tags) ? d.tags : [],
    pageCount: Number(d.page_count ?? 0),
    pages: Array.isArray(d.pages) ? d.pages : [],
    excerpts: Array.isArray(d.excerpts) ? d.excerpts : [],
    matchType: d.match_type || 'content',
    crossPage: Boolean(d.cross_page),
    score: Number(d.score ?? 0),
    extractionStatus: d.extraction_status || 'COMPLETED',
    publicationStatus: d.publication_status || 'PUBLISHED',
    uploadedBy: d.uploaded_by || '',
    uploadedAt: d.uploaded_at || new Date().toISOString(),
    reviewReason: d.review_reason || '',
    revision: Number(d.revision ?? 1),
    s3Key: d.s3_key || '',
    errorMessage: d.error_message || ''
  };
}
const unwrap = (j, keys) => Array.isArray(j) ? j : (keys.map(k => j?.[k]).find(Array.isArray) ?? []);
const url = p => (CONFIG.API_BASE || '') + p;

const state = {
  user: null,
  role: 'STUDENT',
  docs: [],
  loading: true,
  query: '',
  results: null,
  tFilter: '',
  tCat: 'ALL',
  sort: 'newest',
  openId: null,
  lastFocus: null
};

const api = {
  async me() { return (await fetch(url(CONFIG.endpoints.me))).json(); },
  async login(username, password) {
    const r = await fetch(url(CONFIG.endpoints.login), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Sign in failed');
    return j.user;
  },
  async register(payload) {
    const r = await fetch(url(CONFIG.endpoints.register), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Registration failed');
    return j.user;
  },
  async listUsers() {
    const r = await fetch(url(CONFIG.endpoints.users));
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Unable to load users');
    return j.users || [];
  },
  async updateUser(username, updates) {
    const r = await fetch(url(CONFIG.endpoints.userMod(username)), {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updates)
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Unable to update user');
    return j;
  },
  async logout() { await fetch(url(CONFIG.endpoints.logout), { method: 'POST' }); },
  async list() {
    const r = await fetch(url(CONFIG.endpoints.list));
    if (r.status === 401) { applyAuthState(null); throw new Error('Please sign in'); }
    if (!r.ok) throw new Error('Could not load documents');
    return unwrap(await r.json(), ['documents']).map(normalizeDoc);
  },
  async detail(id) {
    const r = await fetch(url(CONFIG.endpoints.detail(id)));
    if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || 'Document not found'); }
    return normalizeDoc(await r.json());
  },
  async search(q) {
    const u = new URL(url(CONFIG.endpoints.search), location.href);
    u.searchParams.set('q', q);
    const branch = $('#fBranch')?.value; if (branch && branch !== 'ALL') u.searchParams.set('branch', branch);
    const sem = $('#fSemester')?.value; if (sem && sem !== 'ALL') u.searchParams.set('semester', sem);
    const subj = $('#fSubject')?.value; if (subj && subj !== 'ALL') u.searchParams.set('subject_code', subj);
    const cat = $('#fCategory')?.value; if (cat && cat !== 'ALL') u.searchParams.set('document_category', cat);
    const yr = $('#fYear')?.value; if (yr && yr !== 'ALL') u.searchParams.set('academic_year', yr);
    const r = await fetch(u);
    if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || 'Search failed'); }
    return unwrap(await r.json(), ['documents']).map(normalizeDoc);
  },
  async action(endpoint, body = {}) {
    const r = await fetch(url(endpoint), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Action failed');
    return j;
  },
  async audit() {
    const r = await fetch(url(CONFIG.endpoints.audit));
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Unable to load audit log');
    return j.events || [];
  },
  upload(file, meta, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest(), fd = new FormData();
      fd.append('file', file);
      Object.entries(meta).forEach(([k, v]) => { if (v !== '' && v !== null && v !== undefined) fd.append(k, v); });
      xhr.open('POST', url(CONFIG.endpoints.upload));
      xhr.upload.onprogress = e => e.lengthComputable && onProgress(e.loaded / e.total * 100, e.loaded === e.total ? 'extract' : 'upload');
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          let j = {}; try { j = JSON.parse(xhr.responseText); } catch {}
          resolve(normalizeDoc({ filename: file.name, size: file.size, ...j }));
        } else { let m = 'Upload failed'; try { m = JSON.parse(xhr.responseText).error || m; } catch {} reject(new Error(m)); }
      };
      xhr.onerror = () => reject(new Error('Network error'));
      xhr.send(fd);
    });
  },
  async remove(doc) {
    const r = await fetch(url(CONFIG.endpoints.remove(doc.id)), { method: 'DELETE' });
    if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || 'Delete failed'); }
  },
  download(doc) { window.open(url(CONFIG.endpoints.download(doc.id)), '_blank', 'noopener'); }
};

/* ─── Search History ─── */
const HISTORY_KEY = 'campussearch_history_v1';
function loadSearchHistory() {
  try { const raw = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]'); return Array.isArray(raw) ? raw : []; }
  catch { return []; }
}
function recordSearchTerm(query) {
  const term = String(query || '').trim(); if (!term) return;
  const key = term.toLowerCase(), history = loadSearchHistory();
  const existing = history.find(i => i.key === key);
  if (existing) { existing.count += 1; existing.term = term; existing.lastSearched = Date.now(); }
  else { history.push({ key, term, count: 1, lastSearched: Date.now() }); }
  history.sort((a, b) => b.count - a.count || b.lastSearched - a.lastSearched);
  try { localStorage.setItem(HISTORY_KEY, JSON.stringify(history.slice(0, 20))); } catch {}
  renderSuggestions();
}
function renderSuggestions() {
  const row = $('#tryRow'); if (!row) return;
  const history = loadSearchHistory(), hasHistory = history.length > 0;
  const terms = hasHistory ? history.slice(0, 4).map(i => i.term) : CONFIG.suggestions;
  row.innerHTML = `<span>${hasHistory ? 'Recent & frequent' : 'Try'}</span>` + terms.map(t => `<button type="button">${esc(t)}</button>`).join('');
}

/* ─── Stats ─── */
function renderStats() {
  const d = state.docs;
  const pub = d.filter(x => x.publicationStatus === 'PUBLISHED').length;
  const pend = d.filter(x => x.publicationStatus === 'PENDING_REVIEW').length;
  const fail = d.filter(x => x.extractionStatus === 'FAILED').length;
  const subjects = new Set(d.filter(x => x.publicationStatus === 'PUBLISHED').map(x => x.subjectCode)).size;
  const card = (label, val, sub, icon, cls) => `
    <div class="stat">
      <div class="stat-label"><span>${label}</span><span class="stat-ic ${cls}">${ic(icon, 15)}</span></div>
      <div class="stat-value">${state.loading ? '–' : val}</div>
      <div class="stat-sub">${sub}</div>
    </div>`;
  $('#stats').innerHTML =
    card('Published resources', pub, state.loading ? 'Loading…' : `Available to students`, 'check', 'ok') +
    card('Subjects covered', subjects, 'Across active taxonomy', 'file', 'neutral') +
    card('Pending review', pend, pend ? 'Awaiting admin approval' : 'Review queue clear', 'clock', 'warn') +
    card('Failed extractions', fail, fail ? 'Check format / encryption' : 'All healthy', 'alert', fail ? 'err' : 'neutral');
  $('#indexedLabel').textContent = `${pub} published`;
}

/* ─── Tables ─── */
const skeletonRows = n => Array.from({ length: n }, () => `<div class="sk-row"><div class="skeleton" style="width:38px;height:44px"></div><div style="flex:1;display:grid;gap:8px"><div class="skeleton" style="height:12px;width:45%"></div><div class="skeleton" style="height:10px;width:25%"></div></div></div>`).join('');
function rowHTML(d) {
  return `<div class="row" role="row" tabindex="0" data-id="${esc(d.id)}" aria-label="${esc(d.title)}">
    <div class="cell-name">${tile(d.name)}<div class="t"><strong title="${esc(d.title)}">${esc(d.title)}</strong><small>${esc(d.branch)} · Sem ${d.semester} · ${esc(d.academicYear)} · ${esc(ago(d.uploadedAt))}</small></div></div>
    <div class="cell-muted col-domain">${esc(d.subjectCode)} · ${esc(d.subjectName)}</div>
    <div class="cell-muted col-dept">${esc(CATEGORY_LABELS[d.category] || d.category)}</div>
    <div class="col-life">${pubBadge(d.publicationStatus)}</div>
    <div><span class="badge ${d.extractionStatus === 'COMPLETED' ? 'indexed' : d.extractionStatus === 'FAILED' ? 'failed' : 'processing'}">${esc(d.extractionStatus)}</span></div>
    <div class="cell-actions">
      <button class="btn btn-ghost btn-icon" data-act="view" title="Preview">${ic('eye')}</button>
      ${d.extractionStatus === 'COMPLETED' ? `<button class="btn btn-ghost btn-icon" data-act="download" title="Download">${ic('download')}</button>` : ''}
    </div></div>`;
}
const headHTML = `<div class="thead" role="row"><div>Title &amp; Context</div><div class="col-domain">Subject</div><div class="col-dept">Category</div><div class="col-life">Publication</div><div>Extraction</div><div></div></div>`;
const emptyLibrary = () => `<div class="empty" style="border:0"><div class="ic">${ic('file', 22)}</div><h3>No published documents yet</h3><p>Faculty uploads appear to students once an Administrator publishes them.</p></div>`;

function renderTables() {
  const recent = $('#recentTable'), full = $('#fullTable');
  if (state.loading) { recent.innerHTML = full.innerHTML = skeletonRows(3); return; }
  const sorted = [...state.docs].sort((a, b) => new Date(b.uploadedAt) - new Date(a.uploadedAt));
  recent.innerHTML = sorted.length ? headHTML + sorted.slice(0, 5).map(rowHTML).join('') : emptyLibrary();
  let list = [...state.docs];
  if (state.tCat !== 'ALL') list = list.filter(d => d.category === state.tCat);
  if (state.tFilter) {
    const f = state.tFilter.toLowerCase();
    list = list.filter(d => d.title.toLowerCase().includes(f) || d.name.toLowerCase().includes(f) || d.subjectCode.toLowerCase().includes(f) || d.subjectName.toLowerCase().includes(f));
  }
  const sorts = { newest: (a, b) => new Date(b.uploadedAt) - new Date(a.uploadedAt), oldest: (a, b) => new Date(a.uploadedAt) - new Date(b.uploadedAt), name: (a, b) => a.title.localeCompare(b.title) };
  list.sort(sorts[state.sort]);
  $('#tableCount').textContent = `${list.length} of ${state.docs.length} documents`;
  full.innerHTML = list.length ? headHTML + list.map(rowHTML).join('') : emptyLibrary();
}

function renderReviewQueue() {
  const box = $('#reviewTable');
  if (!box) return;
  if (!state.docs.length) { box.innerHTML = `<div class="empty" style="border:0"><h3>No submissions yet</h3></div>`; return; }
  const rows = state.docs.map(d => `<div class="row" data-id="${esc(d.id)}">
    <div class="cell-name">${tile(d.name)}<div class="t"><strong>${esc(d.title)}</strong><small>by ${esc(d.uploadedBy)} · ${esc(d.subjectCode)} · ${esc(CATEGORY_LABELS[d.category] || d.category)} (rev ${d.revision})</small></div></div>
    <div class="cell-muted col-domain">${pubBadge(d.publicationStatus)}</div>
    <div class="cell-muted col-dept"><span class="badge ${d.extractionStatus === 'COMPLETED' ? 'indexed' : 'failed'}">${esc(d.extractionStatus)}</span></div>
    <div style="grid-column: span 3; display:flex; gap:6px; justify-content:flex-end;">
      ${d.extractionStatus === 'COMPLETED' && d.publicationStatus !== 'PUBLISHED' ? `<button class="btn btn-primary btn-sm" data-mod="publish">Publish</button>` : ''}
      ${d.publicationStatus === 'PENDING_REVIEW' ? `<button class="btn btn-outline btn-sm" data-mod="return">Return</button>` : ''}
      ${d.publicationStatus === 'PUBLISHED' ? `<button class="btn btn-outline btn-sm" data-mod="archive">Archive</button>` : ''}
    </div>
  </div>`).join('');
  box.innerHTML = `<div class="thead"><div>Document</div><div class="col-domain">Publication</div><div class="col-dept">Extraction</div><div style="grid-column:span 3;text-align:right">Actions</div></div>` + rows;
}

/* ─── Search ─── */
let searchSeq = 0;
async function runSearch(q, { scroll = false, record = false } = {}) {
  state.query = q.trim();
  const box = $('#results');
  if (!state.query) { state.results = null; box.hidden = true; box.innerHTML = ''; return; }
  if (record) recordSearchTerm(state.query);
  const seq = ++searchSeq, t0 = performance.now();
  box.hidden = false;
  box.innerHTML = `<div class="results-head"><div><h2>Searching…</h2></div></div><div class="result-list">${skeletonRows(2)}</div>`;
  if (scroll) box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  try {
    const res = await api.search(state.query);
    if (seq !== searchSeq) return;
    state.results = res; renderResults(Math.round(performance.now() - t0));
  } catch (e) {
    if (seq !== searchSeq) return;
    box.innerHTML = `<div class="empty"><div class="ic">${ic('alert', 22)}</div><h3>Search unavailable</h3><p>${esc(e.message)}</p></div>`;
  }
}

function renderResults(ms) {
  const box = $('#results'), terms = termsOf(state.query), res = state.results || [];
  if (!res.length) {
    box.innerHTML = `<div class="empty">
      <div class="ic">${ic('search', 22)}</div>
      <h3>No matching documents found</h3>
      <p>No published documents matched “${esc(state.query)}” with your current academic filters.</p>
      <div style="display:flex;gap:8px;justify-content:center"><button class="btn btn-outline" id="clearSearch">Clear search &amp; filters</button></div></div>`;
    return;
  }
  box.innerHTML = `<div class="results-head">
      <div><h2>${res.length} published match${res.length === 1 ? '' : 'es'} for <mark>“${esc(state.query)}”</mark></h2><p class="meta">Ranked deterministically in ${ms} ms</p></div>
      <button class="btn btn-outline btn-sm" id="clearSearch">${ic('x', 14)} Clear</button></div>
    <div class="result-list">${res.map((d, i) => `
      <article class="result" data-id="${esc(d.id)}" style="animation-delay:${i * 40}ms" tabindex="0">
        ${tile(d.name)}
        <div style="min-width:0">
          <div class="result-title">
            <h3>${highlight(d.title, terms)}</h3>
            <span class="badge domain">${esc(d.subjectCode)} · Sem ${d.semester}</span>
            <span class="badge ref">${esc(CATEGORY_LABELS[d.category] || d.category)}</span>
            ${d.matchType === 'metadata_only' ? `<span class="badge archived">Metadata match</span>` : ''}
            ${d.crossPage ? `<span class="badge pending_review">Cross-page match</span>` : ''}
          </div>
          <div class="result-meta">
            <span>${esc(d.subjectName)}</span>
            <span>${esc(d.branch)} · ${esc(d.academicYear)}</span>
            ${d.unit ? `<span>Unit ${d.unit}</span>` : ''}
            <span>Score: ${d.score}</span>
          </div>
          ${d.excerpts.map(ex => `<p class="snippet">${ex.page_no ? `<span class="page-pill">Page ${ex.page_no}</span> ` : ''}${highlight(ex.text, terms)}</p>`).join('')}
        </div>
        <div class="result-actions"><button class="btn btn-outline btn-sm" data-act="view">Open ${ic('arrow', 14)}</button><button class="btn btn-ghost btn-icon" data-act="download" title="Download">${ic('download')}</button></div>
      </article>`).join('')}</div>`;
}

/* ─── Drawer ─── */
const findDoc = id => state.docs.find(d => d.id === id) || (state.results || []).find(d => d.id === id);
function renderDrawerContent(d, loadingText = false) {
  const terms = termsOf(state.query);
  let textHtml = '<span style="opacity:.6">No extracted text available.</span>';
  if (loadingText) textHtml = '<span style="opacity:.6">Loading extracted pages…</span>';
  else if (d.pages && d.pages.length) {
    textHtml = d.pages.map(p => `${p.page_no ? `<span class="page-block-label">── Page ${p.page_no} ──</span>\n` : ''}${highlight(p.text, terms)}`).join('\n\n');
  }
  const canResubmit = state.user && (d.uploadedBy === state.user.username || state.role === 'ADMIN') && d.publicationStatus === 'RETURNED';
  const canDelete = state.role === 'ADMIN' || (d.publicationStatus === 'PRIVATE' && state.user && d.uploadedBy === state.user.username);
  $('#drawer').innerHTML = `
    <div class="drawer-head">${tile(d.name)}
      <div style="flex:1;min-width:0"><h2 id="drawerTitle">${esc(d.title)}</h2><div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap">${pubBadge(d.publicationStatus)}<span class="badge domain">${esc(d.subjectCode)} · Sem ${d.semester}</span></div></div>
      <button class="btn btn-ghost btn-icon" id="closeDrawer" aria-label="Close">${ic('x', 18)}</button></div>
    <div class="drawer-body">
      <dl class="meta-grid">
        <div><dt>Subject</dt><dd>${esc(d.subjectCode)} — ${esc(d.subjectName)}</dd></div>
        <div><dt>Branch &amp; Sem</dt><dd>${esc(d.branch)} · Semester ${d.semester}</dd></div>
        <div><dt>Category</dt><dd>${esc(CATEGORY_LABELS[d.category] || d.category)}</dd></div>
        <div><dt>Academic Year</dt><dd>${esc(d.academicYear)}${d.unit ? ` · Unit ${d.unit}` : ''}</dd></div>
        <div><dt>File &amp; Pages</dt><dd>${esc(d.name)} (${d.type === 'pdf' ? `${d.pageCount} pages` : 'TXT'})</dd></div>
        <div><dt>Uploaded By</dt><dd>${esc(d.uploadedBy || '—')} (rev ${d.revision})</dd></div>
      </dl>
      ${d.reviewReason ? `<div style="margin-bottom:14px;padding:10px 12px;border-radius:10px;background:var(--warn-bg);color:var(--warn);font-size:13px"><strong>Returned Reason:</strong> ${esc(d.reviewReason)}</div>` : ''}
      ${d.errorMessage ? `<div style="margin-bottom:14px;padding:10px 12px;border-radius:10px;background:var(--err-bg);color:var(--err);font-size:13px">${esc(d.errorMessage)}</div>` : ''}
      <div class="text-head"><h3>Extracted content</h3><button class="btn btn-ghost btn-sm" id="copyText">${ic('copy', 14)} Copy</button></div>
      <div class="codeblock" tabindex="0">${textHtml}</div>
    </div>
    <div class="drawer-foot">
      <div style="display:flex;gap:6px">
        ${canDelete ? `<button class="btn btn-danger btn-sm" id="deleteDoc">${ic('trash', 14)} Delete</button>` : ''}
        ${canResubmit ? `<button class="btn btn-outline btn-sm" id="resubmitDoc">Resubmit</button>` : ''}
      </div>
      ${d.extractionStatus === 'COMPLETED' ? `<button class="btn btn-primary btn-sm" id="dlDoc">${ic('download', 14)} Download Original</button>` : ''}
    </div>`;
}

async function openDrawer(id, trigger) {
  const d = findDoc(id); if (!d) return;
  state.openId = id; state.lastFocus = trigger || document.activeElement;
  const needsFetch = !d.pages?.length && d.extractionStatus === 'COMPLETED';
  renderDrawerContent(d, needsFetch);
  $('#drawer').classList.add('open'); $('#drawer').setAttribute('aria-hidden', 'false'); $('#scrim').classList.add('open');
  document.body.style.overflow = 'hidden';
  if (needsFetch) {
    try {
      const full = await api.detail(id);
      Object.assign(d, full);
      if (state.openId === id) renderDrawerContent(d, false);
    } catch (e) { if (state.openId === id) { toast(e.message, 'err'); closeDrawer(); } }
  }
}
function closeDrawer() {
  $('#drawer').classList.remove('open'); $('#drawer').setAttribute('aria-hidden', 'true'); $('#scrim').classList.remove('open');
  document.body.style.overflow = ''; state.openId = null; state.lastFocus?.focus?.();
}

/* ─── Audit Log & Admin Users ─── */
async function loadUsersTable() {
  const box = $('#usersTable'); if (!box) return;
  box.innerHTML = skeletonRows(3);
  try {
    const users = await api.listUsers();
    if (!users.length) {
      box.innerHTML = `<div class="empty" style="border:0"><h3>No self-registered users yet</h3><p>Accounts created via "Create account" will appear here.</p></div>`;
      return;
    }
    const head = `<div class="audit-head"><div>Username</div><div>Role</div><div>Status</div><div>Full Name</div><div>Actions</div></div>`;
    const rows = users.map(u => `<div class="audit-row" data-username="${esc(u.username)}">
      <div class="cell-muted mono">${esc(u.username)}</div>
      <div><select class="select" data-user-role aria-label="Role for ${esc(u.username)}">
        <option value="STUDENT" ${u.role === 'STUDENT' ? 'selected' : ''}>STUDENT</option>
        <option value="FACULTY" ${u.role === 'FACULTY' ? 'selected' : ''}>FACULTY</option>
        <option value="ADMIN" ${u.role === 'ADMIN' ? 'selected' : ''}>ADMIN</option>
      </select></div>
      <div><span class="badge ${u.active ? 'indexed' : 'failed'}">${u.active ? 'Active' : 'Disabled'}</span></div>
      <div class="cell-muted">${esc(u.display_name)}</div>
      <div><button class="btn btn-outline btn-sm" data-toggle-active="${u.active ? 'false' : 'true'}">${u.active ? 'Disable' : 'Enable'}</button></div>
    </div>`).join('');
    box.innerHTML = head + rows;
  } catch (e) { box.innerHTML = `<div class="empty" style="border:0"><h3>Access Restricted</h3><p>${esc(e.message)}</p></div>`; }
}

async function loadAuditLog() {
  const box = $('#auditTable'); box.innerHTML = skeletonRows(3);
  try {
    const events = await api.audit();
    if (!events.length) { box.innerHTML = `<div class="empty" style="border:0"><h3>No audit events yet</h3></div>`; return; }
    const head = `<div class="audit-head"><div>Timestamp (UTC)</div><div>Event</div><div>Role</div><div>Target</div><div>Details</div></div>`;
    const rows = events.map(ev => `<div class="audit-row"><div class="cell-muted mono" style="font-size:12px">${esc(ev.timestamp)}</div><div><span class="badge ${ev.event_type === 'ACCESS_DENIED' ? 'failed' : 'indexed'}">${esc(ev.event_type)}</span></div><div class="cell-muted">${esc(ev.actor_role)}</div><div class="cell-muted">${esc(ev.target_name || ev.target_id || '—')}</div><div class="cell-muted">${esc(ev.details || '—')}</div></div>`).join('');
    box.innerHTML = head + rows;
  } catch (e) { box.innerHTML = `<div class="empty" style="border:0"><h3>Access Restricted</h3><p>${esc(e.message)}</p></div>`; }
}

/* ─── Palette ─── */
let pSel = 0, pItems = [];
const pLoad = debounce(async q => {
  const list = $('#paletteList'), terms = termsOf(q);
  if (!q.trim()) pItems = state.docs.filter(d => d.publicationStatus === 'PUBLISHED').slice(0, 6);
  else { try { pItems = await api.search(q); } catch { pItems = []; } if ($('#paletteInput').value !== q) return; }
  pSel = 0;
  if (!pItems.length) { list.innerHTML = `<li class="palette-empty">No published documents match “${esc(q)}”</li>`; return; }
  list.innerHTML = pItems.map((d, i) => `<li class="p-item" role="option" id="po${i}" data-i="${i}" aria-selected="${i === 0}">${tile(d.name)}<div class="t"><strong>${highlight(d.title, terms)}</strong><small>${esc(d.subjectCode)} · Sem ${d.semester} · ${esc(CATEGORY_LABELS[d.category] || d.category)}</small></div><span class="kbd">↵</span></li>`).join('');
}, 120);
function openPalette() { $('#paletteWrap').classList.add('open'); state.lastFocus = document.activeElement; const i = $('#paletteInput'); i.value = ''; i.focus(); pLoad(''); document.body.style.overflow = 'hidden'; }
function closePalette() { $('#paletteWrap').classList.remove('open'); document.body.style.overflow = ''; state.lastFocus?.focus?.(); }
function pMove(d) { if (!pItems.length) return; pSel = (pSel + d + pItems.length) % pItems.length; $$('.p-item').forEach((el, i) => el.setAttribute('aria-selected', i === pSel)); }
function pOpen(i = pSel) { const d = pItems[i]; if (!d) return; closePalette(); if (!findDoc(d.id)) state.docs.push(d); openDrawer(d.id, $('#openPalette')); }

/* ─── Upload ─── */
let uid = 0;
function queueItem(file) {
  const id = ++uid, li = document.createElement('li');
  li.className = 'q-item'; li.id = 'q' + id;
  li.innerHTML = `${tile(file.name)}<div style="min-width:0"><div class="q-name">${esc(file.name)}</div><div class="q-meta"><span>${fmtSize(file.size)}</span><span class="q-state">Waiting…</span></div><div class="q-bar"><i></i></div></div><button class="btn btn-ghost btn-icon" data-dismiss>${ic('x', 16)}</button>`;
  $('#queue').prepend(li); return li;
}
async function handleFiles(files) {
  const meta = {
    title: $('#metaTitle').value.trim(),
    branch: $('#metaBranch').value,
    semester: $('#metaSemester').value,
    subject_code: $('#metaSubject').value,
    document_category: $('#metaCategory').value,
    academic_year: $('#metaYear').value,
    unit: $('#metaUnit').value.trim(),
    tags: $('#metaTags').value.trim()
  };
  let anyUploaded = false;
  for (const file of files) {
    const li = queueItem(file), ext = extOf(file.name);
    const fail = msg => { li.classList.add('fail'); $('.q-state', li).textContent = msg; $('.q-state', li).style.color = 'var(--err)'; toast(`${file.name}: ${msg}`, 'err'); };
    if (!CONFIG.allowed.includes(ext)) { fail('Allowed formats: PDF, DOCX, PPTX, TXT, MD, CSV'); continue; }
    if (file.size > CONFIG.maxBytes) { fail('Larger than the 5 MiB limit'); continue; }
    if (file.size === 0) { fail('This file is empty'); continue; }
    $('.q-state', li).textContent = 'Uploading & extracting…';
    try {
      const doc = await api.upload(file, meta, p => { $('.q-bar > i', li).style.width = `${Math.round(p)}%`; });
      li.classList.add('done'); $('.q-bar > i', li).style.width = '100%';
      const isPrivate = doc.publicationStatus === 'PRIVATE';
      const label = isPrivate ? 'Ready to search' : doc.publicationStatus === 'PUBLISHED' ? 'Published' : 'Pending Review';
      $('.q-state', li).textContent = `${label} (${doc.type === 'pdf' ? `${doc.pageCount} pages` : doc.type.toUpperCase()})`;
      $('.q-state', li).style.color = 'var(--ok)';
      toast(isPrivate ? `${file.name} uploaded and ready to search` : `${file.name} published to Academic Library`);
      anyUploaded = true;
    } catch (e) { fail(e.message || 'Upload failed'); anyUploaded = true; }
  }
  if (anyUploaded) await refreshAll();
}

/* ─── Routing & Auth ─── */
function route() {
  const h = location.hash;
  const page = h.startsWith('#/audit') ? 'audit' : h.startsWith('#/users') ? 'users' : h.startsWith('#/review') ? 'review' : h.startsWith('#/library') ? 'library' : 'home';
  $$('[data-page]').forEach(p => p.classList.toggle('active', p.dataset.page === page));
  $$('[data-route]').forEach(a => a.removeAttribute('aria-current'));
  $$('[data-route]').forEach(a => { if (a.dataset.route === page) a.setAttribute('aria-current', 'page'); });
  if (page === 'audit') loadAuditLog();
  if (page === 'users') loadUsersTable();
  if (page === 'review') renderReviewQueue();
  window.scrollTo({ top: 0 });
}

async function refreshAll() {
  state.loading = true; renderStats(); renderTables();
  try { state.docs = await api.list(); } catch (e) { toast(e.message, 'err'); }
  state.loading = false; renderStats(); renderTables(); renderReviewQueue();
  if (state.query) runSearch(state.query);
  if (location.hash.startsWith('#/audit')) loadAuditLog();
}

function switchAuthTab(tab) {
  const isReg = tab === 'register';
  $$('[data-auth-tab]').forEach(b => {
    const active = b.dataset.authTab === tab;
    b.classList.toggle('is-active', active);
    b.setAttribute('aria-selected', active);
  });
  $('#loginForm').hidden = isReg;
  $('#registerForm').hidden = !isReg;
  $('#loginErr').hidden = true;
  $('#regErr').hidden = true;
}

function openSignInModal(tab = 'login') { switchAuthTab(tab); $('#authGate').hidden = false; setTimeout(() => $(tab === 'register' ? '#regName' : '#loginUser')?.focus(), 40); }
function closeSignInModal() { $('#authGate').hidden = true; }

function updateHeroGreeting(user) {
  const el = $('#heroGreeting');
  if (!el) return;
  el.textContent = '';
  if (!user) return;
  const name = (user.display_name || user.username || 'there').trim();
  const hour = new Date().getHours();
  const tod = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
  const prompts = [
    [`${tod}, `, `${name}.`],
    [`${tod}, ${name} — `, `what's on your mind today?`],
    [`Welcome, ${name} — `, `what can I help with?`],
    [`Hey ${name}, `, `what are we working on?`],
    [`${name}, `, `how can I help you today?`],
    [`Ready when you are, `, `${name}.`],
    [`Where should we begin, `, `${name}?`]
  ];
  const [lead, accent] = prompts[Math.floor(Math.random() * prompts.length)];
  el.appendChild(document.createTextNode(lead));
  const em = document.createElement('em');
  em.textContent = accent;
  el.appendChild(em);
}

function applyAuthState(user) {
  state.user = user;
  state.role = user ? user.role : 'STUDENT';
  const authed = Boolean(user);
  $('#landingView').hidden = authed;
  $('#authGate').hidden = true;
  $('#openSignInBtn').hidden = authed;
  $('#main').hidden = !authed;
  $('#navLinks').hidden = !authed;
  $('#openPalette').hidden = !authed;
  $('#logoutBtn').hidden = !authed;
  $('#userBadge').hidden = !authed;

  if (authed) {
    const isAdmin = user.role === 'ADMIN';
    $('#navAuditItem').hidden = !isAdmin;
    $('#navUsersItem').hidden = !isAdmin;
    $('#navReviewItem').hidden = !isAdmin;
    $('#navUpload').hidden = false;
    $('#uploadSection').hidden = false;
    const uploadDesc = $('#uploadSection .section-head p');
    if (uploadDesc) {
      uploadDesc.textContent = user.role === 'STUDENT'
        ? 'Your personal uploads are private to your account and searchable immediately.'
        : 'Faculty uploads are published immediately to the Academic Library.';
    }
    $('#userBadge').textContent = `${user.display_name} · ${user.role}`;
    $('#userBadge').className = `role-badge ${user.role.toLowerCase()}`;
    $('#activeRoleLabel').textContent = ROLE_LABELS[user.role] || user.role;
    updateHeroGreeting(user);
    if (!isAdmin && (location.hash.startsWith('#/audit') || location.hash.startsWith('#/review') || location.hash.startsWith('#/users'))) location.hash = '#/';
    route(); refreshAll();
  } else {
    state.docs = []; state.results = null;
  }
}

$('#openSignInBtn').addEventListener('click', () => openSignInModal('login'));
$('#heroSignInBtn').addEventListener('click', () => openSignInModal('login'));
$('#closeSignInBtn').addEventListener('click', closeSignInModal);
$('#authGate').addEventListener('mousedown', e => { if (e.target.id === 'authGate') closeSignInModal(); });
$$('[data-auth-tab]').forEach(b => b.addEventListener('click', () => switchAuthTab(b.dataset.authTab)));
const EYE_OPEN = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
const EYE_OFF = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-6.5 0-10-7-10-7a18.5 18.5 0 0 1 5.06-5.94"/><path d="M9.9 4.24A10.94 10.94 0 0 1 12 5c6.5 0 10 7 10 7a18.5 18.5 0 0 1-2.16 3.19"/><path d="M1 1l22 22"/></svg>';
$$('.pw-toggle').forEach(btn => btn.addEventListener('click', () => {
  const input = document.getElementById(btn.dataset.pwTarget);
  if (!input) return;
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  btn.innerHTML = show ? EYE_OFF : EYE_OPEN;
  btn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
}));
const checkPwRules = val => {
  const rules = {
    len: val.length >= 8,
    digit: /\d/.test(val),
    special: /[^A-Za-z0-9\s]/.test(val)
  };
  Object.entries(rules).forEach(([k, ok]) => {
    const li = $(`#pwRules [data-rule="${k}"]`);
    if (li) li.classList.toggle('ok', ok);
  });
  return rules.len && rules.digit && rules.special;
};
$('#regPass').addEventListener('input', e => checkPwRules(e.target.value));
$('#loginForm').addEventListener('submit', async e => {
  e.preventDefault(); const errEl = $('#loginErr'); errEl.hidden = true; $('#loginBtn').disabled = true;
  try { const user = await api.login($('#loginUser').value, $('#loginPass').value); toast(`Signed in as ${user.display_name}`); applyAuthState(user); }
  catch (err) { errEl.textContent = err.message; errEl.hidden = false; }
  finally { $('#loginBtn').disabled = false; }
});
$('#registerForm').addEventListener('submit', async e => {
  e.preventDefault(); const errEl = $('#regErr'); errEl.hidden = true;
  if (!checkPwRules($('#regPass').value)) {
    errEl.textContent = 'Password must be at least 8 characters and include a number and a special character.';
    errEl.hidden = false;
    return;
  }
  $('#regBtn').disabled = true;
  try {
    const user = await api.register({
      display_name: $('#regName').value,
      username: $('#regUser').value,
      role: $('#regRole').value,
      password: $('#regPass').value
    });
    toast(`Account created! Welcome, ${user.display_name}`);
    applyAuthState(user);
  } catch (err) {
    errEl.textContent = err.message; errEl.hidden = false;
  } finally { $('#regBtn').disabled = false; }
});
$('#refreshUsers').addEventListener('click', loadUsersTable);
$('#usersTable').addEventListener('click', async e => {
  const btn = e.target.closest('[data-toggle-active]'); if (!btn) return;
  const row = btn.closest('[data-username]');
  try {
    await api.updateUser(row.dataset.username, { active: btn.dataset.toggleActive === 'true' });
    toast(`Updated ${row.dataset.username}`);
    loadUsersTable();
  } catch (err) { toast(err.message, 'err'); }
});
$('#usersTable').addEventListener('change', async e => {
  const sel = e.target.closest('[data-user-role]'); if (!sel) return;
  const row = sel.closest('[data-username]');
  try {
    await api.updateUser(row.dataset.username, { role: sel.value });
    toast(`Updated ${row.dataset.username} role to ${sel.value}`);
    loadUsersTable();
  } catch (err) { toast(err.message, 'err'); loadUsersTable(); }
});
$('#logoutBtn').addEventListener('click', async () => { await api.logout(); toast('Signed out'); applyAuthState(null); });

$('#searchForm').addEventListener('submit', e => { e.preventDefault(); runSearch($('#q').value, { scroll: true, record: true }); });
['#fBranch', '#fSemester', '#fSubject', '#fCategory', '#fYear'].forEach(sel => $(sel).addEventListener('change', () => { if (state.query) runSearch(state.query); }));
$('#tryRow').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; $('#q').value = b.textContent; runSearch(b.textContent, { scroll: true, record: true }); });
renderSuggestions();

$('#results').addEventListener('click', e => {
  if (e.target.closest('#clearSearch')) {
    $('#q').value = '';
    ['#fBranch', '#fSemester', '#fSubject', '#fCategory', '#fYear'].forEach(s => $(s).value = 'ALL');
    runSearch(''); return;
  }
  const card = e.target.closest('.result'); if (!card) return;
  const d = findDoc(card.dataset.id);
  if (e.target.closest('[data-act="download"]')) { api.download(d); return; }
  openDrawer(card.dataset.id, card);
});

['#recentTable', '#fullTable'].forEach(s => $(s).addEventListener('click', e => {
  const row = e.target.closest('.row'); if (!row) return;
  const d = findDoc(row.dataset.id);
  if (e.target.closest('[data-act="download"]')) { api.download(d); return; }
  openDrawer(row.dataset.id, row);
}));

$('#reviewTable').addEventListener('click', async e => {
  const row = e.target.closest('.row'); if (!row) return;
  const d = findDoc(row.dataset.id);
  const modBtn = e.target.closest('[data-mod]');
  if (!modBtn) { openDrawer(d.id, row); return; }
  const act = modBtn.dataset.mod;
  try {
    if (act === 'publish') { await api.action(CONFIG.endpoints.publish(d.id), { revision: d.revision }); toast(`Published "${d.title}"`); }
    else if (act === 'archive') { await api.action(CONFIG.endpoints.archive(d.id), { revision: d.revision }); toast(`Archived "${d.title}"`); }
    else if (act === 'return') {
      const reason = prompt('Enter reason for returning to Faculty:');
      if (!reason || !reason.trim()) return;
      await api.action(CONFIG.endpoints.ret(d.id), { reason: reason.trim(), revision: d.revision });
      toast(`Returned "${d.title}"`);
    }
    await refreshAll();
  } catch (err) { toast(err.message, 'err'); }
});

$('#tableFilter').addEventListener('input', e => { state.tFilter = e.target.value; renderTables(); });
$('#tableCategory').addEventListener('change', e => { state.tCat = e.target.value; renderTables(); });
$('#sortSel').addEventListener('change', e => { state.sort = e.target.value; renderTables(); });
$('#refreshAudit').addEventListener('click', loadAuditLog);
$('#refreshReview').addEventListener('click', refreshAll);

$('#scrim').addEventListener('click', closeDrawer);
$('#drawer').addEventListener('click', async e => {
  const d = findDoc(state.openId);
  if (e.target.closest('#closeDrawer')) return closeDrawer();
  if (e.target.closest('#dlDoc')) return api.download(d);
  if (e.target.closest('#copyText')) {
    const full = (d.pages || []).map(p => p.text).join('\n\n');
    try { await navigator.clipboard.writeText(full); toast('Extracted text copied'); } catch { toast('Could not copy', 'err'); }
    return;
  }
  if (e.target.closest('#resubmitDoc')) {
    try { await api.action(CONFIG.endpoints.resubmit(d.id), { revision: d.revision }); toast('Resubmitted for review'); closeDrawer(); await refreshAll(); }
    catch (err) { toast(err.message, 'err'); }
    return;
  }
  const del = e.target.closest('#deleteDoc');
  if (del) {
    if (!del.classList.contains('armed')) { del.classList.add('armed'); del.textContent = 'Confirm delete'; return; }
    try { await api.remove(d); closeDrawer(); await refreshAll(); toast(`${d.title} deleted`); }
    catch (err) { toast(err.message, 'err'); }
  }
});

const dz = $('#dropzone'), fi = $('#fileInput');
const pick = () => fi.click();
$('#browseBtn').addEventListener('click', e => { e.stopPropagation(); pick(); });
$('#navUpload').addEventListener('click', () => { location.hash = '#/'; setTimeout(() => $('#uploadSection').scrollIntoView({ behavior: 'smooth', block: 'center' }), 80); });
dz.addEventListener('click', pick);
fi.addEventListener('change', () => { handleFiles([...fi.files]); fi.value = ''; });
['dragenter', 'dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('is-over'); }));
['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('is-over'); }));
dz.addEventListener('drop', e => handleFiles([...e.dataTransfer.files]));
$('#queue').addEventListener('click', e => { const b = e.target.closest('[data-dismiss]'); if (b) b.closest('.q-item').remove(); });

$('#openPalette').addEventListener('click', openPalette);
$('#paletteWrap').addEventListener('mousedown', e => { if (e.target.id === 'paletteWrap') closePalette(); });
$('#paletteInput').addEventListener('input', e => pLoad(e.target.value));
$('#paletteList').addEventListener('click', e => { const i = e.target.closest('.p-item'); if (i) pOpen(+i.dataset.i); });
document.addEventListener('keydown', e => {
  const inField = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName);
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k' && state.user) { e.preventDefault(); openPalette(); return; }
  if (e.key === '/' && !inField && state.user) { e.preventDefault(); $('#q').focus(); return; }
  if (e.key === 'Escape') { closePalette(); closeDrawer(); closeSignInModal(); }
});
window.addEventListener('hashchange', route);
api.me().then(res => applyAuthState(res.authenticated ? res.user : null)).catch(() => applyAuthState(null));
})();
