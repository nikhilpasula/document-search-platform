(() => {
'use strict';

const DOMAIN_LABELS = {
  patient_records: 'Patient & Diagnostic',
  clinical_sops: 'Policies & SOPs',
  biomedical_facilities: 'Biomedical & Facilities',
  billing_claims: 'Billing & Claims',
  compliance_quality: 'Compliance & Quality',
  research_education: 'Research & Education'
};

const SCOPE_LABELS = {
  public: 'Public / Education',
  internal_staff: 'Internal Staff',
  clinical_restricted: 'Clinical Restricted',
  biomedical_ops: 'Biomedical Ops',
  finance_claims: 'Finance & Claims',
  quality_compliance: 'Quality / Audit'
};

const ROLE_LABELS = {
  admin: 'Administrator',
  clinician: 'Clinician',
  user: 'Staff User',
  public: 'Public'
};

const CONFIG = {
  API_BASE: '',
  endpoints: {
    me:       '/api/auth/me',
    login:    '/api/auth/login',
    logout:   '/api/auth/logout',
    list:     '/api/documents',
    detail:   id => `/api/documents/${encodeURIComponent(id)}`,
    upload:   '/api/upload',
    search:   '/api/search',
    audit:    '/api/audit',
    remove:   id => `/api/documents/${encodeURIComponent(id)}`,
    download: id => `/api/documents/${encodeURIComponent(id)}/download`
  },
  maxBytes: 5 * 1024 * 1024,
  allowed: ['pdf', 'txt'],
  suggestions: ['DEMO-P001', 'infection', 'MRI', 'accreditation']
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
const termsOf = q => [...new Set(String(q).toLowerCase().split(/[^\p{L}\p{N}_-]+/u).filter(t => t.length > 1))];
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
const tile = name => { const e = extOf(name) === 'pdf' ? 'pdf' : 'txt'; return `<span class="ftile ${e}" aria-hidden="true">${e.toUpperCase()}</span>`; };
const STATUS_LABELS = { indexed: 'Indexed', processing: 'Processing', failed: 'Failed' };
const badge = s => `<span class="badge ${esc(s)}">${STATUS_LABELS[s] || esc(s)}</span>`;

function toast(msg, kind = 'ok') {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.innerHTML = `${ic(kind === 'err' ? 'alert' : 'check', 18)}<span>${esc(msg)}</span>`;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 240); }, 3600);
}

/* ═══════════════════════════════════════════════════════════
   DATA LAYER
   ═══════════════════════════════════════════════════════════ */
function normalizeDoc(d) {
  const name = d.filename ?? d.name ?? 'untitled';
  const raw = String(d.status ?? 'indexed').toLowerCase();
  const status = ['completed', 'success', 'done', 'ready'].includes(raw) ? 'indexed' : ['error', 'failure'].includes(raw) ? 'failed' : ['pending', 'uploading', 'extracting', 'queued'].includes(raw) ? 'processing' : raw;
  return {
    id: String(d.document_id ?? d.id ?? name),
    name,
    title: d.title || name,
    type: extOf(name) === 'pdf' ? 'pdf' : 'txt',
    size: Number(d.file_size ?? d.size ?? 0),
    uploadedAt: d.uploaded_at ?? new Date().toISOString(),
    status,
    s3Key: d.s3_key ?? `uploads/${name}`,
    text: d.extracted_text ?? d.text ?? '',
    pages: Array.isArray(d.pages) ? d.pages : [],
    pageCount: Number(d.page_count ?? 1),
    matchedPages: Array.isArray(d.matched_pages) ? d.matched_pages : [],
    domain: d.domain || 'clinical_sops',
    department: d.department || 'General Operations',
    version: d.version || 'v1.0',
    lifecycle: d.lifecycle || 'approved',
    referenceId: d.reference_id || '',
    accessScope: d.access_scope || 'internal_staff',
    errorMessage: d.error_message || '',
    snippet: d.snippet || ''
  };
}
const unwrap = (j, keys) => Array.isArray(j) ? j : (keys.map(k => j?.[k]).find(Array.isArray) ?? []);
const url = p => (CONFIG.API_BASE || '') + p;

const state = {
  user: null,
  role: 'user',
  docs: [],
  loading: true,
  query: '',
  type: 'all',
  domain: 'all',
  lifecycle: 'all',
  results: null,
  tFilter: '',
  tDomain: 'all',
  sort: 'newest',
  openId: null,
  lastFocus: null
};

const api = {
  async me() {
    const r = await fetch(url(CONFIG.endpoints.me));
    return r.json();
  },
  async login(username, password) {
    const r = await fetch(url(CONFIG.endpoints.login), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Sign in failed');
    return j.user;
  },
  async logout() {
    await fetch(url(CONFIG.endpoints.logout), { method: 'POST' });
  },
  async list() {
    const r = await fetch(url(CONFIG.endpoints.list));
    if (r.status === 401) { handleUnauthorized(); throw new Error('Please sign in'); }
    if (!r.ok) throw new Error('Could not load documents');
    return unwrap(await r.json(), ['documents']).map(normalizeDoc);
  },
  async detail(id) {
    const r = await fetch(url(CONFIG.endpoints.detail(id)));
    if (r.status === 401) { handleUnauthorized(); throw new Error('Please sign in'); }
    if (!r.ok) {
      let m = 'Could not load document details';
      try { m = (await r.json()).error || m; } catch {}
      throw new Error(m);
    }
    return normalizeDoc(await r.json());
  },
  async search(q, type, domain, lifecycle) {
    const u = new URL(url(CONFIG.endpoints.search), location.href);
    u.searchParams.set('q', q);
    if (type && type !== 'all') u.searchParams.set('type', type);
    if (domain && domain !== 'all') u.searchParams.set('domain', domain);
    if (lifecycle && lifecycle !== 'all') u.searchParams.set('lifecycle', lifecycle);
    const r = await fetch(u);
    if (r.status === 401) { handleUnauthorized(); throw new Error('Please sign in'); }
    if (!r.ok) {
      let m = 'Search failed';
      try { m = (await r.json()).error || m; } catch {}
      throw new Error(m);
    }
    return unwrap(await r.json(), ['documents', 'results']).map(normalizeDoc);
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
      Object.entries(meta).forEach(([k, v]) => fd.append(k, v));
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
    if (!r.ok) {
      let m = 'Delete failed';
      try { m = (await r.json()).error || m; } catch {}
      throw new Error(m);
    }
  },
  download(doc) {
    window.open(url(CONFIG.endpoints.download(doc.id)), '_blank', 'noopener');
  }
};

/* ─── Search History (frequent + recent) ─── */
const HISTORY_KEY = 'docsearch_hc_history_v1';
function loadSearchHistory() {
  try {
    const raw = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
    return Array.isArray(raw) ? raw : [];
  } catch { return []; }
}
function recordSearchTerm(query) {
  const term = String(query || '').trim();
  if (!term) return;
  const key = term.toLowerCase();
  const history = loadSearchHistory();
  const existing = history.find(item => item.key === key);
  if (existing) {
    existing.count += 1;
    existing.term = term;
    existing.lastSearched = Date.now();
  } else {
    history.push({ key, term, count: 1, lastSearched: Date.now() });
  }
  history.sort((a, b) => b.count - a.count || b.lastSearched - a.lastSearched);
  try { localStorage.setItem(HISTORY_KEY, JSON.stringify(history.slice(0, 20))); } catch {}
  renderSuggestions();
}
function renderSuggestions() {
  const row = $('#tryRow');
  if (!row) return;
  const history = loadSearchHistory();
  const hasHistory = history.length > 0;
  const terms = hasHistory ? history.slice(0, 5).map(i => i.term) : CONFIG.suggestions;
  row.innerHTML = `<span>${hasHistory ? 'Recent & frequent' : 'Try'}</span>` +
    terms.map(t => `<button type="button">${esc(t)}</button>`).join('');
}

/* ─── Stats ─── */
function renderStats() {
  const d = state.docs, total = d.length;
  const by = s => d.filter(x => x.status === s).length;
  const idx = by('indexed'), fail = by('failed');
  const bytes = d.reduce((n, x) => n + x.size, 0);
  const pct = total ? Math.round(idx / total * 100) : 0;
  const domains = new Set(d.map(x => x.domain)).size;
  const card = (label, val, sub, icon, cls, meter) => `
    <div class="stat">
      <div class="stat-label"><span>${label}</span><span class="stat-ic ${cls}">${ic(icon, 15)}</span></div>
      <div class="stat-value" data-count="${val}">${state.loading ? '–' : val}</div>
      <div class="stat-sub">${sub}</div>${meter ? `<div class="meter" aria-hidden="true"><i style="width:${pct}%"></i></div>` : ''}
    </div>`;
  $('#stats').innerHTML =
    card('Authorized files', total, state.loading ? 'Loading…' : `${fmtSize(bytes)} in S3 (${ROLE_LABELS[state.role]})`, 'file', 'neutral') +
    card('Indexed', idx, `${pct}% searchable`, 'check', 'ok', true) +
    card('Domains active', domains, 'Healthcare collections', 'clock', 'warn') +
    card('Failed', fail, fail ? 'Needs attention' : 'No errors', 'alert', fail ? 'err' : 'neutral');
  $('#indexedLabel').textContent = `Searching ${idx} authorized document${idx === 1 ? '' : 's'}`;
}

/* ─── Tables ─── */
const skeletonRows = n => Array.from({ length: n }, () => `<div class="sk-row"><div class="skeleton" style="width:38px;height:44px"></div><div style="flex:1;display:grid;gap:8px"><div class="skeleton" style="height:12px;width:45%"></div><div class="skeleton" style="height:10px;width:25%"></div></div><div class="skeleton" style="height:22px;width:80px;border-radius:99px"></div></div>`).join('');
function rowHTML(d) {
  return `<div class="row" role="row" tabindex="0" data-id="${esc(d.id)}" aria-label="${esc(d.title)}, ${d.status}">
    <div class="cell-name">${tile(d.name)}<div class="t"><strong title="${esc(d.title)}">${esc(d.title)}</strong><small>${esc(d.name)} · ${d.referenceId ? `<span class="mono">${esc(d.referenceId)}</span> · ` : ''}${esc(ago(d.uploadedAt))}</small></div></div>
    <div class="cell-muted col-domain">${esc(DOMAIN_LABELS[d.domain] || d.domain)}</div>
    <div class="cell-muted col-dept">${esc(d.department)}</div>
    <div class="col-life"><span class="badge ${esc(d.lifecycle)}">${esc(d.lifecycle.replace('_', ' '))}</span></div>
    <div>${badge(d.status)}</div>
    <div class="cell-actions">
      <button class="btn btn-ghost btn-icon" data-act="view" aria-label="View ${esc(d.name)}" title="View">${ic('eye')}</button>
      <button class="btn btn-ghost btn-icon" data-act="download" aria-label="Download ${esc(d.name)}" title="Download">${ic('download')}</button>
    </div></div>`;
}
const headHTML = `<div class="thead" role="row"><div>Document</div><div class="col-domain">Domain</div><div class="col-dept">Department</div><div class="col-life">Lifecycle</div><div>Status</div><div></div></div>`;
const emptyLibrary = () => `<div class="empty" style="border:0"><div class="ic">${ic('file', 22)}</div><h3>No authorized documents yet</h3><p>Upload a healthcare sample document or switch your active role in the header.</p><button class="btn btn-primary" data-goto-upload>Upload a document</button></div>`;

function renderTables() {
  const recent = $('#recentTable'), full = $('#fullTable');
  if (state.loading) { recent.innerHTML = full.innerHTML = skeletonRows(4); return; }
  const sorted = [...state.docs].sort((a, b) => new Date(b.uploadedAt) - new Date(a.uploadedAt));
  recent.innerHTML = sorted.length ? headHTML + sorted.slice(0, 5).map(rowHTML).join('') : emptyLibrary();
  let list = [...state.docs];
  if (state.tDomain !== 'all') list = list.filter(d => d.domain === state.tDomain);
  if (state.tFilter) {
    const f = state.tFilter.toLowerCase();
    list = list.filter(d => d.name.toLowerCase().includes(f) || d.title.toLowerCase().includes(f) || d.referenceId.toLowerCase().includes(f) || d.department.toLowerCase().includes(f));
  }
  const sorts = { newest: (a, b) => new Date(b.uploadedAt) - new Date(a.uploadedAt), oldest: (a, b) => new Date(a.uploadedAt) - new Date(b.uploadedAt), name: (a, b) => a.title.localeCompare(b.title), size: (a, b) => b.size - a.size };
  list.sort(sorts[state.sort]);
  $('#tableCount').textContent = `${list.length} of ${state.docs.length} authorized`;
  full.innerHTML = list.length ? headHTML + list.map(rowHTML).join('') : (state.docs.length ? `<div class="empty" style="border:0"><div class="ic">${ic('search', 22)}</div><h3>No files match your filter</h3><p>Try a different keyword or domain.</p></div>` : emptyLibrary());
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
  box.innerHTML = `<div class="results-head"><div><h2>Searching…</h2></div></div><div class="result-list">${skeletonRows(2).replace(/sk-row/g, 'sk-row card')}</div>`;
  if (scroll) box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  try {
    const res = await api.search(state.query, state.type, state.domain, state.lifecycle);
    if (seq !== searchSeq) return;
    state.results = res; renderResults(Math.round(performance.now() - t0));
  } catch (e) {
    if (seq !== searchSeq) return;
    box.innerHTML = `<div class="empty"><div class="ic">${ic('alert', 22)}</div><h3>Search is unavailable</h3><p>${esc(e.message)}.</p><button class="btn btn-dark" id="retrySearch">Try again</button></div>`;
  }
}

function renderResults(ms) {
  const box = $('#results'), terms = termsOf(state.query), res = state.results || [];
  if (!res.length) {
    box.innerHTML = `<div class="empty">
      <div class="ic">${ic('search', 22)}</div>
      <h3>No documents match “${esc(state.query)}”</h3>
      <p>No matching documents found for role <strong>${esc(ROLE_LABELS[state.role])}</strong>.</p>
      <ul><li>Check spelling or use fewer keywords (all keywords must match)</li><li>Verify your Domain / Lifecycle filters or active Role</li></ul>
      <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap"><button class="btn btn-outline" id="clearSearch">Clear search</button><a class="btn btn-dark" href="#/documents">Browse authorized documents</a></div></div>`;
    return;
  }
  box.innerHTML = `<div class="results-head">
      <div><h2>${res.length} document${res.length === 1 ? '' : 's'} matched <mark>“${esc(state.query)}”</mark></h2><p class="meta">Found in ${ms} ms · role: ${esc(ROLE_LABELS[state.role])} · case-insensitive AND match</p></div>
      <button class="btn btn-outline btn-sm" id="clearSearch">${ic('x', 14)} Clear</button></div>
    <div class="result-list">${res.map((d, i) => `
      <article class="result" data-id="${esc(d.id)}" style="animation-delay:${i * 50}ms" tabindex="0" aria-label="Open ${esc(d.title)}">
        ${tile(d.name)}
        <div style="min-width:0">
          <div class="result-title">
            <h3>${highlight(d.title, terms)}</h3>
            <span class="badge domain">${esc(DOMAIN_LABELS[d.domain] || d.domain)}</span>
            ${d.referenceId ? `<span class="badge ref">${esc(d.referenceId)}</span>` : ''}
            <span class="badge ${esc(d.lifecycle)}">${esc(d.lifecycle.replace('_', ' '))}</span>
          </div>
          <div class="result-meta">
            <span>${esc(d.department)}</span>
            <span>${esc(d.version)}</span>
            <span>${fmtSize(d.size)}</span>
            <span>Scope: ${esc(SCOPE_LABELS[d.accessScope] || d.accessScope)}</span>
          </div>
          ${d.snippet ? `<p class="snippet">${highlight(d.snippet, terms)}</p>` : ''}
          <div class="terms">
            ${d.matchedPages.length ? d.matchedPages.map(p => `<span class="page-pill">Page ${p}</span>`).join('') : ''}
            ${terms.map(t => `<span class="term"><b>✓</b> ${esc(t)}</span>`).join('')}
          </div>
        </div>
        <div class="result-actions"><button class="btn btn-outline btn-sm" data-act="view">Open ${ic('arrow', 14)}</button><button class="btn btn-ghost btn-icon" data-act="download" aria-label="Download ${esc(d.name)}">${ic('download')}</button></div>
      </article>`).join('')}</div>`;
}

/* ─── Drawer ─── */
const findDoc = id => state.docs.find(d => d.id === id) || (state.results || []).find(d => d.id === id);
function renderDrawerContent(d, loadingText = false) {
  const terms = termsOf(state.query);
  let textHtml = '<span style="opacity:.6">No extracted text available.</span>';
  if (loadingText) {
    textHtml = '<span style="opacity:.6">Loading extracted text…</span>';
  } else if (d.pages && d.pages.length) {
    textHtml = d.pages.map(p => `<span class="page-block-label">── Page ${p.page} ──</span>\n${highlight(p.text, terms)}`).join('\n\n');
  } else if (d.text) {
    textHtml = highlight(d.text.slice(0, 8000), terms) + (d.text.length > 8000 ? '\n\n… truncated preview' : '');
  }
  $('#drawer').innerHTML = `
    <div class="drawer-head">${tile(d.name)}
      <div style="flex:1;min-width:0"><h2 id="drawerTitle">${esc(d.title)}</h2><div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap">${badge(d.status)}<span class="badge ${esc(d.lifecycle)}">${esc(d.lifecycle.replace('_', ' '))}</span>${d.referenceId ? `<span class="badge ref">${esc(d.referenceId)}</span>` : ''}</div></div>
      <button class="btn btn-ghost btn-icon" id="closeDrawer" aria-label="Close details">${ic('x', 18)}</button></div>
    <div class="drawer-body">
      <dl class="meta-grid">
        <div><dt>Domain</dt><dd>${esc(DOMAIN_LABELS[d.domain] || d.domain)}</dd></div>
        <div><dt>Department</dt><dd>${esc(d.department)}</dd></div>
        <div><dt>Version</dt><dd>${esc(d.version)}</dd></div>
        <div><dt>Access Scope</dt><dd>${esc(SCOPE_LABELS[d.accessScope] || d.accessScope)}</dd></div>
        <div><dt>File &amp; Size</dt><dd>${esc(d.name)} (${fmtSize(d.size)})</dd></div>
        <div><dt>Pages</dt><dd>${d.pageCount || 1}</dd></div>
        <div class="wide"><dt>S3 object key</dt><dd class="mono" title="${esc(d.s3Key)}">${esc(d.s3Key)}</dd></div>
      </dl>
      ${d.errorMessage ? `<div style="margin-bottom:16px;padding:10px 12px;border-radius:10px;background:var(--err-bg);color:var(--err);font-size:13px">${esc(d.errorMessage)}</div>` : ''}
      <div class="text-head"><h3>Extracted text (by page)</h3><button class="btn btn-ghost btn-sm" id="copyText">${ic('copy', 14)} Copy</button></div>
      <div class="codeblock" tabindex="0" aria-label="Extracted text">${textHtml}</div>
    </div>
    <div class="drawer-foot">${state.role === 'admin' ? `<button class="btn btn-danger btn-sm" id="deleteDoc">${ic('trash', 14)} Delete</button>` : '<span></span>'}<button class="btn btn-primary btn-sm" id="dlDoc">${ic('download', 14)} Download Original</button></div>`;
}
async function openDrawer(id, trigger) {
  const d = findDoc(id); if (!d) return;
  state.openId = id; state.lastFocus = trigger || document.activeElement;
  const needsFetch = !d.text && d.status === 'indexed';
  renderDrawerContent(d, needsFetch);
  const dr = $('#drawer');
  dr.classList.add('open'); dr.setAttribute('aria-hidden', 'false'); $('#scrim').classList.add('open');
  document.body.style.overflow = 'hidden';
  setTimeout(() => $('#closeDrawer')?.focus(), 60);
  if (needsFetch) {
    try {
      const full = await api.detail(id);
      d.text = full.text;
      d.pages = full.pages;
      d.errorMessage = full.errorMessage;
      if (state.openId === id) renderDrawerContent(d, false);
    } catch (e) {
      if (state.openId === id) { toast(e.message, 'err'); closeDrawer(); }
    }
  }
}
function closeDrawer() {
  $('#drawer').classList.remove('open'); $('#drawer').setAttribute('aria-hidden', 'true'); $('#scrim').classList.remove('open');
  document.body.style.overflow = ''; state.openId = null;
  state.lastFocus?.focus?.();
}

/* ─── Audit Table ─── */
async function loadAuditLog() {
  const box = $('#auditTable');
  box.innerHTML = skeletonRows(4);
  try {
    const events = await api.audit();
    if (!events.length) {
      box.innerHTML = `<div class="empty" style="border:0"><h3>No audit events yet</h3><p>Uploads, searches, previews, downloads, and deletions will appear here.</p></div>`;
      return;
    }
    const head = `<div class="audit-head"><div>Timestamp (UTC)</div><div>Event</div><div>Role</div><div>Target</div><div>Details</div></div>`;
    const rows = events.map(ev => `<div class="audit-row">
      <div class="cell-muted mono" style="font-size:12px">${esc(ev.timestamp)}</div>
      <div><span class="badge ${ev.event_type === 'ACCESS_DENIED' ? 'failed' : 'indexed'}">${esc(ev.event_type)}</span></div>
      <div class="cell-muted">${esc(ROLE_LABELS[ev.actor_role] || ev.actor_role)}</div>
      <div class="cell-muted">${esc(ev.target_name || ev.target_id || '—')}</div>
      <div class="cell-muted">${esc(ev.details || '—')}</div>
    </div>`).join('');
    box.innerHTML = head + rows;
  } catch (e) {
    box.innerHTML = `<div class="empty" style="border:0"><div class="ic">${ic('alert', 22)}</div><h3>Access Restricted</h3><p>${esc(e.message)}</p></div>`;
  }
}

/* ─── Command palette ─── */
let pSel = 0, pItems = [];
const pLoad = debounce(async q => {
  const list = $('#paletteList'), terms = termsOf(q);
  if (!q.trim()) pItems = [...state.docs].slice(0, 6);
  else { try { pItems = await api.search(q, 'all', 'all', 'all'); } catch { pItems = []; } if ($('#paletteInput').value !== q) return; }
  pSel = 0;
  if (!pItems.length) { list.innerHTML = `<li class="palette-empty">No authorized documents match “${esc(q)}”</li>`; return; }
  list.innerHTML = `<li class="palette-group" role="presentation">${q.trim() ? 'Matching documents' : 'Recent authorized documents'}</li>` +
    pItems.map((d, i) => `<li class="p-item" role="option" id="po${i}" data-i="${i}" aria-selected="${i === 0}">${tile(d.name)}<div class="t"><strong>${highlight(d.title, terms)}</strong><small>${d.snippet ? highlight(d.snippet, terms) : esc(DOMAIN_LABELS[d.domain] + ' · ' + ago(d.uploadedAt))}</small></div><span class="kbd">↵</span></li>`).join('');
}, 120);
function openPalette() { $('#paletteWrap').classList.add('open'); state.lastFocus = document.activeElement; const i = $('#paletteInput'); i.value = ''; i.focus(); pLoad(''); document.body.style.overflow = 'hidden'; }
function closePalette() { $('#paletteWrap').classList.remove('open'); document.body.style.overflow = $('#drawer').classList.contains('open') ? 'hidden' : ''; state.lastFocus?.focus?.(); }
function pMove(d) { if (!pItems.length) return; pSel = (pSel + d + pItems.length) % pItems.length; $$('.p-item').forEach((el, i) => el.setAttribute('aria-selected', i === pSel)); $(`#po${pSel}`)?.scrollIntoView({ block: 'nearest' }); }
function pOpen(i = pSel) { const d = pItems[i]; if (!d) return; $('#paletteWrap').classList.remove('open'); document.body.style.overflow = ''; if (!findDoc(d.id)) state.docs.push(d); openDrawer(d.id, $('#openPalette')); }

/* ─── Upload ─── */
let uid = 0;
function queueItem(file) {
  const id = ++uid, li = document.createElement('li');
  li.className = 'q-item'; li.id = 'q' + id;
  li.innerHTML = `${tile(file.name)}<div style="min-width:0"><div class="q-name">${esc(file.name)}</div><div class="q-meta"><span>${fmtSize(file.size)}</span><span class="q-state">Waiting…</span><span class="q-steps" aria-hidden="true"><i></i><i></i><i></i></span></div><div class="q-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><i></i></div></div><button class="btn btn-ghost btn-icon" aria-label="Dismiss" data-dismiss>${ic('x', 16)}</button>`;
  $('#queue').prepend(li); return li;
}
function setStage(li, stage, pct, text) {
  const steps = $$('.q-steps i', li), n = { upload: 0, extract: 1, index: 2, done: 3 }[stage];
  steps.forEach((s, i) => { s.className = i < n ? 'on' : i === n ? 'now' : ''; });
  if (pct != null) { $('.q-bar > i', li).style.width = pct + '%'; }
  $('.q-state', li).textContent = text;
}
async function handleFiles(files) {
  const meta = {
    domain: $('#metaDomain').value,
    reference_id: $('#metaRefId').value.trim(),
    department: $('#metaDept').value.trim() || 'General Operations',
    title: $('#metaTitle').value.trim(),
    version: $('#metaVersion').value.trim() || 'v1.0',
    lifecycle: $('#metaLifecycle').value,
    access_scope: $('#metaScope').value
  };
  for (const file of files) {
    const li = queueItem(file), ext = extOf(file.name);
    const fail = msg => { li.classList.add('fail'); setStage(li, 'upload', 100, msg); $('.q-state', li).style.color = 'var(--err)'; toast(`${file.name}: ${msg}`, 'err'); };
    if (!CONFIG.allowed.includes(ext)) { fail('Only PDF and TXT files are supported'); continue; }
    if (file.size > CONFIG.maxBytes) { fail('Larger than the 5 MB limit'); continue; }
    if (file.size === 0) { fail('This file is empty'); continue; }
    if (meta.domain === 'patient_records' && !meta.reference_id) { fail('Enter a synthetic Patient/Encounter ID (e.g. DEMO-P001)'); continue; }
    setStage(li, 'upload', 0, 'Uploading to S3…');
    try {
      const doc = await api.upload(file, meta, (p, stage) => {
        if (stage === 'upload') setStage(li, 'upload', p * 0.6, `Uploading to S3… ${Math.round(p)}%`);
        else if (stage === 'extract') setStage(li, 'extract', 70, 'Extracting pages…');
        else setStage(li, 'index', 90, 'Indexing in DynamoDB…');
      });
      li.classList.add('done'); setStage(li, 'done', 100, `Indexed (${doc.pageCount} page${doc.pageCount === 1 ? '' : 's'})`);
      $('.q-state', li).style.color = 'var(--ok)';
      toast(`${file.name} indexed in ${DOMAIN_LABELS[meta.domain]}`);
      state.docs = await api.list().catch(() => [doc, ...state.docs]);
      renderStats(); renderTables();
      if (state.query) runSearch(state.query);
    } catch (e) {
      fail(e.message || 'Upload failed');
      state.docs = await api.list().catch(() => state.docs);
      renderStats(); renderTables();
    }
  }
}

/* ─── Routing & Boot ─── */
function route() {
  const page = location.hash.startsWith('#/audit') ? 'audit' : location.hash.startsWith('#/documents') ? 'documents' : 'home';
  $$('[data-page]').forEach(p => p.classList.toggle('active', p.dataset.page === page));
  $$('[data-route]').forEach(a => a.removeAttribute('aria-current'));
  $$('[data-route]').forEach(a => { if (a.dataset.route === page) a.setAttribute('aria-current', 'page'); });
  if (page === 'audit') loadAuditLog();
  window.scrollTo({ top: 0 });
}

async function refreshAll() {
  state.loading = true; renderStats(); renderTables();
  try {
    state.docs = await api.list();
  } catch (e) { toast(e.message, 'err'); }
  state.loading = false; renderStats(); renderTables();
  if (state.query) runSearch(state.query);
  if (location.hash.startsWith('#/audit')) loadAuditLog();
}

function openSignInModal() {
  $('#loginErr').hidden = true;
  $('#authGate').hidden = false;
  setTimeout(() => $('#loginUser')?.focus(), 40);
}
function closeSignInModal() {
  $('#authGate').hidden = true;
}

function applyAuthState(user) {
  state.user = user;
  state.role = user ? user.role : 'user';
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
    const isAdmin = user.role === 'admin';
    const canUpload = user.role === 'admin' || user.role === 'clinician';
    $('#navAuditItem').hidden = !isAdmin;
    $('#navUpload').hidden = !canUpload;
    $('#uploadSection').hidden = !canUpload;
    $('#userBadge').textContent = `${user.display_name} · ${user.role.toUpperCase()}`;
    $('#userBadge').className = `role-badge ${user.role}`;
    $('#activeRoleLabel').textContent = ROLE_LABELS[user.role] || user.role;
    if (!isAdmin && location.hash.startsWith('#/audit')) location.hash = '#/';
    route();
    refreshAll();
  } else {
    state.docs = [];
    state.results = null;
  }
}

$('#openSignInBtn').addEventListener('click', openSignInModal);
$('#heroSignInBtn').addEventListener('click', openSignInModal);
$('#closeSignInBtn').addEventListener('click', closeSignInModal);
$('#authGate').addEventListener('mousedown', e => { if (e.target.id === 'authGate') closeSignInModal(); });

function handleUnauthorized() {
  applyAuthState(null);
}

const isMac = /Mac|iPhone|iPad/.test(navigator.platform);
$('#modKey').textContent = isMac ? '⌘' : 'Ctrl';

$$('[data-demo-user]').forEach(btn => btn.addEventListener('click', () => {
  $('#loginUser').value = btn.dataset.demoUser;
  $('#loginPass').value = btn.dataset.demoPass;
  $('#loginForm').requestSubmit();
}));

$('#loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  const errEl = $('#loginErr');
  errEl.hidden = true;
  $('#loginBtn').disabled = true;
  try {
    const user = await api.login($('#loginUser').value, $('#loginPass').value);
    toast(`Signed in as ${user.display_name}`);
    applyAuthState(user);
  } catch (err) {
    errEl.textContent = err.message;
    errEl.hidden = false;
  } finally {
    $('#loginBtn').disabled = false;
  }
});

$('#logoutBtn').addEventListener('click', async () => {
  await api.logout();
  toast('Signed out');
  applyAuthState(null);
});

$('#metaDomain').addEventListener('change', e => {
  const isPat = e.target.value === 'patient_records';
  $('#metaRefLabel').textContent = isPat ? 'Synthetic Patient / Encounter ID (required)' : 'Reference ID (optional)';
  if (isPat) $('#metaScope').value = 'clinical_restricted';
  else if (e.target.value === 'biomedical_facilities') $('#metaScope').value = 'biomedical_ops';
  else if (e.target.value === 'billing_claims') $('#metaScope').value = 'finance_claims';
  else if (e.target.value === 'compliance_quality') $('#metaScope').value = 'quality_compliance';
  else if (e.target.value === 'research_education') $('#metaScope').value = 'public';
  else $('#metaScope').value = 'internal_staff';
});

$('#searchForm').addEventListener('submit', e => { e.preventDefault(); runSearch($('#q').value, { scroll: true, record: true }); });
const liveSearch = debounce(v => { if (v.trim().length >= 3 || !v.trim()) runSearch(v); }, 420);
$('#q').addEventListener('input', e => liveSearch(e.target.value));
$$('[data-type]').forEach(b => b.addEventListener('click', () => { state.type = b.dataset.type; $$('[data-type]').forEach(x => x.setAttribute('aria-pressed', x === b)); if (state.query) runSearch(state.query); }));
$('#searchDomain').addEventListener('change', e => { state.domain = e.target.value; if (state.query) runSearch(state.query); });
$('#searchLifecycle').addEventListener('change', e => { state.lifecycle = e.target.value; if (state.query) runSearch(state.query); });
$('#tryRow').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; $('#q').value = b.textContent; runSearch(b.textContent, { scroll: true, record: true }); });
renderSuggestions();

$('#results').addEventListener('click', e => {
  if (e.target.closest('#clearSearch')) { $('#q').value = ''; runSearch(''); $('#q').focus(); return; }
  if (e.target.closest('#retrySearch')) { runSearch(state.query); return; }
  const card = e.target.closest('.result'); if (!card) return;
  const d = findDoc(card.dataset.id);
  if (e.target.closest('[data-act="download"]')) { api.download(d); return; }
  openDrawer(card.dataset.id, card);
});
['#recentTable', '#fullTable'].forEach(s => $(s).addEventListener('click', e => {
  if (e.target.closest('[data-goto-upload]')) { location.hash = '#/'; setTimeout(() => $('#uploadSection').scrollIntoView({ behavior: 'smooth' }), 60); return; }
  const row = e.target.closest('.row'); if (!row) return;
  const d = findDoc(row.dataset.id);
  if (e.target.closest('[data-act="download"]')) { api.download(d); return; }
  openDrawer(row.dataset.id, row);
}));
$('#tableFilter').addEventListener('input', e => { state.tFilter = e.target.value; renderTables(); });
$('#tableDomain').addEventListener('change', e => { state.tDomain = e.target.value; renderTables(); });
$('#sortSel').addEventListener('change', e => { state.sort = e.target.value; renderTables(); });
$('#refreshAudit').addEventListener('click', loadAuditLog);

$('#scrim').addEventListener('click', closeDrawer);
$('#drawer').addEventListener('click', async e => {
  const d = findDoc(state.openId);
  if (e.target.closest('#closeDrawer')) return closeDrawer();
  if (e.target.closest('#dlDoc')) return api.download(d);
  if (e.target.closest('#copyText')) { try { await navigator.clipboard.writeText(d.text || ''); toast('Extracted text copied'); } catch { toast('Could not copy', 'err'); } return; }
  const del = e.target.closest('#deleteDoc');
  if (del) {
    if (!del.classList.contains('armed')) { del.classList.add('armed'); del.innerHTML = 'Click again to confirm'; setTimeout(() => { if (del.isConnected) { del.classList.remove('armed'); del.innerHTML = `${ic('trash', 14)} Delete`; } }, 3000); return; }
    try { await api.remove(d); state.docs = state.docs.filter(x => x.id !== d.id); if (state.results) state.results = state.results.filter(x => x.id !== d.id); state.lastFocus = null; closeDrawer(); renderStats(); renderTables(); if (state.query) renderResults(0); toast(`${d.name} deleted`); }
    catch (err) { toast(err.message, 'err'); }
  }
});

const dz = $('#dropzone'), fi = $('#fileInput');
const pick = () => fi.click();
$('#browseBtn').addEventListener('click', e => { e.stopPropagation(); pick(); });
$('#navUpload').addEventListener('click', () => { if (!location.hash || location.hash === '#/') {} else location.hash = '#/'; setTimeout(() => { $('#uploadSection').scrollIntoView({ behavior: 'smooth', block: 'center' }); }, 80); });
dz.addEventListener('click', pick);
dz.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
fi.addEventListener('change', () => { handleFiles([...fi.files]); fi.value = ''; });
['dragenter', 'dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('is-over'); }));
['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); if (ev === 'dragleave' && dz.contains(e.relatedTarget)) return; dz.classList.remove('is-over'); }));
dz.addEventListener('drop', e => handleFiles([...e.dataTransfer.files]));
window.addEventListener('dragover', e => e.preventDefault()); window.addEventListener('drop', e => e.preventDefault());
$('#queue').addEventListener('click', e => { const b = e.target.closest('[data-dismiss]'); if (b) b.closest('.q-item').remove(); });

$('#openPalette').addEventListener('click', openPalette);
$('#paletteWrap').addEventListener('mousedown', e => { if (e.target.id === 'paletteWrap') closePalette(); });
$('#paletteInput').addEventListener('input', e => pLoad(e.target.value));
$('#paletteList').addEventListener('click', e => { const i = e.target.closest('.p-item'); if (i) pOpen(+i.dataset.i); });
document.addEventListener('keydown', e => {
  const inField = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName);
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); $('#paletteWrap').classList.contains('open') ? closePalette() : openPalette(); return; }
  if (e.key === '/' && !inField && !e.metaKey && !e.ctrlKey) { e.preventDefault(); $('#q').focus(); return; }
  const palOpen = $('#paletteWrap').classList.contains('open');
  if (e.key === 'Escape') { if (palOpen) closePalette(); else if (state.openId) closeDrawer(); return; }
  if (palOpen) {
    if (e.key === 'ArrowDown') { e.preventDefault(); pMove(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); pMove(-1); }
    else if (e.key === 'Enter') { e.preventDefault(); pOpen(); }
  }
});
window.addEventListener('hashchange', route);
api.me().then(res => applyAuthState(res.authenticated ? res.user : null)).catch(() => applyAuthState(null));
})();
