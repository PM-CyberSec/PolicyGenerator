/* PolicyForge — frontend application
 * ---------------------------------------------------------------------------
 * Vanilla JS, no external dependencies. All user/LLM-controlled strings pass
 * through esc() before entering innerHTML. Dynamic actions use event
 * delegation via [data-action]; legacy global functions are still exposed for
 * compatibility.
 */
(function () {
    'use strict';

    const API = '';

    // ---------------------------------------------------------------------
    // Constants & module state
    // ---------------------------------------------------------------------
    const PERM_LETTERS = { read: 'R', write: 'W', modify: 'M', delete: 'D', approve: 'A' };
    const PERM_NAMES = {
        read: 'Read', write: 'Write', modify: 'Modify', delete: 'Delete', approve: 'Approve',
    };
    const SAMPLE_META = {
        'nilecart_ecommerce.json': { title: 'NileCart E-Commerce', desc: 'Online electronics retailer · JSON' },
        'nilecare_clinics.csv': { title: 'NileCare Clinics', desc: 'Multi-clinic healthcare group · CSV' },
        'nilecare_hospital.json': { title: 'Nile Care', desc: 'Private hospital network with telemedicine · JSON' },
    };
    const FALLBACK_SAMPLES = [
        { name: 'nilecart_ecommerce.json', type: 'json' },
        { name: 'nilecare_clinics.csv', type: 'csv' },
        { name: 'nilecare_hospital.json', type: 'json' },
    ];
    const SAMPLE_ORDER = ['nilecart_ecommerce.json', 'nilecare_clinics.csv', 'nilecare_hospital.json'];

    let STATE = {};
    let META = {};
    let SAMPLES = null;
    let SCENARIO_RESULT = null;
    let SCENARIO_DRAFT = '';
    let selectedFiles = [];
    let accessMatrix = null;
    let renderSeq = 0;
    let stateErrorShown = false;

    // ---------------------------------------------------------------------
    // API helper
    // ---------------------------------------------------------------------
    function errorDetail(body) {
        if (!body) return '';
        if (typeof body === 'string') return body;
        const d = body.detail || body.message;
        if (typeof d === 'string') return d;
        if (Array.isArray(d)) {
            return d.map(x => (x && (x.msg || x.message)) || JSON.stringify(x)).join('; ');
        }
        if (d && typeof d === 'object') return d.msg || d.message || JSON.stringify(d);
        return '';
    }

    async function api(path, opts) {
        let res;
        try {
            res = await fetch(API + path, opts);
        } catch (e) {
            throw new Error('Network error — is the server running? (' + e.message + ')');
        }
        const ct = (res.headers.get('content-type') || '').toLowerCase();
        const text = await res.text();
        let body = null;
        if (text) {
            try { body = JSON.parse(text); }
            catch (e) {
                if (ct.includes('application/json')) {
                    throw new Error(`Invalid JSON from server (${res.status})`);
                }
                body = text;
            }
        }
        if (!res.ok) {
            const detail = errorDetail(body);
            throw new Error(detail || res.statusText || `HTTP ${res.status}`);
        }
        return body;
    }

    // ---------------------------------------------------------------------
    // Formatting & safety helpers
    // ---------------------------------------------------------------------
    function esc(v) {
        if (v === null || v === undefined) return '';
        if (typeof v === 'object') {
            try { v = JSON.stringify(v); } catch (e) { v = String(v); }
        }
        return String(v).replace(/[&<>"']/g, c => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        }[c]));
    }

    function icon(name, cls) {
        return `<svg class="icon${cls ? ' ' + cls : ''}" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${esc(name)}"></use></svg>`;
    }

    function bandClass(band) {
        return String(band || 'neutral').toLowerCase().replace(/[^a-z]+/g, '') || 'neutral';
    }

    function badge(text, cls) {
        const t = (text === null || text === undefined || text === '') ? 'N/A' : String(text);
        const auto = t.toLowerCase().replace(/[^a-z]+/g, '-').replace(/^-|-$/g, '');
        return `<span class="badge badge-${esc(cls || auto)}">${esc(t)}</span>`;
    }

    function money(v) {
        if (v === null || v === undefined || v === '' || !Number.isFinite(Number(v))) return 'N/A';
        const n = Number(v);
        const fractionDigits = Math.abs(n) >= 1000 || Number.isInteger(n) ? 0 : 2;
        return 'EGP ' + n.toLocaleString('en-US', { maximumFractionDigits: fractionDigits });
    }

    function numberText(v, digits) {
        if (v === null || v === undefined || v === '' || !Number.isFinite(Number(v))) return 'N/A';
        return Number(v).toLocaleString('en-US', {
            maximumFractionDigits: digits === undefined ? 1 : digits,
        });
    }

    function formatBytes(bytes) {
        const n = Number(bytes);
        if (!Number.isFinite(n) || n <= 0) return '';
        if (n < 1024) return `${n} B`;
        if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
        return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    }

    function formatDate(iso) {
        if (!iso) return '';
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return String(iso);
        return d.toLocaleString(undefined, {
            year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
        });
    }

    function providerLabel(p) {
        if (!p) return 'Offline heuristic';
        const names = { gemini: 'Gemini', openai: 'OpenAI', local: 'Offline heuristic', none: 'Disabled' };
        const base = names[p.name] || p.name || 'AI';
        if (p.supports_llm) return p.model ? `${base} · ${p.model}` : base;
        return p.name === 'none' ? 'Disabled' : 'Offline heuristic';
    }

    function setBusy(btn, busy) {
        if (!btn || !btn.classList) return;
        btn.classList.toggle('is-loading', !!busy);
        if ('disabled' in btn) btn.disabled = !!busy;
    }

    // ---------------------------------------------------------------------
    // Toasts & theme
    // ---------------------------------------------------------------------
    function showToast(msg, type, title) {
        const stack = document.getElementById('toasts');
        if (!stack) return;
        const kind = type || 'info';
        const iconName = kind === 'success' ? 'check'
            : kind === 'error' ? 'x'
                : kind === 'warning' ? 'alert' : 'info';
        const el = document.createElement('div');
        el.className = `toast ${kind}`;
        el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
        el.innerHTML =
            `<span class="toast-icon">${icon(iconName)}</span>` +
            `<div class="toast-body">${title ? `<div class="toast-title">${esc(title)}</div>` : ''}` +
            `<div class="toast-msg">${esc(msg)}</div></div>` +
            `<button type="button" class="toast-close" aria-label="Dismiss notification">${icon('x', 'icon-sm')}</button>`;
        const close = () => {
            if (!el.isConnected) return;
            el.classList.add('leaving');
            setTimeout(() => el.remove(), 190);
        };
        el.querySelector('.toast-close').addEventListener('click', close);
        stack.appendChild(el);
        while (stack.children.length > 4) stack.firstElementChild.remove();
        setTimeout(close, kind === 'error' ? 7000 : 4500);
    }
    window.toast = function (msg) { showToast(msg, 'info'); };

    function currentTheme() {
        return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
    }

    function applyTheme(theme) {
        const next = theme === 'light' ? 'light' : 'dark';
        document.documentElement.dataset.theme = next;
        try { localStorage.setItem('pf-theme', next); } catch (e) { /* ignore */ }
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.setAttribute('content', next === 'light' ? '#f4f7f5' : '#070d0b');
        const btn = document.querySelector('[data-action="toggle-theme"]');
        if (btn) {
            const label = next === 'light' ? 'Switch to dark theme' : 'Switch to light theme';
            btn.setAttribute('aria-label', label);
            btn.title = label;
        }
    }

    function toggleTheme() {
        applyTheme(currentTheme() === 'light' ? 'dark' : 'light');
    }

    // ---------------------------------------------------------------------
    // Shell, state & router
    // ---------------------------------------------------------------------
    async function refresh() {
        try {
            STATE = await api('/api/state');
            if (!STATE || typeof STATE !== 'object') STATE = {};
        } catch (e) {
            STATE = {};
            if (!stateErrorShown) {
                stateErrorShown = true;
                showToast(e.message, 'error', 'Could not load pipeline state');
            }
        }
    }

    function stageStatus() {
        const hasSchema = !!(STATE.schema && typeof STATE.schema === 'object');
        const reviewed = !!STATE.schema_reviewed;
        const mark = (obj) => (obj ? 'done' : 'todo');
        return {
            upload: reviewed ? 'done' : (hasSchema ? 'pending' : 'todo'),
            risk: mark(STATE.risk),
            compliance: mark(STATE.compliance),
            policy: mark(STATE.policy),
            access: mark(STATE.access),
        };
    }

    function stageDone() {
        const s = stageStatus();
        return {
            upload: s.upload === 'done',
            risk: s.risk === 'done',
            compliance: s.compliance === 'done',
            policy: s.policy === 'done',
            access: s.access === 'done',
        };
    }

    function orgInfo() {
        return (STATE.schema && STATE.schema.organization) || {};
    }

    function updateOrgChip() {
        const chip = document.getElementById('org-chip');
        const nameEl = document.getElementById('org-chip-name');
        if (!chip || !nameEl) return;
        const org = orgInfo();
        if (org.name) {
            nameEl.textContent = org.name;
            chip.hidden = false;
            chip.title = `${org.name}${org.sector ? ' · ' + org.sector : ''}`;
        } else {
            chip.hidden = true;
        }
    }

    function updateAiChips() {
        const ai = (META && META.ai) || {};
        const scen = ai.scenario || {};
        const clean = ai.cleaning || {};
        const online = !!scen.supports_llm;
        const label = online ? providerLabel(scen) : 'Offline heuristic';
        const title =
            `Scenario intake: ${providerLabel(scen)}\n` +
            `Data cleaning: ${providerLabel(clean)}\n` +
            'Risk, financial and compliance math is always deterministic Python.';
        ['ai-status', 'ai-status-top'].forEach(id => {
            const el = document.getElementById(id);
            if (!el) return;
            el.classList.toggle('online', online);
            el.classList.toggle('offline', !online);
            const text = el.querySelector('.ai-chip-text');
            if (text) text.textContent = (id === 'ai-status-top' ? 'AI · ' : '') + label;
            el.title = title;
        });
    }

    function closeSidebar() {
        const sidebar = document.getElementById('sidebar');
        if (sidebar) sidebar.classList.remove('open');
    }

    function updateShell(routeName) {
        document.querySelectorAll('.nav-item').forEach(n => {
            const active = n.dataset.route === routeName;
            n.classList.toggle('active', active);
            if (active) n.setAttribute('aria-current', 'page');
            else n.removeAttribute('aria-current');
        });
        const def = ROUTES[routeName] || ROUTES.overview;
        const titleEl = document.getElementById('page-title');
        const eyebrowEl = document.getElementById('page-eyebrow');
        if (titleEl) titleEl.textContent = def.title;
        if (eyebrowEl) eyebrowEl.textContent = def.eyebrow;

        const statuses = stageStatus();
        document.querySelectorAll('.nav-item[data-stage]').forEach(n => {
            const stage = statuses[n.dataset.stage];
            const dot = n.querySelector('.nav-status');
            if (!dot) return;
            dot.classList.toggle('done', stage === 'done');
            dot.classList.toggle('pending', stage === 'pending');
            dot.title = stage === 'done' ? 'Completed'
                : stage === 'pending' ? 'In progress' : 'Not started';
        });
        updateOrgChip();
        updateAiChips();
    }

    function currentRoute() {
        const raw = (location.hash || '#/overview').replace(/^#\/?/, '').split(/[?#]/)[0];
        return ROUTES[raw] ? raw : 'overview';
    }

    function go(routeName) {
        const target = '#/' + (routeName || 'overview');
        if (location.hash === target) route();
        else location.hash = target;
    }
    window.go = go;

    function skeletonHtml() {
        return '<div class="loading-block">' +
            '<div class="skeleton skeleton-title"></div>' +
            '<div class="skeleton skeleton-card"></div>' +
            '<div class="skeleton skeleton-card"></div>' +
            '</div>';
    }

    function errorCard(title, detail) {
        return `<div class="card"><div class="empty-state">
            <div class="empty-icon">${icon('alert')}</div>
            <div class="empty-title">${esc(title)}</div>
            <div class="empty-text">${esc(detail || '')}</div>
            <div class="empty-actions"><button type="button" class="btn btn-secondary" data-action="refresh">${icon('refresh')} Try again</button></div>
        </div></div>`;
    }

    function ctaCard(opts) {
        return `<div class="card"><div class="empty-state">
            <div class="empty-icon">${icon(opts.iconName || 'info')}</div>
            <div class="empty-title">${esc(opts.title)}</div>
            <div class="empty-text">${esc(opts.text || '')}</div>
            <div class="empty-actions">
                <a class="btn" href="#/${esc(opts.actionRoute || 'overview')}">${icon('arrow-right')} ${esc(opts.actionLabel || 'Continue')}</a>
                ${opts.extra || ''}
            </div>
        </div></div>`;
    }

    async function route() {
        const name = currentRoute();
        const seq = ++renderSeq;
        updateShell(name);
        const content = document.getElementById('page-content');
        if (!content) return;
        content.innerHTML = skeletonHtml();
        await refresh();
        if (seq !== renderSeq) return;
        updateShell(name);
        try {
            const html = await ROUTES[name].render();
            if (seq !== renderSeq) return;
            content.innerHTML = html;
            afterRender(name);
        } catch (e) {
            if (seq !== renderSeq) return;
            content.innerHTML = errorCard('Could not render this page', e.message);
            showToast(e.message, 'error', 'Page error');
        }
        closeSidebar();
    }

    function afterRender(name) {
        if (name === 'upload') setupUploadBindings();
        if (name === 'risk') setupRiskFilters();
        if (name === 'compliance') setupComplianceFilter();
        if (name === 'policy') setupPolicyFilter();
        if (name === 'scenario') setupScenarioBindings();
    }

    const ROUTES = {
        overview: { title: 'Pipeline Overview', eyebrow: 'Workspace', render: renderOverview },
        scenario: { title: 'AI Scenario Intake', eyebrow: 'AI Intake', render: renderScenario },
        upload: { title: 'Data Upload & AI Cleaning', eyebrow: 'Stage 1', render: renderUpload },
        risk: { title: 'Risk & Probability Engine', eyebrow: 'Stage 2', render: renderRisk },
        compliance: { title: 'Compliance Mapping', eyebrow: 'Stage 3', render: renderCompliance },
        policy: { title: 'Policy Pack Generator', eyebrow: 'Stage 4', render: renderPolicy },
        access: { title: 'Access Tests, Incident & Export', eyebrow: 'Stage 5', render: renderAccess },
    };

    // ---------------------------------------------------------------------
    // Samples
    // ---------------------------------------------------------------------
    async function loadSamples() {
        try {
            const data = await api('/api/samples');
            SAMPLES = Array.isArray(data) && data.length ? data : FALLBACK_SAMPLES.slice();
            SAMPLES.sort((a, b) => {
                const ia = SAMPLE_ORDER.indexOf(a.name);
                const ib = SAMPLE_ORDER.indexOf(b.name);
                return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || String(a.name).localeCompare(String(b.name));
            });
        } catch (e) {
            SAMPLES = FALLBACK_SAMPLES.slice();
        }
        return SAMPLES;
    }

    function sampleCardHtml(s) {
        const meta = SAMPLE_META[s.name] || {
            title: String(s.name || 'Sample').replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' '),
            desc: `${(s.type || 'sample').toUpperCase()} organization data`,
        };
        const ext = String(s.type || s.name.split('.').pop() || '').toLowerCase();
        const size = formatBytes(s.size);
        return `<button type="button" class="sample-card" data-action="load-sample" data-sample="${esc(s.name)}">
            <span class="sample-icon">${icon(ext === 'csv' ? 'database' : 'file-text')}</span>
            <span class="sample-text">
                <span class="sample-name">${esc(meta.title)}</span>
                <span class="sample-desc">${esc(meta.desc)}${size ? ' · ' + esc(size) : ''}</span>
            </span>
        </button>`;
    }

    function samplesGridHtml() {
        const list = SAMPLES && SAMPLES.length ? SAMPLES : FALLBACK_SAMPLES;
        return `<div class="sample-grid">${list.map(sampleCardHtml).join('')}</div>`;
    }

    // ---------------------------------------------------------------------
    // Overview
    // ---------------------------------------------------------------------
    function aiStatusCardsHtml() {
        const ai = (META && META.ai) || {};
        const scen = ai.scenario || {};
        const clean = ai.cleaning || {};
        const scenLlm = !!scen.supports_llm;
        const cleanLlm = !!clean.supports_llm;
        return `<div class="grid-2">
            <div class="callout ${scenLlm ? 'info' : ''}">
                ${icon('wand')}
                <div><b>Scenario intake:</b> ${esc(providerLabel(scen))}. ${scenLlm
                    ? 'Your description is sent to the configured LLM and validated locally.'
                    : 'No LLM key is configured, so the deterministic extractor is used.'}</div>
            </div>
            <div class="callout ${cleanLlm ? 'info' : ''}">
                ${icon('file-text')}
                <div><b>Data cleaning:</b> ${esc(providerLabel(clean))}. ${cleanLlm
                    ? 'Uploaded files are sent to the configured LLM and normalised locally.'
                    : 'Uploaded files are parsed by the offline deterministic cleaner.'}</div>
            </div>
        </div>
        <p class="hint mt-12">AI only proposes and structures inputs. Risk scores, probabilities, financials and compliance mappings are always computed deterministically in Python.</p>`;
    }

    function riskDistributionHtml(risk) {
        const dist = (risk && risk.distribution) || {};
        const order = ['Critical', 'High', 'Moderate', 'Low'];
        const total = order.reduce((sum, k) => sum + (Number(dist[k]) || 0), 0);
        const rows = order.map(k => {
            const n = Number(dist[k]) || 0;
            const width = total ? Math.round((n / total) * 100) : 0;
            const cls = bandClass(k);
            return `<div class="meter-row">
                <span style="min-width:74px">${badge(k, cls)}</span>
                <div class="meter ${cls}"><span style="width:${width}%"></span></div>
                <b style="min-width:18px;text-align:right">${n}</b>
            </div>`;
        }).join('');
        return `<div class="stack-sm">${rows}</div>`;
    }

    function topRisksHtml(risk) {
        const risks = [...((risk && risk.risks) || [])]
            .sort((a, b) => ((b.inherent && b.inherent.score) || 0) - ((a.inherent && a.inherent.score) || 0))
            .slice(0, 5);
        if (!risks.length) return '<p class="hint">No risks recorded.</p>';
        const rows = risks.map(r => {
            const inh = r.inherent || {};
            const res = r.residual_with_chosen || r.residual || {};
            const ale = r.financial && r.financial.annual_loss_expectancy;
            return `<tr>
                <td><div class="table-title">${esc(r.title)}</div><div class="table-sub">${esc(r.id)} · ${esc(r.asset_id)}</div></td>
                <td>${badge(`${inh.score || ''} ${inh.band || ''}`.trim(), bandClass(inh.band))}</td>
                <td>${badge(`${res.score || ''} ${res.band || ''}`.trim(), bandClass(res.band))}</td>
                <td class="num">${money(ale)}</td>
            </tr>`;
        }).join('');
        return `<div class="table-wrap"><table>
            <thead><tr><th>Risk</th><th>Inherent</th><th>Residual</th><th class="num">ALE</th></tr></thead>
            <tbody>${rows}</tbody>
        </table></div>`;
    }

    function nextStageInfo() {
        const org = orgInfo();
        if (!STATE.schema) {
            return { route: 'scenario', label: 'Describe a scenario', iconName: 'sparkles' };
        }
        if (!STATE.schema_reviewed) {
            return { route: 'upload', label: 'Review & approve schema', iconName: 'check' };
        }
        if (!STATE.risk) {
            return { route: 'risk', label: 'Run risk engine', iconName: 'play' };
        }
        if (!STATE.policy) {
            return { route: 'policy', label: 'View policy pack', iconName: 'file-text' };
        }
        if (!STATE.access) {
            return { route: 'access', label: 'Open access & export', iconName: 'key' };
        }
        return { route: 'access', label: 'Open access & export', iconName: 'download' };
    }

    function stepperHtml() {
        const st = stageStatus();
        const order = ['upload', 'risk', 'compliance', 'policy', 'access'];
        const firstOpen = order.find(k => st[k] !== 'done');
        const defs = {
            upload: { n: 1, label: 'Data & AI Cleaning', desc: 'Upload files or infer from a scenario' },
            risk: { n: 2, label: 'Risk & Probability', desc: 'Scores, ALE, simulation & budget' },
            compliance: { n: 3, label: 'Compliance Mapping', desc: 'ISO 27001 · NIST CSF 2.0 · PDPL' },
            policy: { n: 4, label: 'Policy Pack', desc: 'Tailored, reviewable policies' },
            access: { n: 5, label: 'Access, Incident & Export', desc: 'Matrix tests, quiz & downloads' },
        };
        const cards = order.map(key => {
            const d = defs[key];
            const done = st[key] === 'done';
            const active = firstOpen === key;
            const cls = `step-card${done ? ' done' : ''}${active ? ' active' : ''}`;
            const desc = key === 'upload' && st.upload === 'pending'
                ? 'Schema generated — awaiting your review'
                : d.desc;
            return `<a class="${cls}" href="#/${key}">
                <span class="step-num">${d.n}</span>
                <span class="step-label">${esc(d.label)}</span>
                <span class="step-desc">${esc(desc)}</span>
                ${done ? `<span class="step-badge" title="Completed">${icon('check')}</span>` : ''}
            </a>`;
        }).join('');
        return `<div class="stepper">${cards}</div>`;
    }

    async function renderOverview() {
        if (!SAMPLES) await loadSamples();

        if (!STATE.schema) {
            return `<div class="stack">
                <section class="hero">
                    <div class="hero-inner">
                        <span class="hero-eyebrow">${icon('sparkles', 'icon-sm')} AI-powered security policy pipeline</span>
                        <h2>Turn an organization's story into a complete security program.</h2>
                        <p>Describe a scenario in plain language or upload raw inventory files. PolicyForge structures the data, runs a deterministic risk, probability and financial engine, maps ISO 27001:2022, NIST CSF 2.0 and Egyptian PDPL, and drafts a reviewable policy pack.</p>
                        <div class="hero-actions">
                            <a class="btn btn-ai btn-lg" href="#/scenario">${icon('wand')} Describe a scenario</a>
                            <a class="btn btn-secondary btn-lg" href="#/upload">${icon('upload')} Upload data</a>
                        </div>
                        <div class="hero-meta">
                            ${badge('Deterministic risk math', 'info')}
                            ${badge('AI optional', 'neutral')}
                            ${badge('No login required', 'neutral')}
                        </div>
                    </div>
                </section>

                <div class="card">
                    <div class="card-header">
                        <div>
                            <h2 class="card-title">${icon('layers')} Start from a sample organization</h2>
                            <p class="card-subtitle">Load a worked example through the real Stage-1 cleaner and run the full pipeline.</p>
                        </div>
                    </div>
                    ${samplesGridHtml()}
                </div>

                <div class="grid-3">
                    <div class="card">
                        <div class="metric-head">${icon('wand')} 1 · Intake</div>
                        <h3>Scenario or files</h3>
                        <p class="hint">Describe your organization and let AI intuit assets, roles, data flows and risk inputs. No key? A deterministic keyword extractor takes over. You can also upload JSON, CSV, XLSX, TXT, YAML, PDF or DOCX.</p>
                        <div class="mt-8"><a class="link-btn" href="#/scenario">Open scenario intake →</a></div>
                    </div>
                    <div class="card">
                        <div class="metric-head">${icon('activity')} 2 · Engine</div>
                        <h3>Risk, probability &amp; budget</h3>
                        <p class="hint">Human review gates every stage. Risk scores, Poisson and Monte Carlo probabilities, SLE/ALE and knapsack control selection run in deterministic Python — never in an LLM.</p>
                        <div class="mt-8"><a class="link-btn" href="#/upload">Go to Stage 1 →</a></div>
                    </div>
                    <div class="card">
                        <div class="metric-head">${icon('file-text')} 3 · Outputs</div>
                        <h3>Compliance, policy &amp; assurance</h3>
                        <p class="hint">Traceable mappings to ISO 27001, NIST CSF 2.0 and Egyptian PDPL, draft policies with review status, access matrix tests, an incident exercise, a quiz and exports.</p>
                        <div class="mt-8"><a class="link-btn" href="#/risk">Preview the pipeline →</a></div>
                    </div>
                </div>

                <div class="card">
                    <div class="card-header">
                        <div>
                            <h2 class="card-title">${icon('server')} AI configuration</h2>
                            <p class="card-subtitle">Both AI features are optional and always fall back to deterministic logic.</p>
                        </div>
                    </div>
                    ${aiStatusCardsHtml()}
                </div>
            </div>`;
        }

        const org = orgInfo();
        const d = stageDone();
        const st = stageStatus();
        const risk = STATE.risk;
        const summary = (risk && risk.summary) || {};
        const sel = (risk && risk.control_selection) || {};
        const comp = STATE.compliance;
        const pol = STATE.policy;
        const acc = STATE.access;
        const next = nextStageInfo();
        const assetsCount = (STATE.schema.assets || []).length;
        const risksCount = (STATE.schema.risks || []).length;
        const rolesCount = (STATE.schema.roles || []).length;
        const flowsCount = (STATE.schema.data_flows || []).length;

        let nextAction = `<a class="btn btn-lg" href="#/${next.route}">${icon(next.iconName)} ${esc(next.label)}</a>`;
        if (STATE.schema && STATE.schema_reviewed && !risk) {
            nextAction = `<button type="button" class="btn btn-lg" data-action="run-analyze">${icon('play')} ${esc(next.label)}</button>`;
        }

        const metaBadges = [];
        if (org.sector) metaBadges.push(badge(org.sector, 'neutral'));
        if (org.country) metaBadges.push(badge(org.country, 'neutral'));
        if (org.size) metaBadges.push(badge(org.size, 'neutral'));
        if (org.budget_egp !== undefined && org.budget_egp !== null) {
            metaBadges.push(`<span class="badge badge-info">Budget ${esc(money(org.budget_egp))}</span>`);
        }
        metaBadges.push(STATE.schema_reviewed
            ? badge('Schema approved', 'approved')
            : badge('Schema awaiting review', 'pending'));

        let html = `<div class="stack">
            <section class="hero">
                <div class="hero-inner">
                    <span class="hero-eyebrow">${icon('shield', 'icon-sm')} Current organization</span>
                    <h2>${esc(org.name || 'Unnamed organization')}</h2>
                    <p>${esc(org.description || 'Review the schema, run the deterministic engine and generate the policy pack.')}</p>
                    <div class="hero-meta">${metaBadges.join('')}</div>
                    <div class="hero-actions">
                        ${nextAction}
                        <a class="btn btn-secondary btn-lg" href="#/upload">${icon('file-text')} Stage 1 schema</a>
                        <a class="btn btn-secondary btn-lg" href="#/scenario">${icon('wand')} New scenario</a>
                    </div>
                </div>
            </section>

            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('grid')} Pipeline progress</h2>
                        <p class="card-subtitle">Follow the five stages in order. Click any step to open it.</p>
                    </div>
                </div>
                ${stepperHtml()}
            </div>

            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('layers')} Asset inventory snapshot</h2>
                        <p class="card-subtitle">Structured Stage-1 schema${STATE.clean && STATE.clean.source ? ` · source: ${esc(STATE.clean.source)}` : ''}</p>
                    </div>
                    <div class="flex">
                        ${badge(`${assetsCount} assets`, 'info')}
                        ${badge(`${risksCount} risk inputs`, 'neutral')}
                    </div>
                </div>
                <div class="metrics-grid">
                    <div class="metric-card neutral">
                        <div class="metric-head">${icon('layers')} Assets</div>
                        <div class="metric-value">${assetsCount}</div>
                        <div class="metric-label">Inventory items</div>
                    </div>
                    <div class="metric-card moderate">
                        <div class="metric-head">${icon('activity')} Risks</div>
                        <div class="metric-value">${risksCount}</div>
                        <div class="metric-label">Risk register inputs</div>
                    </div>
                    <div class="metric-card neutral">
                        <div class="metric-head">${icon('users')} Roles</div>
                        <div class="metric-value">${rolesCount}</div>
                        <div class="metric-label">Defined roles</div>
                    </div>
                    <div class="metric-card neutral">
                        <div class="metric-head">${icon('server')} Data flows</div>
                        <div class="metric-value">${flowsCount}</div>
                        <div class="metric-label">Mapped flows</div>
                    </div>
                    <div class="metric-card low">
                        <div class="metric-head">${icon('shield')} Controls chosen</div>
                        <div class="metric-value">${sel.chosen_count || 0}</div>
                        <div class="metric-label">${risk ? `${money(sel.total_cost)} of ${money(sel.budget)}` : 'Budget not optimised yet'}</div>
                    </div>
                    <div class="metric-card low">
                        <div class="metric-head">${icon('badge-check')} Compliance</div>
                        <div class="metric-value">${comp ? comp.total_mappings : 0}</div>
                        <div class="metric-label">Traceable mappings</div>
                    </div>
                    <div class="metric-card low">
                        <div class="metric-head">${icon('file-text')} Policies</div>
                        <div class="metric-value">${pol ? pol.document_count : 0}</div>
                        <div class="metric-label">Generated documents</div>
                    </div>
                    <div class="metric-card ${acc && acc.tests_passed === acc.tests_total ? 'low' : 'high'}">
                        <div class="metric-head">${icon('key')} Access tests</div>
                        <div class="metric-value">${acc ? `${acc.tests_passed}/${acc.tests_total}` : '—'}</div>
                        <div class="metric-label">Assertions passed</div>
                    </div>
                </div>
            </div>`;

        if (risk && summary.risk_count) {
            html += `<div class="grid-2">
                <div class="card">
                    <div class="card-header">
                        <div>
                            <h2 class="card-title">${icon('activity')} Risk posture</h2>
                            <p class="card-subtitle">Computed by the deterministic risk, probability and financial engine.</p>
                        </div>
                        <a class="btn btn-sm btn-secondary" href="#/risk">${icon('arrow-right')} Open engine</a>
                    </div>
                    <div class="metrics-grid">
                        <div class="metric-card moderate">
                            <div class="metric-head">Inherent</div>
                            <div class="metric-value">${esc(summary.average_inherent_score)}</div>
                            <div class="metric-label">Average score / 25</div>
                        </div>
                        <div class="metric-card low">
                            <div class="metric-head">Residual</div>
                            <div class="metric-value">${esc(summary.average_residual_score)}</div>
                            <div class="metric-label">After chosen controls</div>
                        </div>
                        <div class="metric-card low">
                            <div class="metric-head">Reduction</div>
                            <div class="metric-value">${esc(summary.risk_reduction_percent)}%</div>
                            <div class="metric-label">Average risk reduction</div>
                        </div>
                        <div class="metric-card neutral">
                            <div class="metric-head">${icon('wallet')} Total ALE</div>
                            <div class="metric-value small">${esc(money(summary.total_annual_loss_expectancy))}</div>
                            <div class="metric-label">Annual loss expectancy</div>
                        </div>
                    </div>
                    <div class="card-section">
                        <div class="section-title">${icon('layers')} Inherent risk distribution</div>
                        ${riskDistributionHtml(risk)}
                    </div>
                </div>
                <div class="card">
                    <div class="card-header">
                        <div>
                            <h2 class="card-title">${icon('alert')} Top risks</h2>
                            <p class="card-subtitle">Sorted by inherent score. Residual reflects chosen controls.</p>
                        </div>
                    </div>
                    ${topRisksHtml(risk)}
                </div>
            </div>`;
        } else if (STATE.schema_reviewed) {
            html += `<div class="callout info">
                ${icon('info')}
                <div><b>Next step:</b> run the deterministic risk and probability engine to generate scores, financial exposure, compliance mappings, policies and access tests.
                <div class="mt-8"><button type="button" class="btn btn-sm" data-action="run-analyze">${icon('play')} Run full pipeline</button></div></div>
            </div>`;
        } else {
            html += `<div class="callout warning">
                ${icon('alert')}
                <div><b>Stage 1 is awaiting your review.</b> Open the Stage 1 schema, check the problems list, approve it, and the deterministic pipeline will run automatically.
                <div class="mt-8"><a class="btn btn-sm" href="#/upload">${icon('file-text')} Review schema</a></div></div>
            </div>`;
        }

        if (d.access) {
            html += `<div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('download')} Deliverables ready</h2>
                        <p class="card-subtitle">Policy pack, risk register and final report are available in several formats.</p>
                    </div>
                    <a class="btn btn-sm btn-secondary" href="#/access">${icon('external')} Open exports</a>
                </div>
                <div class="flex">
                    <a class="btn btn-secondary" href="/api/export/final_report/pdf" download>${icon('download')} Final report (PDF)</a>
                    <a class="btn btn-secondary" href="/api/export/policy_pack/docx" download>${icon('download')} Policy pack (DOCX)</a>
                    <a class="btn btn-secondary" href="/api/export/risk_register/xlsx" download>${icon('download')} Risk register (XLSX)</a>
                </div>
            </div>`;
        }

        html += '</div>';
        return html;
    }

    // ---------------------------------------------------------------------
    // Scenario intake (LLM + deterministic fallback)
    // ---------------------------------------------------------------------
    function foldHtml(opts) {
        const countBadge = (opts.count !== undefined && opts.count !== null)
            ? `<span class="badge badge-neutral">${esc(opts.count)}</span>` : '';
        const sub = opts.subtitle ? `<span class="hint">${esc(opts.subtitle)}</span>` : '';
        return `<details class="fold"${opts.open ? ' open' : ''}>
            <summary>
                ${icon(opts.iconName || 'layers')}
                <span>${esc(opts.title)}</span>
                ${countBadge}${sub}
                <span class="fold-chevron">${icon('chevron-down')}</span>
            </summary>
            <div class="fold-body">${opts.body}</div>
        </details>`;
    }

    function scenarioSourceBadge(res) {
        if (res && res.source === 'llm') {
            return `<span class="badge badge-llm">${icon('sparkles', 'icon-sm')} LLM · ${esc(res.provider || 'AI')}</span>`;
        }
        return `<span class="badge badge-neutral">${icon('server', 'icon-sm')} Offline heuristic</span>`;
    }

    function renderScenarioResult() {
        if (!SCENARIO_RESULT) {
            return `<div class="card">
                <div class="empty-state">
                    <div class="empty-icon">${icon('wand')}</div>
                    <div class="empty-title">Your inferred inventory will appear here</div>
                    <div class="empty-text">Describe the organization in plain language. PolicyForge returns an organization profile, assets, risk inputs, roles and data flows that you can review before applying.</div>
                </div>
                <div class="card-section">
                    <div class="section-title">${icon('layers')} What you'll get</div>
                    <div class="stack-sm">
                        <div class="callout">${icon('shield')}<div><b>Organization profile</b> — name, sector, country, size and a control budget in EGP.</div></div>
                        <div class="callout">${icon('database')}<div><b>Asset inventory</b> — asset type, owner, classification, value, CIA ratings and criticality.</div></div>
                        <div class="callout">${icon('activity')}<div><b>Risk inputs</b> — threat, vulnerability, likelihood/impact estimates, exposure factor and ARO. Scores are computed later by the deterministic engine.</div></div>
                        <div class="callout">${icon('users')}<div><b>Roles &amp; data flows</b> — suggested responsibilities and data movement between systems.</div></div>
                        <div class="callout">${icon('info')}<div><b>Assumptions &amp; confidence</b> — every inference is transparent and editable in Stage 1.</div></div>
                    </div>
                </div>
                <div class="callout info mt-16">${icon('info')}<div>AI proposes inputs only. Risk, probability, financial and compliance math is always deterministic Python.</div></div>
            </div>`;
        }

        const res = SCENARIO_RESULT;
        const schema = res.schema || {};
        const org = schema.organization || {};
        const assets = schema.assets || [];
        const risks = schema.risks || [];
        const roles = schema.roles || [];
        const flows = schema.data_flows || [];
        const warnings = Array.isArray(res.warnings) ? res.warnings : [];
        const problems = Array.isArray(res.problems) ? res.problems : [];
        const assumptions = Array.isArray(res.assumptions) ? res.assumptions : [];
        const confidencePct = Math.max(0, Math.min(100, Math.round((Number(res.confidence) || 0) * 100)));

        const assetsBody = assets.length ? `<div class="table-wrap"><table>
            <thead><tr><th>Asset</th><th>Type</th><th>Classification</th><th class="num">Value (EGP)</th><th>Criticality</th></tr></thead>
            <tbody>${assets.map(a => `<tr>
                <td><div class="table-title">${esc(a.name)}</div><div class="table-sub">${esc(a.id)} · ${esc(a.owner || a.department || 'Unassigned')}</div></td>
                <td>${badge(a.type, 'neutral')}</td>
                <td>${badge(a.classification, bandClass(a.classification))}</td>
                <td class="num">${esc(money(a.value_egp))}</td>
                <td>${badge(a.criticality, bandClass(a.criticality))}</td>
            </tr>`).join('')}</tbody>
        </table></div>` : '<p class="hint">No assets inferred.</p>';

        const risksBody = risks.length ? `<div class="table-wrap"><table>
            <thead><tr><th>Risk input</th><th>Asset</th><th class="center">L × I</th><th>Threat</th></tr></thead>
            <tbody>${risks.map(r => `<tr>
                <td><div class="table-title">${esc(r.title)}</div><div class="table-sub">${esc(r.id)}</div></td>
                <td>${esc(r.asset_id)}</td>
                <td class="center nowrap">${esc(r.likelihood)} × ${esc(r.impact)}</td>
                <td><div>${esc(r.threat)}</div>${r.vulnerability ? `<div class="table-sub">${esc(r.vulnerability)}</div>` : ''}</td>
            </tr>`).join('')}</tbody>
        </table></div>` : '<p class="hint">No risk inputs inferred.</p>';

        const rolesBody = roles.length ? `<div class="table-wrap"><table>
            <thead><tr><th>ID</th><th>Role</th><th>Description</th></tr></thead>
            <tbody>${roles.map(r => `<tr>
                <td class="mono">${esc(r.id)}</td>
                <td class="cell-strong">${esc(r.name)}</td>
                <td class="text-muted">${esc(r.description)}</td>
            </tr>`).join('')}</tbody>
        </table></div>` : '<p class="hint">No roles inferred.</p>';

        const flowsBody = flows.length ? `<div class="table-wrap"><table>
            <thead><tr><th>Flow</th><th>Protocol</th><th>Data elements</th></tr></thead>
            <tbody>${flows.map(f => `<tr>
                <td><div class="table-title">${esc(f.name || `${f.source} → ${f.destination}`)}</div><div class="table-sub">${esc(f.id)}</div></td>
                <td class="nowrap">${esc(f.protocol || '—')}</td>
                <td>${(f.data_elements || []).length ? `<div class="tag-list">${f.data_elements.map(d => `<span class="tag">${esc(d)}</span>`).join('')}</div>` : '—'}</td>
            </tr>`).join('')}</tbody>
        </table></div>` : '<p class="hint">No data flows inferred.</p>';

        const warningsHtml = warnings.length ? `<div class="callout warning mt-12">${icon('alert')}<div><b>Notes</b><ul class="assumptions-list mt-4">${warnings.map(w => `<li class="warn">${icon('info')}<span>${esc(w)}</span></li>`).join('')}</ul></div></div>` : '';
        const problemsHtml = problems.length ? `<div class="callout danger mt-12">${icon('alert')}<div><b>Validation issues to resolve</b><ul class="assumptions-list mt-4">${problems.map(p => `<li class="warn">${icon('alert')}<span>${esc(p)}</span></li>`).join('')}</ul></div></div>` : '';
        const assumptionsHtml = assumptions.length ? foldHtml({
            title: 'Assumptions & reasoning',
            iconName: 'info',
            count: assumptions.length,
            open: true,
            body: `<ul class="assumptions-list">${assumptions.map(a => `<li>${icon('info')}<span>${esc(a)}</span></li>`).join('')}</ul>`,
        }) : '';

        const metaBadges = [];
        if (org.sector) metaBadges.push(badge(org.sector, 'neutral'));
        if (org.country) metaBadges.push(badge(org.country, 'neutral'));
        if (org.size) metaBadges.push(badge(org.size, 'neutral'));
        if (org.budget_egp !== undefined && org.budget_egp !== null) {
            metaBadges.push(`<span class="badge badge-info">Budget ${esc(money(org.budget_egp))}</span>`);
        }

        return `<div class="card">
            <div class="card-header">
                <div>
                    <h2 class="card-title">${icon('wand')} Inferred inventory</h2>
                    <p class="card-subtitle">Review the proposal, then apply it to Stage 1.</p>
                </div>
                <div class="flex">${scenarioSourceBadge(res)}</div>
            </div>

            <div class="confidence-wrap">
                <div class="confidence-ring" style="--p:${confidencePct}" role="img" aria-label="Confidence ${confidencePct}%"><span>${confidencePct}%</span></div>
                <div>
                    <div class="confidence-label">Inference confidence</div>
                    <div class="text-muted text-sm">${esc(org.name || 'Organization')} · ${assets.length} assets · ${risks.length} risk inputs</div>
                </div>
            </div>

            ${warningsHtml}
            ${problemsHtml}

            <div class="metrics-grid mt-16">
                <div class="metric-card neutral">
                    <div class="metric-head">${icon('layers')} Assets</div>
                    <div class="metric-value">${assets.length}</div>
                    <div class="metric-label">Inventory items</div>
                </div>
                <div class="metric-card moderate">
                    <div class="metric-head">${icon('activity')} Risks</div>
                    <div class="metric-value">${risks.length}</div>
                    <div class="metric-label">Risk inputs</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">${icon('users')} Roles</div>
                    <div class="metric-value">${roles.length}</div>
                    <div class="metric-label">Suggested roles</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">${icon('server')} Flows</div>
                    <div class="metric-value">${flows.length}</div>
                    <div class="metric-label">Data flows</div>
                </div>
            </div>

            <div class="card-section">
                <div class="section-title">${icon('shield')} Organization profile</div>
                <div class="flex-between">
                    <div class="cell-strong" style="font-size:15px">${esc(org.name || 'Organization')}</div>
                    <div class="flex">${metaBadges.join('')}</div>
                </div>
                ${org.description ? `<p class="hint mt-8">${esc(org.description)}</p>` : ''}
            </div>

            <div class="stack-sm mt-16">
                ${foldHtml({ title: 'Assets', iconName: 'database', count: assets.length, open: true, body: assetsBody })}
                ${foldHtml({ title: 'Risk inputs', iconName: 'activity', count: risks.length, open: true, body: risksBody })}
                ${foldHtml({ title: 'Roles', iconName: 'users', count: roles.length, open: false, body: rolesBody })}
                ${foldHtml({ title: 'Data flows', iconName: 'server', count: flows.length, open: false, body: flowsBody })}
                ${assumptionsHtml}
            </div>

            <div class="card-section">
                <div class="flex">
                    <button type="button" class="btn btn-ai" data-action="apply-scenario" data-mode="run">${icon('play')} Apply &amp; run full pipeline</button>
                    <button type="button" class="btn btn-secondary" data-action="apply-scenario" data-mode="stage1">${icon('check')} Apply to Stage 1</button>
                    <button type="button" class="btn btn-ghost btn-sm" data-action="run-scenario">${icon('refresh')} Regenerate</button>
                </div>
                <p class="hint mt-8">Applying replaces the current Stage 1 schema and clears downstream stages. "Apply &amp; run" approves the validated schema and executes Stages 2–5 deterministically.</p>
            </div>
        </div>`;
    }

    function renderScenario() {
        const limits = (META && META.limits) || {};
        const maxChars = limits.scenario_max_chars || 6000;
        const minChars = limits.scenario_min_chars || 12;
        const examples = (META && META.scenario_examples) || [];
        const ai = (META && META.ai) || {};
        const scen = ai.scenario || {};
        const llm = !!scen.supports_llm;
        const org = orgInfo();
        const hasSchema = !!(STATE.schema && typeof STATE.schema === 'object');
        const draftLen = SCENARIO_DRAFT.length;

        const llmCallout = llm
            ? `<div class="callout info">${icon('sparkles')}<div><b>LLM mode:</b> ${esc(providerLabel(scen))} will propose the inventory from your description. The response is validated and normalised by deterministic Python before it can reach the risk engine. Scenario text is sent to the configured provider — do not include secrets.</div></div>`
            : `<div class="callout">${icon('server')}<div><b>Offline heuristic mode:</b> no LLM key is configured (or <span class="mono">AI_SCENARIO_PROVIDER=local</span>), so PolicyForge uses deterministic keyword and catalog extraction. Add <span class="mono">GEMINI_KEY</span> (or <span class="mono">OPENAI_API_KEY</span>) to <span class="mono">.env</span> to enable LLM inference.</div></div>`;

        const existingWarning = hasSchema
            ? `<div class="callout warning">${icon('alert')}<div><b>Existing Stage 1 data:</b> applying a new scenario will replace the schema for <b>${esc(org.name || 'the current organization')}</b> and clear Stages 2–5.</div></div>`
            : '';

        const examplesHtml = examples.length ? `<div class="field">
            <span class="label">Try an example</span>
            <div class="example-chips">
                ${examples.map((ex, i) => `<button type="button" class="example-chip" data-action="use-example" data-index="${i}">${icon('wand', 'icon-sm')} ${esc(ex.title)}</button>`).join('')}
            </div>
        </div>` : '';

        return `<div class="scenario-grid">
            <div class="card scenario-form">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('wand')} Describe your organization</h2>
                        <p class="card-subtitle">Plain language is enough — size, sector, systems, data and budget.</p>
                    </div>
                    ${badge(llm ? 'AI · ' + providerLabel(scen) : 'Offline heuristic', llm ? 'llm' : 'neutral')}
                </div>
                <div class="stack-sm">
                    ${existingWarning}
                    ${llmCallout}
                </div>

                <div class="field mt-16">
                    <label for="scenario-input">Scenario</label>
                    <textarea id="scenario-input" maxlength="${esc(maxChars)}" placeholder="e.g. A 40-bed private hospital in Cairo called NileCare with 120 staff. It runs an electronic health records (EHR) system, a radiology PACS server, a patient appointment portal, clinic Wi-Fi, staff laptops and Microsoft 365 email. Budget is 45,000 EGP.">${esc(SCENARIO_DRAFT)}</textarea>
                    <div class="char-count${draftLen > maxChars ? ' over' : draftLen > maxChars * 0.9 ? ' warn' : ''}" id="scenario-count">${draftLen.toLocaleString()} / ${maxChars.toLocaleString()} characters</div>
                </div>

                ${examplesHtml}

                <div class="field-row mt-12">
                    <div class="field">
                        <label for="scenario-org">Organization name <span class="text-xs">(optional)</span></label>
                        <input type="text" id="scenario-org" maxlength="120" placeholder="Inferred from the scenario">
                    </div>
                    <div class="field">
                        <label for="scenario-budget">Control budget <span class="text-xs">(optional)</span></label>
                        <div class="input-suffix">
                            <input type="number" id="scenario-budget" min="0" step="1000" placeholder="${esc((META && META.budget_egp) || 30000)}">
                            <span>EGP</span>
                        </div>
                    </div>
                </div>

                <div class="flex mt-16">
                    <button type="button" class="btn btn-ai btn-lg" data-action="run-scenario">${icon('sparkles')} Intuit assets</button>
                    <button type="button" class="btn btn-secondary" data-action="clear-scenario">${icon('trash')} Clear</button>
                    <span class="hint" style="margin:0">Ctrl / ⌘ + Enter to run · at least ${minChars} characters</span>
                </div>

                <div class="callout mt-16">
                    ${icon('shield')}
                    <div><b>Deterministic by design.</b> The AI only proposes Stage-1 inputs. Risk scores, probabilities, financials and compliance mappings are always computed in Python — review everything before applying.</div>
                </div>
            </div>

            <div id="scenario-result">${renderScenarioResult()}</div>
        </div>`;
    }

    function updateScenarioCount() {
        const input = document.getElementById('scenario-input');
        const count = document.getElementById('scenario-count');
        if (!input || !count) return;
        const limits = (META && META.limits) || {};
        const maxChars = limits.scenario_max_chars || 6000;
        const len = input.value.length;
        count.textContent = `${len.toLocaleString()} / ${maxChars.toLocaleString()} characters`;
        count.classList.toggle('over', len > maxChars);
        count.classList.toggle('warn', len <= maxChars && len > maxChars * 0.9);
    }

    function setupScenarioBindings() {
        const input = document.getElementById('scenario-input');
        if (!input) return;
        updateScenarioCount();
        input.addEventListener('input', () => {
            SCENARIO_DRAFT = input.value;
            updateScenarioCount();
        });
        input.addEventListener('keydown', (ev) => {
            if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
                ev.preventDefault();
                const btn = document.querySelector('.scenario-form [data-action="run-scenario"]');
                if (btn) btn.click();
            }
        });
    }

    function useScenarioExample(index) {
        const examples = (META && META.scenario_examples) || [];
        const example = examples[index];
        if (!example) return;
        const input = document.getElementById('scenario-input');
        if (!input) return;
        input.value = example.text || '';
        SCENARIO_DRAFT = input.value;
        updateScenarioCount();
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
    }

    function clearScenario() {
        const input = document.getElementById('scenario-input');
        const orgInput = document.getElementById('scenario-org');
        const budgetInput = document.getElementById('scenario-budget');
        if (input) input.value = '';
        if (orgInput) orgInput.value = '';
        if (budgetInput) budgetInput.value = '';
        SCENARIO_DRAFT = '';
        SCENARIO_RESULT = null;
        updateScenarioCount();
        const box = document.getElementById('scenario-result');
        if (box) box.innerHTML = renderScenarioResult();
        if (input) input.focus();
    }

    async function runScenario(btn) {
        const input = document.getElementById('scenario-input');
        if (!input) return;
        const text = (input.value || '').trim();
        const limits = (META && META.limits) || {};
        const minChars = limits.scenario_min_chars || 12;
        const maxChars = limits.scenario_max_chars || 6000;
        if (text.length < minChars) {
            showToast(`Describe the scenario in at least ${minChars} characters.`, 'warning', 'Scenario too short');
            input.focus();
            return;
        }
        if (text.length > maxChars) {
            showToast(`Scenario exceeds ${maxChars.toLocaleString()} characters.`, 'warning', 'Scenario too long');
            return;
        }

        const payload = { scenario: text };
        const orgInput = document.getElementById('scenario-org');
        const orgHint = orgInput ? orgInput.value.trim() : '';
        if (orgHint) payload.org_hint = orgHint;
        const budgetInput = document.getElementById('scenario-budget');
        if (budgetInput && budgetInput.value !== '') {
            const budget = Number(budgetInput.value);
            const maxBudget = (META && (META.max_budget_egp || (META.limits && META.limits.max_budget_egp))) || 100000000;
            if (!Number.isFinite(budget) || budget < 0) {
                showToast('Enter a non-negative budget in EGP.', 'warning', 'Invalid budget');
                budgetInput.focus();
                return;
            }
            if (budget > maxBudget) {
                showToast(`Budget cannot exceed ${money(maxBudget)}.`, 'warning', 'Budget too large');
                budgetInput.focus();
                return;
            }
            payload.budget_egp = budget;
        }

        SCENARIO_DRAFT = text;
        const box = document.getElementById('scenario-result');
        setBusy(btn, true);
        if (box) {
            box.innerHTML = `<div class="card"><div class="empty-state">
                <span class="spinner"></span>
                <div class="empty-title">Intuiting assets…</div>
                <div class="empty-text">Reading the scenario and building a validated inventory. This may take a few seconds when an LLM is configured.</div>
            </div></div>`;
        }
        try {
            const res = await api('/api/scenario', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            SCENARIO_RESULT = res;
            if (box) box.innerHTML = renderScenarioResult();
            const schema = res.schema || {};
            const sourceLabel = res.source === 'llm'
                ? `LLM · ${res.provider || 'AI'}`
                : 'offline heuristic';
            showToast(
                `${(schema.assets || []).length} assets, ${(schema.risks || []).length} risk inputs, ${(schema.roles || []).length} roles and ${(schema.data_flows || []).length} data flows inferred via ${sourceLabel}.`,
                'success',
                'Inventory ready'
            );
        } catch (e) {
            if (box) box.innerHTML = renderScenarioResult();
            throw e;
        } finally {
            setBusy(btn, false);
        }
    }

    async function applyScenario(btn, mode) {
        if (!SCENARIO_RESULT) {
            showToast('Run the scenario inference first.', 'warning', 'Nothing to apply');
            return;
        }
        if (STATE.schema) {
            const name = orgInfo().name || 'the current organization';
            const ok = window.confirm(`Replace the current Stage 1 schema for "${name}" and clear all downstream stages?`);
            if (!ok) return;
        }
        const res = SCENARIO_RESULT;
        const payload = {
            schema: res.schema,
            scenario: res.scenario || '',
            provider: res.provider || 'local',
            source: res.source || 'scenario',
            assumptions: Array.isArray(res.assumptions) ? res.assumptions : [],
            warnings: Array.isArray(res.warnings) ? res.warnings : [],
            org_hint: (res.schema && res.schema.organization && res.schema.organization.name) || '',
        };
        setBusy(btn, true);
        try {
            const applied = await api('/api/scenario/apply', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            if (applied && applied.schema) SCENARIO_RESULT.schema = applied.schema;
            if (mode === 'run') {
                await api('/api/schema/approve', { method: 'POST' });
                await api('/api/analyze', { method: 'POST' });
            }
            await refresh();
            if (mode === 'run') {
                showToast('Inventory applied, schema approved and Stages 2–5 generated.', 'success', 'Pipeline complete');
                go('risk');
            } else {
                showToast('Inventory applied to Stage 1. Review it and approve when ready.', 'success', 'Inventory applied');
                go('upload');
            }
        } finally {
            setBusy(btn, false);
        }
    }

    // ---------------------------------------------------------------------
    // Stage 1: upload & AI cleaning
    // ---------------------------------------------------------------------
    function previewAssetsBody(assets) {
        if (!assets || !assets.length) return '<p class="hint">No assets.</p>';
        return `<div class="table-wrap"><table>
            <thead><tr><th>Asset</th><th>Type</th><th>Owner / Department</th><th>Classification</th><th class="num">Value (EGP)</th><th>Criticality</th></tr></thead>
            <tbody>${assets.map(a => `<tr>
                <td><div class="table-title">${esc(a.name)}</div><div class="table-sub">${esc(a.id)}${a.department ? ' · ' + esc(a.department) : ''}</div></td>
                <td>${badge(a.type || 'Other', 'neutral')}</td>
                <td>${esc(a.owner || '—')}</td>
                <td>${badge(a.classification || 'Internal', bandClass(a.classification))}</td>
                <td class="num">${esc(money(a.value_egp))}</td>
                <td>${badge(a.criticality || 'Medium', bandClass(a.criticality))}</td>
            </tr>`).join('')}</tbody>
        </table></div>`;
    }

    function previewRisksBody(risks) {
        if (!risks || !risks.length) return '<p class="hint">No risk inputs.</p>';
        return `<div class="table-wrap"><table>
            <thead><tr><th>Risk</th><th>Asset</th><th class="center">L</th><th class="center">I</th><th class="num">Exposure</th><th class="num">ARO</th><th>Existing controls</th></tr></thead>
            <tbody>${risks.map(r => `<tr>
                <td><div class="table-title">${esc(r.title)}</div><div class="table-sub">${esc(r.id)}${r.threat ? ' · ' + esc(r.threat) : ''}</div></td>
                <td>${esc(r.asset_id)}</td>
                <td class="center">${esc(r.likelihood)}</td>
                <td class="center">${esc(r.impact)}</td>
                <td class="num">${esc(r.exposure_factor)}</td>
                <td class="num">${esc(r.aro)}</td>
                <td>${(r.existing_controls || []).length ? `<div class="tag-list">${r.existing_controls.map(c => `<span class="tag">${esc(c)}</span>`).join('')}</div>` : '—'}</td>
            </tr>`).join('')}</tbody>
        </table></div>`;
    }

    function previewRolesBody(roles) {
        if (!roles || !roles.length) return '<p class="hint">No roles.</p>';
        return `<div class="table-wrap"><table>
            <thead><tr><th>ID</th><th>Role</th><th>Description</th></tr></thead>
            <tbody>${roles.map(r => `<tr>
                <td class="mono">${esc(r.id)}</td>
                <td class="cell-strong">${esc(r.name)}</td>
                <td class="text-muted">${esc(r.description)}</td>
            </tr>`).join('')}</tbody>
        </table></div>`;
    }

    function previewFlowsBody(flows) {
        if (!flows || !flows.length) return '<p class="hint">No data flows.</p>';
        return `<div class="table-wrap"><table>
            <thead><tr><th>ID</th><th>Flow</th><th>Protocol</th><th>Data elements</th></tr></thead>
            <tbody>${flows.map(f => `<tr>
                <td class="mono">${esc(f.id)}</td>
                <td><div class="table-title">${esc(f.name || `${f.source} → ${f.destination}`)}</div><div class="table-sub">${esc(f.source)} → ${esc(f.destination)}</div></td>
                <td class="nowrap">${esc(f.protocol || '—')}</td>
                <td>${(f.data_elements || []).length ? `<div class="tag-list">${f.data_elements.map(d => `<span class="tag">${esc(d)}</span>`).join('')}</div>` : '—'}</td>
            </tr>`).join('')}</tbody>
        </table></div>`;
    }

    function cleaningMetaHtml(clean, reviewed) {
        const problems = Array.isArray(clean.problems) ? clean.problems : [];
        const warnings = Array.isArray(clean.warnings) ? clean.warnings : [];
        const assumptions = Array.isArray(clean.assumptions) ? clean.assumptions : [];
        const log = Array.isArray(clean.log) ? clean.log : [];
        let html = '';
        if (problems.length) {
            html += `<div class="callout warning mt-12">${icon('alert')}<div><b>${problems.length} issue(s) to review</b>
                <ul class="assumptions-list mt-4">${problems.map(p => `<li class="warn">${icon('alert')}<span>${esc(p)}</span></li>`).join('')}</ul>
            </div></div>`;
        } else if (reviewed) {
            html += `<div class="callout success mt-12">${icon('check')}<div><b>Schema approved.</b> Stage 1 is complete and downstream stages are unlocked.</div></div>`;
        } else {
            html += `<div class="callout mt-12">${icon('info')}<div>Schema looks valid. Review the values below, then approve to run the deterministic pipeline.</div></div>`;
        }
        if (warnings.length) {
            html += `<div class="callout warning mt-12">${icon('alert')}<div><b>Cleaning notes</b>
                <ul class="assumptions-list mt-4">${warnings.map(w => `<li class="warn">${icon('info')}<span>${esc(w)}</span></li>`).join('')}</ul>
            </div></div>`;
        }
        if (assumptions.length) {
            html += `<div class="mt-12">${foldHtml({
                title: 'Scenario assumptions',
                iconName: 'info',
                count: assumptions.length,
                open: false,
                body: `<ul class="assumptions-list">${assumptions.map(a => `<li>${icon('info')}<span>${esc(a)}</span></li>`).join('')}</ul>`,
            })}</div>`;
        }
        if (log.length) {
            const shown = log.slice(0, 40);
            const rows = shown.map(e => `<tr>
                <td>${esc(e.source || '')}</td>
                <td class="num">${esc(e.row ?? '')}</td>
                <td>${esc(e.action || '')}</td>
                <td>${esc(e.kind || '')}</td>
            </tr>`).join('');
            const more = log.length > shown.length ? `<p class="hint mt-8">Showing ${shown.length} of ${log.length} log entries.</p>` : '';
            html += `<div class="mt-12">${foldHtml({
                title: 'Cleaning log',
                iconName: 'file-text',
                count: log.length,
                open: false,
                body: `<div class="table-wrap"><table>
                    <thead><tr><th>Source</th><th class="num">Row</th><th>Action</th><th>Kind</th></tr></thead>
                    <tbody>${rows}</tbody>
                </table></div>${more}`,
            })}</div>`;
        }
        return html;
    }

    async function renderUpload() {
        if (!SAMPLES) await loadSamples();
        const clean = STATE.clean || {};
        const schema = STATE.schema;
        const reviewed = !!STATE.schema_reviewed;
        const limits = (META && META.limits) || {};
        const maxBytes = limits.max_upload_bytes || (20 * 1024 * 1024);
        const maxMb = Math.round(maxBytes / (1024 * 1024));
        const ai = (META && META.ai) || {};
        const cleaner = ai.cleaning || {};
        const cleanProvider = {
            name: clean.provider || 'local',
            model: '',
            supports_llm: ['gemini', 'openai', 'google'].includes(String(clean.provider || '').toLowerCase()),
        };
        const sourceLabels = {
            scenario: 'AI scenario intake', llm: 'AI scenario intake (LLM)',
            heuristic: 'AI scenario intake (heuristic)', sample: 'Sample file',
            upload: 'File upload',
        };
        const cleanIsLlm = ['gemini', 'openai', 'google'].includes(
            String(clean.provider || '').toLowerCase()
        );

        let html = `<div class="stack">
            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('upload')} Upload raw organization data</h2>
                        <p class="card-subtitle">JSON, CSV, XLSX, TXT, YAML, PDF or DOCX — up to ${maxMb} MB per file. The cleaner maps everything into one unified schema: organization, assets, data flows, roles, risks and budget.</p>
                    </div>
                    <div class="flex">
                        ${badge('Cleaning · ' + providerLabel(cleaner), cleaner.supports_llm ? 'llm' : 'neutral')}
                    </div>
                </div>

                <input type="file" id="file-input" multiple accept=".json,.csv,.xlsx,.xls,.txt,.yaml,.yml,.pdf,.docx">
                <label class="dropzone" id="dropzone" for="file-input">
                    <span class="dropzone-icon">${icon('upload')}</span>
                    <span class="dropzone-title">Drop files here, or click to browse</span>
                    <span class="dropzone-sub">Multiple files are merged into one schema. Max ${maxMb} MB per file.</span>
                </label>
                <div id="selected-files" class="file-list"></div>
                <div class="flex mt-16">
                    <button type="button" class="btn" data-action="upload-files">${icon('upload')} Upload &amp; Clean</button>
                    <button type="button" class="btn btn-secondary" data-action="clear-files">${icon('x')} Clear selection</button>
                    <span class="hint" style="margin:0">Uploading replaces the current schema and clears downstream stages.</span>
                </div>
                <div id="upload-result" class="mt-16"></div>

                <div class="card-section">
                    <div class="flex-between mb-8">
                        <div>
                            <h3>Or load a sample organization</h3>
                            <p class="hint" style="margin:0">Switching the sample recalculates risks, controls and generates a different policy pack.</p>
                        </div>
                    </div>
                    ${samplesGridHtml()}
                </div>
            </div>`;

        if (!schema) {
            html += `<div class="card">
                <div class="flex-between">
                    <div>
                        <h3>Prefer to describe the organization?</h3>
                        <p class="hint" style="margin:0">Use the AI Scenario Intake to intuit assets, risk inputs, roles and data flows from plain language.</p>
                    </div>
                    <a class="btn btn-secondary" href="#/scenario">${icon('wand')} Open AI Scenario Intake</a>
                </div>
            </div></div>`;
            return html;
        }

        const org = orgInfo();
        const assets = schema.assets || [];
        const risks = schema.risks || [];
        const roles = schema.roles || [];
        const flows = schema.data_flows || [];
        const budget = (schema.budget && schema.budget.total_egp) ?? org.budget_egp ?? 30000;

        html += `<div class="card">
            <div class="card-header">
                <div>
                    <h2 class="card-title">${icon('badge-check')} Cleaning result</h2>
                    <p class="card-subtitle">${esc(sourceLabels[clean.source] || clean.source || 'Cleaned schema')}${(clean.files || []).length ? ' · ' + esc((clean.files || []).join(', ')) : ''}</p>
                </div>
                <div class="flex">
                    ${scenarioSourceBadge({ source: cleanIsLlm ? 'llm' : 'other', provider: clean.provider || 'local' })}
                    ${reviewed ? badge('Approved', 'approved') : badge('Awaiting review', 'pending')}
                </div>
            </div>
            <div class="metrics-grid">
                <div class="metric-card neutral">
                    <div class="metric-head">${icon('server')} Provider</div>
                    <div class="metric-value small">${esc(providerLabel(cleanProvider))}</div>
                    <div class="metric-label">Cleaning mode</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">${icon('layers')} Assets</div>
                    <div class="metric-value">${assets.length}</div>
                    <div class="metric-label">Inventory items</div>
                </div>
                <div class="metric-card moderate">
                    <div class="metric-head">${icon('activity')} Risks</div>
                    <div class="metric-value">${risks.length}</div>
                    <div class="metric-label">Risk inputs</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">${icon('users')} Roles</div>
                    <div class="metric-value">${roles.length}</div>
                    <div class="metric-label">Defined roles</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">${icon('server')} Data flows</div>
                    <div class="metric-value">${flows.length}</div>
                    <div class="metric-label">Mapped flows</div>
                </div>
            </div>
            ${cleaningMetaHtml(clean, reviewed)}
        </div>

        <div class="card">
            <div class="card-header">
                <div>
                    <h2 class="card-title">${icon('shield')} Organization</h2>
                    <p class="card-subtitle">Edit the unified JSON if needed, save and approve. Editing invalidates downstream stages.</p>
                </div>
            </div>
            <div class="metrics-grid">
                <div class="metric-card neutral">
                    <div class="metric-head">Organization</div>
                    <div class="metric-value small">${esc(org.name || '—')}</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">Sector</div>
                    <div class="metric-value small">${esc(org.sector || '—')}</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">Country</div>
                    <div class="metric-value small">${esc(org.country || '—')}</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">Size</div>
                    <div class="metric-value small">${esc(org.size || '—')}</div>
                </div>
            </div>
            ${org.description ? `<p class="hint mt-12">${esc(org.description)}</p>` : ''}

            <div class="field-row mt-16">
                <div class="field field-narrow">
                    <label for="org-budget">Control budget</label>
                    <div class="input-suffix">
                        <input type="number" id="org-budget" min="0" step="1000" value="${esc(budget)}">
                        <span>EGP</span>
                    </div>
                </div>
                <div class="field" style="flex:2">
                    <label for="schema-editor">Unified JSON schema (editable)</label>
                    <span class="hint" style="margin:0">Sections: organization, assets, data_flows, roles, risks, budget.</span>
                </div>
            </div>
            <textarea id="schema-editor" class="code mt-8" spellcheck="false">${esc(JSON.stringify(schema, null, 2))}</textarea>
            <div class="flex mt-12">
                <button type="button" class="btn btn-success" data-action="approve-schema">${icon('check')} ${reviewed ? 'Re-run Stages 2–5' : 'Approve & run full pipeline'}</button>
                <button type="button" class="btn btn-secondary" data-action="save-schema">${icon('file-text')} Save changes</button>
                <button type="button" class="btn btn-ghost" data-action="format-json">${icon('layers')} Format JSON</button>
                <button type="button" class="btn btn-ghost" data-action="copy-json">${icon('copy')} Copy JSON</button>
            </div>
            <p class="hint mt-8">Approving validates the schema, marks it approved, then runs the deterministic risk, compliance, policy and access stages.</p>
        </div>

        <div class="stack-sm">
            ${foldHtml({ title: 'Assets', iconName: 'database', count: assets.length, open: true, body: previewAssetsBody(assets) })}
            ${foldHtml({ title: 'Risks', iconName: 'activity', count: risks.length, open: false, body: previewRisksBody(risks) })}
            ${foldHtml({ title: 'Roles', iconName: 'users', count: roles.length, open: false, body: previewRolesBody(roles) })}
            ${foldHtml({ title: 'Data flows', iconName: 'server', count: flows.length, open: false, body: previewFlowsBody(flows) })}
        </div>
    </div>`;
        return html;
    }

    function renderFileList() {
        const box = document.getElementById('selected-files');
        if (!box) return;
        if (!selectedFiles.length) {
            box.innerHTML = '';
            return;
        }
        box.innerHTML = selectedFiles.map((f, i) => `<div class="file-item">
            ${icon('file-text')}
            <span class="file-name">${esc(f.name)}</span>
            <span class="file-meta">${esc(formatBytes(f.size) || 'File')}</span>
            <button type="button" class="file-remove" data-action="remove-file" data-index="${i}" aria-label="Remove ${esc(f.name)}">${icon('x', 'icon-sm')}</button>
        </div>`).join('');
    }

    function setupUploadBindings() {
        const input = document.getElementById('file-input');
        const dz = document.getElementById('dropzone');
        if (input) {
            input.addEventListener('change', () => {
                selectedFiles = Array.from(input.files || []);
                renderFileList();
            });
        }
        if (dz) {
            const stop = (ev) => {
                ev.preventDefault();
                ev.stopPropagation();
            };
            ['dragenter', 'dragover'].forEach(name => dz.addEventListener(name, (ev) => {
                stop(ev);
                dz.classList.add('dragover');
            }));
            ['dragleave', 'dragend', 'drop'].forEach(name => dz.addEventListener(name, (ev) => {
                stop(ev);
                dz.classList.remove('dragover');
            }));
            dz.addEventListener('drop', (ev) => {
                const files = Array.from((ev.dataTransfer && ev.dataTransfer.files) || []);
                if (files.length) {
                    selectedFiles = files;
                    if (input) input.value = '';
                    renderFileList();
                }
            });
        }
        renderFileList();
    }

    function clearSelectedFiles() {
        selectedFiles = [];
        const input = document.getElementById('file-input');
        if (input) input.value = '';
        renderFileList();
    }

    function removeSelectedFile(index) {
        selectedFiles.splice(index, 1);
        const input = document.getElementById('file-input');
        if (input) input.value = '';
        renderFileList();
    }

    async function doUpload(fd) {
        const res = await api('/api/upload', { method: 'POST', body: fd });
        selectedFiles = [];
        await refresh();
        const schema = res.schema || {};
        showToast(
            `Cleaned ${(res.files || []).length} file(s): ${(schema.assets || []).length} assets, ${(schema.risks || []).length} risk inputs and ${(schema.roles || []).length} roles.`,
            'success',
            'Data structured'
        );
        if (currentRoute() === 'upload') await route();
        else go('upload');
        return res;
    }

    async function uploadFiles(btn) {
        const input = document.getElementById('file-input');
        const files = selectedFiles.length ? selectedFiles : Array.from((input && input.files) || []);
        if (!files.length) {
            showToast('Select one or more files first.', 'warning', 'No files selected');
            return;
        }
        const fd = new FormData();
        files.forEach(f => fd.append('files', f, f.name));
        setBusy(btn, true);
        try {
            await doUpload(fd);
        } finally {
            setBusy(btn, false);
        }
    }

    async function loadSample(name, btn) {
        if (!SAMPLES) await loadSamples();
        const sample = (SAMPLES || []).find(s => s.name === name);
        if (!sample) {
            showToast(`Sample not found: ${name}`, 'error', 'Sample missing');
            return;
        }
        const file = new File([sample.content || ''], sample.name, { type: 'application/octet-stream' });
        const fd = new FormData();
        fd.append('files', file, sample.name);
        setBusy(btn, true);
        try {
            await doUpload(fd);
        } finally {
            setBusy(btn, false);
        }
    }

    async function schemaPayloadFromEditor() {
        const editor = document.getElementById('schema-editor');
        if (!editor) throw new Error('Schema editor is not available on this page.');
        let schema;
        try {
            schema = JSON.parse(editor.value);
        } catch (e) {
            throw new Error('Invalid JSON: ' + e.message);
        }
        if (!schema || typeof schema !== 'object' || Array.isArray(schema)) {
            throw new Error('The schema must be a JSON object.');
        }
        const budgetEl = document.getElementById('org-budget');
        if (budgetEl && budgetEl.value !== '') {
            const budget = Number(budgetEl.value);
            if (!Number.isFinite(budget) || budget < 0) {
                throw new Error('Budget must be a non-negative number.');
            }
            schema.budget = Object.assign({}, schema.budget || {}, { total_egp: budget, currency: 'EGP' });
            schema.organization = Object.assign({}, schema.organization || {}, { budget_egp: budget });
        }
        return api('/api/schema', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ schema, reviewed: false }),
        });
    }

    async function saveSchema(btn) {
        setBusy(btn, true);
        try {
            const res = await schemaPayloadFromEditor();
            STATE.schema = res.schema || STATE.schema;
            STATE.schema_reviewed = false;
            STATE.clean = STATE.clean || {};
            STATE.clean.problems = res.problems || [];
            const count = STATE.clean.problems.length;
            showToast(
                count ? `Saved with ${count} validation issue(s) to fix.` : 'Schema saved and validated. Review it, then approve.',
                count ? 'warning' : 'success',
                'Schema saved'
            );
            await route();
        } finally {
            setBusy(btn, false);
        }
    }

    async function approveSchema(btn) {
        setBusy(btn, true);
        try {
            const editor = document.getElementById('schema-editor');
            if (editor) {
                const res = await schemaPayloadFromEditor();
                const problems = res.problems || [];
                if (problems.length) {
                    throw new Error('Resolve these issues first: ' + problems.join('; '));
                }
            }
            await api('/api/schema/approve', { method: 'POST' });
            const result = await api('/api/analyze', { method: 'POST' });
            await refresh();
            const rc = result && result.risk && result.risk.summary
                ? result.risk.summary.risk_count : null;
            showToast(
                `Stages 2–5 complete${rc !== null ? ` · ${rc} risks assessed` : ''}: risk engine, compliance mappings, policy pack and access tests.`,
                'success',
                'Pipeline complete'
            );
            if (currentRoute() === 'risk') await route();
            else go('risk');
        } finally {
            setBusy(btn, false);
        }
    }

    function formatJsonEditor() {
        const editor = document.getElementById('schema-editor');
        if (!editor) return;
        let parsed;
        try {
            parsed = JSON.parse(editor.value);
        } catch (e) {
            showToast('Invalid JSON: ' + e.message, 'error', 'Could not format');
            return;
        }
        editor.value = JSON.stringify(parsed, null, 2);
        showToast('JSON formatted.', 'info');
    }

    async function copyJsonEditor() {
        const editor = document.getElementById('schema-editor');
        if (!editor) return;
        const text = editor.value;
        let copied = false;
        if (navigator.clipboard && window.isSecureContext) {
            try { await navigator.clipboard.writeText(text); copied = true; } catch (e) { /* fallback below */ }
        }
        if (!copied) {
            editor.focus();
            editor.select();
            try { copied = document.execCommand('copy'); } catch (e) { copied = false; }
        }
        showToast(
            copied ? 'Schema JSON copied to clipboard.' : 'Could not access the clipboard. Select the text and copy manually.',
            copied ? 'success' : 'warning'
        );
    }

    // ---------------------------------------------------------------------
    // Stage 2: risk & probability engine
    // ---------------------------------------------------------------------
    function riskMatrixHtml(risk) {
        const matrix = risk.risk_matrix || [];
        const counts = new Map();
        (risk.risks || []).forEach(r => {
            const inh = r.inherent || {};
            const key = `${inh.likelihood}:${inh.impact}`;
            counts.set(key, (counts.get(key) || 0) + 1);
        });
        let cells = '<div class="axis"></div>';
        for (let l = 1; l <= 5; l++) cells += `<div class="axis">L${l}</div>`;
        matrix.forEach(row => {
            const impact = row && row.length ? row[0].impact : '';
            cells += `<div class="axis">I${esc(impact)}</div>`;
            (row || []).forEach(c => {
                const count = counts.get(`${c.likelihood}:${c.impact}`) || 0;
                const cls = bandClass(c.band) || 'empty';
                const title = `L${c.likelihood} × I${c.impact} = ${c.score} (${c.band}) · ${count} risk(s)`;
                cells += `<div class="cell ${esc(cls)}" title="${esc(title)}">
                    <span>${esc(c.score)}</span>
                    ${count ? `<span class="risk-count">${count}</span>` : ''}
                </div>`;
            });
        });

        const bands = (META && Array.isArray(META.risk_bands) && META.risk_bands.length)
            ? META.risk_bands
            : [
                { name: 'Low', min: 1, max: 4 },
                { name: 'Moderate', min: 5, max: 9 },
                { name: 'High', min: 10, max: 16 },
                { name: 'Critical', min: 17, max: 25 },
            ];
        const legend = bands.map(b => `<div class="legend-item">
            <span class="legend-dot ${esc(bandClass(b.name))}"></span>
            <span><b>${esc(b.name)}</b> · ${esc(b.min)}–${esc(b.max)}</span>
        </div>`).join('');

        return `<div class="matrix-layout">
            <div class="matrix-wrap">
                <div class="matrix" role="img" aria-label="5 by 5 inherent risk matrix showing risk scores and counts">${cells}</div>
            </div>
            <div class="matrix-legend">${legend}</div>
        </div>`;
    }

    function riskRowsHtml(risk) {
        const assetById = new Map(((STATE.schema && STATE.schema.assets) || []).map(a => [a.id, a]));
        const risks = [...(risk.risks || [])].sort((a, b) =>
            ((b.inherent && b.inherent.score) || 0) - ((a.inherent && a.inherent.score) || 0)
        );
        if (!risks.length) {
            return '<tr><td colspan="10" class="text-muted">No risks in the register.</td></tr>';
        }
        return risks.map(r => {
            const inh = r.inherent || {};
            const res = r.residual_with_chosen || r.residual || {};
            const asset = assetById.get(r.asset_id);
            const fin = r.financial || {};
            const sle = fin.sle && fin.sle.sle;
            const ale = fin.annual_loss_expectancy;
            const p1 = r.probability && r.probability.poisson
                ? r.probability.poisson.probability_at_least_one : null;
            const p90 = r.probability && r.probability.monte_carlo
                ? r.probability.monte_carlo.ale_p90 : null;
            const reduction = (Number(inh.score) || 0) - (Number(res.score) || 0);
            const inhScore = Math.max(0, Math.min(25, Number(inh.score) || 0));
            const search = [
                r.id, r.title, r.threat, r.vulnerability, r.asset_id, asset && asset.name,
            ].filter(Boolean).join(' ').toLowerCase();
            return `<tr data-risk-row data-band="${esc(inh.band || '')}" data-search="${esc(search)}">
                <td>
                    <div class="table-title">${esc(r.title)}</div>
                    <div class="table-sub">${esc(r.id)}${r.threat ? ' · ' + esc(r.threat) : ''}</div>
                </td>
                <td>
                    <div>${esc(asset ? asset.name : r.asset_id)}</div>
                    <div class="table-sub mono">${esc(r.asset_id)}</div>
                </td>
                <td class="center nowrap">${esc(inh.likelihood)} × ${esc(inh.impact)}</td>
                <td>
                    <div class="risk-score-cell">
                        ${badge(`${esc(inh.score)} ${esc(inh.band || '')}`.trim(), bandClass(inh.band))}
                        <div class="score-bar ${esc(bandClass(inh.band))}"><span style="width:${(inhScore / 25) * 100}%"></span></div>
                    </div>
                </td>
                <td>${badge(`${esc(res.score)} ${esc(res.band || '')}`.trim(), bandClass(res.band))}</td>
                <td class="nowrap">${reduction > 0 ? `<span class="ok">↓ ${reduction}</span>` : '<span class="text-muted">—</span>'}</td>
                <td class="num">${esc(money(sle))}</td>
                <td class="num">${esc(money(ale))}</td>
                <td class="num">${p1 !== null && p1 !== undefined ? (Number(p1) * 100).toFixed(0) + '%' : 'N/A'}</td>
                <td class="num">${esc(money(p90))}</td>
            </tr>`;
        }).join('');
    }

    function controlSelectionHtml(risk) {
        const sel = risk.control_selection || {};
        const chosen = sel.chosen || [];
        const util = Math.max(0, Math.min(100, Number(sel.utilization_percent) || 0));
        let html = `<div class="card">
            <div class="card-header">
                <div>
                    <h2 class="card-title">${icon('shield')} Budgeted control selection</h2>
                    <p class="card-subtitle">${esc(sel.method || '0/1 knapsack (dynamic programming)')}${sel.note ? ' · ' + esc(sel.note) : ''}</p>
                </div>
                <div class="flex">${badge(`${chosen.length} controls`, 'info')}</div>
            </div>
            <div class="metrics-grid cols-4">
                <div class="metric-card neutral">
                    <div class="metric-head">${icon('wallet')} Budget</div>
                    <div class="metric-value small">${esc(money(sel.budget ?? risk.budget_egp))}</div>
                    <div class="metric-label">${esc(risk.currency || 'EGP')}</div>
                </div>
                <div class="metric-card low">
                    <div class="metric-head">${icon('shield')} Controls chosen</div>
                    <div class="metric-value">${esc(sel.chosen_count ?? chosen.length)}</div>
                    <div class="metric-label">Within budget</div>
                </div>
                <div class="metric-card moderate">
                    <div class="metric-head">Committed</div>
                    <div class="metric-value small">${esc(money(sel.total_cost || 0))}</div>
                    <div class="metric-label">Total control cost</div>
                </div>
                <div class="metric-card neutral">
                    <div class="metric-head">Remaining</div>
                    <div class="metric-value small">${esc(money(sel.remaining_budget ?? 0))}</div>
                    <div class="metric-label">Unallocated budget</div>
                </div>
            </div>
            <div class="meter-row mt-16">
                <span>Budget utilisation</span>
                <div class="meter"><span style="width:${util}%"></span></div>
                <b>${esc(numberText(util, 1))}%</b>
            </div>`;

        if (chosen.length) {
            html += `<div class="control-grid mt-16">` + chosen.map(c => {
                const eff = Math.max(0, Math.min(100, Math.round((Number(c.effectiveness) || 0) * 100)));
                const refs = []
                    .concat((c.iso || []).map(x => 'ISO ' + x))
                    .concat((c.nist || []).map(x => 'NIST ' + x))
                    .concat((c.pdpl || []).map(x => 'PDPL ' + x));
                const cat = String(c.category || '');
                const catClass = cat === 'Preventive' ? 'info' : cat === 'Detective' ? 'moderate' : 'neutral';
                return `<div class="control-card">
                    <div class="control-top">
                        <div>
                            <div class="control-name">${esc(c.name)}</div>
                            <div class="control-id">${esc(c.id)}${cat ? ' · ' + esc(cat) : ''}</div>
                        </div>
                        ${badge(cat || 'Control', catClass)}
                    </div>
                    ${c.description ? `<div class="control-desc">${esc(c.description)}</div>` : ''}
                    <div class="control-meta">
                        <span class="control-cost">${esc(money(c.cost))}</span>
                        <span>Effectiveness ${eff}%</span>
                        <span>${icon('activity', 'icon-sm')} ${(c.risk_ids || []).length} risk(s)</span>
                    </div>
                    <div class="meter-row"><span class="sr-only">Effectiveness</span><div class="meter success"><span style="width:${eff}%"></span></div></div>
                    <div class="tag-list">
                        ${(c.risk_ids || []).map(id => `<span class="tag tag-strong">${esc(id)}</span>`).join('')}
                        ${refs.map(r => `<span class="tag">${esc(r)}</span>`).join('')}
                    </div>
                </div>`;
            }).join('') + `</div>`;
        } else {
            html += `<div class="callout warning mt-16">${icon('alert')}<div><b>No controls fit the budget.</b> Increase the control budget to let the optimiser select mitigations.</div></div>`;
        }
        html += '</div>';
        return html;
    }

    function renderRisk() {
        if (!STATE.schema) {
            return ctaCard({
                iconName: 'activity',
                title: 'No schema to analyse yet',
                text: 'Upload raw data or describe a scenario in Stage 1 before running the deterministic risk and probability engine.',
                actionLabel: 'Describe a scenario',
                actionRoute: 'scenario',
                extra: `<a class="btn btn-secondary" href="#/upload">${icon('upload')} Upload data</a>`,
            });
        }
        if (!STATE.schema_reviewed) {
            return ctaCard({
                iconName: 'shield',
                title: 'Approve the Stage 1 schema first',
                text: 'The risk engine only runs on a human-approved schema. Review the extracted entities and approve them in Stage 1.',
                actionLabel: 'Review & approve schema',
                actionRoute: 'upload',
            });
        }
        const risk = STATE.risk;
        if (!risk) {
            return `<div class="card"><div class="empty-state">
                <div class="empty-icon">${icon('activity')}</div>
                <div class="empty-title">Ready to run the risk engine</div>
                <div class="empty-text">The schema is approved. Run the deterministic engine to score risks, compute probability distributions, financial exposure, control selection, compliance mappings, policies and access tests.</div>
                <div class="empty-actions">
                    <button type="button" class="btn btn-lg" data-action="run-analyze">${icon('play')} Run full pipeline</button>
                    <a class="btn btn-secondary btn-lg" href="#/upload">${icon('file-text')} Review schema</a>
                </div>
            </div></div>`;
        }

        const summary = risk.summary || {};
        const sel = risk.control_selection || {};
        const org = orgInfo();
        const maxBudget = (META && (META.max_budget_egp || (META.limits && META.limits.max_budget_egp))) || 100000000;
        const dist = risk.distribution || {};
        const distBadges = ['Critical', 'High', 'Moderate', 'Low']
            .filter(k => Number(dist[k]) > 0)
            .map(k => badge(`${k} · ${dist[k]}`, bandClass(k)))
            .join('');

        let html = `<div class="stack">
            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('activity')} Risk &amp; probability engine</h2>
                        <p class="card-subtitle">${esc(org.name || 'Organization')} · deterministic scores, Poisson/Monte Carlo loss distribution and 0/1 knapsack control selection.</p>
                    </div>
                    <div class="flex">${distBadges}</div>
                </div>
                <div class="metrics-grid cols-4">
                    <div class="metric-card moderate">
                        <div class="metric-head">${icon('activity')} Avg inherent</div>
                        <div class="metric-value">${esc(summary.average_inherent_score)}</div>
                        <div class="metric-label">Score out of 25</div>
                    </div>
                    <div class="metric-card low">
                        <div class="metric-head">${icon('shield')} Avg residual</div>
                        <div class="metric-value">${esc(summary.average_residual_score)}</div>
                        <div class="metric-label">After chosen controls</div>
                    </div>
                    <div class="metric-card low">
                        <div class="metric-head">${icon('refresh')} Risk reduction</div>
                        <div class="metric-value">${esc(summary.risk_reduction_percent)}%</div>
                        <div class="metric-label">Inherent → residual</div>
                    </div>
                    <div class="metric-card neutral">
                        <div class="metric-head">${icon('wallet')} Total ALE</div>
                        <div class="metric-value small">${esc(money(summary.total_annual_loss_expectancy))}</div>
                        <div class="metric-label">${esc(summary.risk_count || 0)} risks · annual loss expectancy</div>
                    </div>
                </div>
                <div class="card-section">
                    <div class="field-row">
                        <div class="field field-narrow">
                            <label for="budget-input">Control budget (EGP)</label>
                            <div class="input-suffix">
                                <input type="number" id="budget-input" min="0" step="1000" max="${esc(maxBudget)}" value="${esc(risk.budget_egp ?? sel.budget ?? '')}">
                                <span>EGP</span>
                            </div>
                        </div>
                        <button type="button" class="btn" data-action="apply-budget">${icon('refresh')} Update budget &amp; recompute</button>
                        <p class="hint" style="margin:0;max-width:420px">Changing the budget re-runs the control-selection optimiser and all downstream stages (max ${esc(money(maxBudget))}).</p>
                    </div>
                </div>
            </div>

            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('grid')} 5 × 5 inherent risk matrix</h2>
                        <p class="card-subtitle">Rows = impact (5 at top), columns = likelihood (1 → 5). Each cell shows the score and how many risks sit there.</p>
                    </div>
                </div>
                ${riskMatrixHtml(risk)}
            </div>

            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('layers')} Risk register</h2>
                        <p class="card-subtitle">Sorted by inherent score. Residual reflects the controls chosen within budget.</p>
                    </div>
                    <div class="flex">${badge(`${(risk.risks || []).length} risks`, 'neutral')}</div>
                </div>
                <div class="table-toolbar">
                    <div class="search-box">
                        ${icon('search')}
                        <input type="search" id="risk-search" placeholder="Search risks, threats or assets…" aria-label="Search risks">
                    </div>
                    <select id="risk-filter" class="filter-select" aria-label="Filter by inherent band">
                        <option value="">All bands</option>
                        <option value="Critical">Critical</option>
                        <option value="High">High</option>
                        <option value="Moderate">Moderate</option>
                        <option value="Low">Low</option>
                    </select>
                    <span class="hint" style="margin:0"><b id="risk-shown-count">${(risk.risks || []).length}</b> of ${(risk.risks || []).length} risks</span>
                </div>
                <div class="table-wrap"><table>
                    <thead><tr>
                        <th>Risk</th><th>Asset</th><th class="center">L × I</th><th>Inherent</th><th>Residual</th>
                        <th>Reduction</th><th class="num">SLE (EGP)</th><th class="num">ALE (EGP)</th>
                        <th class="num">P(≥1)</th><th class="num">MC P90</th>
                    </tr></thead>
                    <tbody id="risk-tbody">
                        ${riskRowsHtml(risk)}
                        <tr id="risk-empty-row" hidden><td colspan="10" class="text-muted">No risks match the current search or band filter.</td></tr>
                    </tbody>
                </table></div>
            </div>

            ${controlSelectionHtml(risk)}
        </div>`;
        return html;
    }

    function filterRiskRows() {
        const searchEl = document.getElementById('risk-search');
        const bandEl = document.getElementById('risk-filter');
        const q = (searchEl && searchEl.value ? searchEl.value : '').trim().toLowerCase();
        const band = bandEl ? bandEl.value : '';
        const rows = document.querySelectorAll('#risk-tbody tr[data-risk-row]');
        let shown = 0;
        rows.forEach(row => {
            const matchesQ = !q || (row.dataset.search || '').includes(q);
            const matchesBand = !band || row.dataset.band === band;
            const show = matchesQ && matchesBand;
            row.hidden = !show;
            if (show) shown += 1;
        });
        const countEl = document.getElementById('risk-shown-count');
        if (countEl) countEl.textContent = String(shown);
        const emptyRow = document.getElementById('risk-empty-row');
        if (emptyRow) emptyRow.hidden = shown !== 0;
    }

    function setupRiskFilters() {
        const searchEl = document.getElementById('risk-search');
        const bandEl = document.getElementById('risk-filter');
        if (searchEl) searchEl.addEventListener('input', filterRiskRows);
        if (bandEl) bandEl.addEventListener('change', filterRiskRows);
        const budgetEl = document.getElementById('budget-input');
        if (budgetEl) {
            budgetEl.addEventListener('keydown', (ev) => {
                if (ev.key === 'Enter') {
                    ev.preventDefault();
                    const btn = document.querySelector('[data-action="apply-budget"]');
                    if (btn) btn.click();
                }
            });
        }
    }

    async function runAnalyze(btn) {
        setBusy(btn, true);
        try {
            await api('/api/analyze', { method: 'POST' });
            await refresh();
            showToast('Risk engine, compliance mappings, policy pack and access tests are ready.', 'success', 'Stage 2 complete');
            if (currentRoute() === 'risk') await route();
            else go('risk');
        } finally {
            setBusy(btn, false);
        }
    }

    async function applyBudget(btn) {
        const input = document.getElementById('budget-input');
        if (!input) return;
        const raw = input.value.trim();
        if (raw === '') {
            showToast('Enter a control budget in EGP.', 'warning', 'Budget required');
            input.focus();
            return;
        }
        const value = Number(raw);
        const maxBudget = (META && (META.max_budget_egp || (META.limits && META.limits.max_budget_egp))) || 100000000;
        if (!Number.isFinite(value) || value < 0) {
            showToast('Enter a non-negative number for the budget.', 'warning', 'Invalid budget');
            input.focus();
            return;
        }
        if (value > maxBudget) {
            showToast(`Budget cannot exceed ${money(maxBudget)}.`, 'warning', 'Budget too large');
            input.focus();
            return;
        }
        setBusy(btn, true);
        try {
            const res = await api('/api/budget', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ budget_egp: value }),
            });
            await refresh();
            const sel = (res && res.control_selection) || {};
            showToast(
                `Budget set to ${money(value)} · ${sel.chosen_count ?? 0} controls selected (${money(sel.total_cost ?? 0)} committed).`,
                'success',
                'Budget updated'
            );
            if (currentRoute() === 'risk') await route();
            else go('risk');
        } finally {
            setBusy(btn, false);
        }
    }

    // ---------------------------------------------------------------------
    // Stage 3: compliance mapping
    // ---------------------------------------------------------------------
    function renderCompliance() {
        const comp = STATE.compliance;
        if (!comp) {
            return ctaCard({
                iconName: 'badge-check',
                title: 'Compliance mapping not generated yet',
                text: 'Run the deterministic risk engine in Stage 2 to map selected controls to ISO/IEC 27001:2022, NIST CSF 2.0 and Egyptian PDPL requirements.',
                actionLabel: 'Go to risk engine',
                actionRoute: 'risk',
            });
        }
        const grouped = comp.grouped || {};
        const frameworks = Object.keys(grouped).map(id => ({ id, fw: grouped[id] }));
        const maxCount = Math.max(1, ...frameworks.map(f => Number(f.fw.mapping_count) || 0));
        const controls = new Set();
        frameworks.forEach(f => {
            (f.fw.mappings || []).forEach(m => { if (m.control_id) controls.add(m.control_id); });
        });
        const total = Number(comp.total_mappings) || frameworks.reduce((s, f) => s + (f.fw.mapping_count || 0), 0);

        const summaryCards = frameworks.map(f => {
            const count = Number(f.fw.mapping_count) || 0;
            const width = Math.round((count / maxCount) * 100);
            return `<div class="metric-card neutral">
                <div class="metric-head">${icon('badge-check')} ${esc(f.fw.short || f.fw.framework)}</div>
                <div class="metric-value">${count}</div>
                <div class="metric-label">${esc(f.fw.framework)}</div>
                <div class="meter mt-8"><span style="width:${width}%"></span></div>
            </div>`;
        }).join('');

        const blocks = frameworks.map(f => {
            const fw = f.fw;
            const mappings = fw.mappings || [];
            const rows = mappings.map(m => {
                const search = [
                    m.requirement, m.requirement_title, m.control_id, m.control_name,
                    (m.risk_ids || []).join(' '), (m.risk_titles || []).join(' '), m.evidence,
                ].filter(Boolean).join(' ').toLowerCase();
                const riskIds = Array.isArray(m.risk_ids) ? m.risk_ids : [];
                const riskTitles = Array.isArray(m.risk_titles) ? m.risk_titles : [];
                return `<tr data-comp-row data-search="${esc(search)}">
                    <td><span class="badge badge-framework">${esc(m.requirement)}</span></td>
                    <td>${esc(m.requirement_title || '')}</td>
                    <td><div class="cell-strong">${esc(m.control_name || '')}</div><div class="table-sub mono">${esc(m.control_id || '')}</div></td>
                    <td>
                        <div class="tag-list">${riskIds.map(id => `<span class="tag tag-strong">${esc(id)}</span>`).join('')}</div>
                        ${riskTitles.length ? `<div class="table-sub">${esc(riskTitles.join(', '))}</div>` : ''}
                    </td>
                    <td><span class="text-muted text-sm">${esc(m.evidence || '')}</span></td>
                </tr>`;
            }).join('');
            return `<div class="framework-card" data-fw-block="${esc(f.id)}">
                <div class="framework-head">
                    <div>
                        <div class="framework-name">${esc(fw.framework || f.id)}</div>
                        <div class="hint" style="margin:2px 0 0">${esc(fw.source || '')}</div>
                    </div>
                    <div class="flex">
                        <span class="badge badge-framework">${esc(fw.mapping_count ?? mappings.length)} mappings</span>
                    </div>
                </div>
                <div class="table-wrap"><table>
                    <thead><tr><th>Requirement</th><th>Title</th><th>Control</th><th>Risks</th><th>Evidence</th></tr></thead>
                    <tbody>${rows}</tbody>
                </table></div>
            </div>`;
        }).join('');

        const fwOptions = frameworks.map(f =>
            `<option value="${esc(f.id)}">${esc(f.fw.short || f.fw.framework || f.id)}</option>`
        ).join('');

        return `<div class="stack">
            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('badge-check')} Compliance mapping</h2>
                        <p class="card-subtitle">Traceable, deterministic mappings across the three supported frameworks: ISO/IEC 27001:2022, NIST CSF 2.0 and Egyptian PDPL (Law 151/2020).</p>
                    </div>
                    <div class="flex">${badge(`${total} mappings`, 'framework')}</div>
                </div>
                <div class="metrics-grid">
                    <div class="metric-card neutral">
                        <div class="metric-head">${icon('layers')} Total mappings</div>
                        <div class="metric-value">${total}</div>
                        <div class="metric-label">Requirement ↔ control links</div>
                    </div>
                    <div class="metric-card neutral">
                        <div class="metric-head">${icon('badge-check')} Frameworks</div>
                        <div class="metric-value">${frameworks.length}</div>
                        <div class="metric-label">Supported standards</div>
                    </div>
                    <div class="metric-card low">
                        <div class="metric-head">${icon('shield')} Mapped controls</div>
                        <div class="metric-value">${controls.size}</div>
                        <div class="metric-label">Chosen controls referenced</div>
                    </div>
                </div>
                <div class="grid-3 mt-16">${summaryCards}</div>
                <div class="callout info mt-16">${icon('info')}<div>Mappings provide audit traceability from selected controls to framework requirements. They are not a certification or legal opinion.</div></div>
            </div>

            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('file-text')} Mappings by framework</h2>
                        <p class="card-subtitle">Filter by requirement, control, risk or evidence.</p>
                    </div>
                    <div class="flex"><span class="hint" style="margin:0"><b id="compliance-shown">${total}</b> of ${total} mappings</span></div>
                </div>
                <div class="table-toolbar">
                    <div class="search-box">
                        ${icon('search')}
                        <input type="search" id="compliance-search" placeholder="Filter mappings…" aria-label="Filter compliance mappings">
                    </div>
                    <select id="compliance-fw" class="filter-select" aria-label="Filter by framework">
                        <option value="">All frameworks</option>
                        ${fwOptions}
                    </select>
                </div>
                <div id="compliance-empty" class="callout" hidden>${icon('info')}<div>No mappings match the current filter.</div></div>
                <div class="stack-sm">${blocks}</div>
            </div>
        </div>`;
    }

    function filterCompliance() {
        const searchEl = document.getElementById('compliance-search');
        const fwEl = document.getElementById('compliance-fw');
        const q = (searchEl && searchEl.value ? searchEl.value : '').trim().toLowerCase();
        const fw = fwEl ? fwEl.value : '';
        let totalShown = 0;
        document.querySelectorAll('[data-fw-block]').forEach(block => {
            const fwMatch = !fw || block.dataset.fwBlock === fw;
            if (!fwMatch) {
                block.hidden = true;
                return;
            }
            let shown = 0;
            block.querySelectorAll('tr[data-comp-row]').forEach(row => {
                const matches = !q || (row.dataset.search || '').includes(q);
                row.hidden = !matches;
                if (matches) shown += 1;
            });
            totalShown += shown;
            block.hidden = !!q && shown === 0;
        });
        const shownEl = document.getElementById('compliance-shown');
        if (shownEl) shownEl.textContent = String(totalShown);
        const emptyEl = document.getElementById('compliance-empty');
        if (emptyEl) emptyEl.hidden = totalShown !== 0;
    }

    function setupComplianceFilter() {
        const searchEl = document.getElementById('compliance-search');
        const fwEl = document.getElementById('compliance-fw');
        if (searchEl) searchEl.addEventListener('input', filterCompliance);
        if (fwEl) fwEl.addEventListener('change', filterCompliance);
    }

    // ---------------------------------------------------------------------
    // Stage 4: policy pack
    // ---------------------------------------------------------------------
    function policyDocHtml(d, idx) {
        const status = d.review_status || 'Draft';
        const statusCls = status === 'Approved' ? 'approved' : status === 'Reviewed' ? 'reviewed' : 'draft';
        const statements = d.policy_statements || [];
        const kpis = d.kpis || [];
        const refs = d.references || [];
        const relRisks = d.related_risks || [];
        const relControls = d.related_controls || [];
        const search = [
            d.id, d.title, d.type, d.owner, d.scope, d.version,
            statements.join(' '), refs.join(' '), relRisks.join(' '), relControls.join(' '),
            kpis.map(k => `${k.name || ''} ${k.target || ''}`).join(' '),
        ].filter(Boolean).join(' ').toLowerCase();

        const statementsHtml = statements.length
            ? `<ul class="statement-list">${statements.map(s => `<li>${esc(s)}</li>`).join('')}</ul>`
            : '<p class="hint">No statements recorded.</p>';
        const tags = (arr, cls) => arr.length
            ? `<div class="tag-list">${arr.map(x => `<span class="tag${cls ? ' ' + cls : ''}">${esc(x)}</span>`).join('')}</div>`
            : '<span class="text-muted text-sm">None</span>';
        const kpiRows = kpis.map(k => `<tr><td>${esc(k.name || '')}</td><td>${esc(k.target || '')}</td></tr>`).join('');
        const kpiHtml = kpis.length
            ? `<div class="table-wrap"><table><thead><tr><th>KPI</th><th>Target</th></tr></thead><tbody>${kpiRows}</tbody></table></div>`
            : '<p class="hint">No KPIs defined.</p>';

        return `<article class="policy-card" data-policy-card data-status="${esc(status)}" data-search="${esc(search)}">
            <div class="policy-head">
                <div>
                    <div class="policy-id">${esc(d.id)} · v${esc(d.version || '1.0')}</div>
                    <div class="policy-title">${esc(d.title || '')}</div>
                    <div class="policy-meta">
                        ${badge(d.type || 'Policy', 'neutral')}
                        ${badge(status, statusCls)}
                        <span class="hint" style="margin:0">${icon('users', 'icon-sm')} Owner: ${esc(d.owner || '—')}</span>
                    </div>
                </div>
            </div>
            <div class="policy-body">
                <p class="policy-scope">${esc(d.scope || '')}</p>
                <details class="fold"${idx === 0 ? ' open' : ''}>
                    <summary>
                        ${icon('file-text')}
                        <span>Policy content</span>
                        <span class="badge badge-neutral">${statements.length} statements</span>
                        <span class="fold-chevron">${icon('chevron-down')}</span>
                    </summary>
                    <div class="fold-body">
                        <div class="section-title">Policy statements</div>
                        ${statementsHtml}
                        <div class="grid-2 mt-16">
                            <div>
                                <div class="section-title">${icon('activity')} Related risks</div>
                                ${tags(relRisks, 'tag-strong')}
                            </div>
                            <div>
                                <div class="section-title">${icon('shield')} Related controls</div>
                                ${tags(relControls, 'tag-strong')}
                            </div>
                        </div>
                        <div class="mt-16">
                            <div class="section-title">${icon('badge-check')} ISO / NIST / PDPL references</div>
                            ${tags(refs)}
                        </div>
                        <div class="mt-16">
                            <div class="section-title">${icon('activity')} KPIs</div>
                            ${kpiHtml}
                        </div>
                    </div>
                </details>
                <div class="policy-actions">
                    <button type="button" class="btn btn-sm btn-secondary" data-action="set-policy-status" data-doc-id="${esc(d.id)}" data-status="Reviewed"${status === 'Reviewed' ? ' disabled' : ''}>${icon('check')} Mark reviewed</button>
                    <button type="button" class="btn btn-sm btn-success" data-action="set-policy-status" data-doc-id="${esc(d.id)}" data-status="Approved"${status === 'Approved' ? ' disabled' : ''}>${icon('badge-check')} Approve</button>
                    <button type="button" class="btn btn-sm btn-warning" data-action="set-policy-status" data-doc-id="${esc(d.id)}" data-status="Draft"${status === 'Draft' ? ' disabled' : ''}>${icon('refresh')} Reset to draft</button>
                </div>
            </div>
        </article>`;
    }

    function renderPolicy() {
        const pack = STATE.policy;
        if (!pack) {
            return ctaCard({
                iconName: 'file-text',
                title: 'Policy pack not generated yet',
                text: 'Run the deterministic risk engine in Stage 2 to generate tailored policies with review status, references and KPIs.',
                actionLabel: 'Go to risk engine',
                actionRoute: 'risk',
            });
        }
        const docs = pack.documents || [];
        const count = pack.document_count ?? docs.length;
        const summary = pack.review_summary || {};
        const draft = Number(summary.Draft) || 0;
        const reviewed = Number(summary.Reviewed) || 0;
        const approved = Number(summary.Approved) || 0;
        const completed = reviewed + approved;
        const pct = count ? Math.round((completed / count) * 100) : 0;

        const docsHtml = docs.length
            ? docs.map((d, i) => policyDocHtml(d, i)).join('')
            : '<div class="callout">No policy documents were generated.</div>';

        return `<div class="stack">
            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('file-text')} Policy pack — ${esc(pack.organization || orgInfo().name || 'Organization')}</h2>
                        <p class="card-subtitle">Generated ${esc(formatDate(pack.generated_at))}${pack.generated_at ? ' · ' : ''}human review status: Draft → Reviewed → Approved.</p>
                    </div>
                    <div class="flex">
                        ${badge(`${count} documents`, 'neutral')}
                        <a class="btn btn-sm btn-secondary" href="#/access">${icon('download')} Export pack</a>
                    </div>
                </div>
                <div class="metrics-grid cols-4">
                    <div class="metric-card neutral">
                        <div class="metric-head">${icon('layers')} Documents</div>
                        <div class="metric-value">${count}</div>
                        <div class="metric-label">Generated policies</div>
                    </div>
                    <div class="metric-card moderate">
                        <div class="metric-head">Draft</div>
                        <div class="metric-value">${draft}</div>
                        <div class="metric-label">Awaiting review</div>
                    </div>
                    <div class="metric-card neutral">
                        <div class="metric-head">Reviewed</div>
                        <div class="metric-value">${reviewed}</div>
                        <div class="metric-label">Checked by owner</div>
                    </div>
                    <div class="metric-card low">
                        <div class="metric-head">${icon('badge-check')} Approved</div>
                        <div class="metric-value">${approved}</div>
                        <div class="metric-label">Ready to publish</div>
                    </div>
                </div>
                <div class="meter-row mt-16">
                    <span>Review progress</span>
                    <div class="meter success"><span style="width:${pct}%"></span></div>
                    <b>${completed}/${count}</b>
                </div>
            </div>

            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('book')} Policy documents</h2>
                        <p class="card-subtitle">Expand a document to see its statements, references and KPIs. Search matches all content.</p>
                    </div>
                    <div class="flex"><span class="hint" style="margin:0"><b id="policy-shown-count">${docs.length}</b> of ${docs.length} documents</span></div>
                </div>
                <div class="table-toolbar">
                    <div class="search-box">
                        ${icon('search')}
                        <input type="search" id="policy-search" placeholder="Search policy documents…" aria-label="Search policy documents">
                    </div>
                    <select id="policy-status-filter" class="filter-select" aria-label="Filter by review status">
                        <option value="">All statuses</option>
                        <option value="Draft">Draft</option>
                        <option value="Reviewed">Reviewed</option>
                        <option value="Approved">Approved</option>
                    </select>
                </div>
                <div id="policy-empty" class="callout" hidden>${icon('info')}<div>No policy documents match the current filter.</div></div>
                <div id="policy-list">${docsHtml}</div>
            </div>
        </div>`;
    }

    function filterPolicy() {
        const searchEl = document.getElementById('policy-search');
        const statusEl = document.getElementById('policy-status-filter');
        const q = (searchEl && searchEl.value ? searchEl.value : '').trim().toLowerCase();
        const status = statusEl ? statusEl.value : '';
        const cards = document.querySelectorAll('[data-policy-card]');
        let shown = 0;
        cards.forEach(card => {
            const matchesQ = !q || (card.dataset.search || '').includes(q);
            const matchesStatus = !status || card.dataset.status === status;
            const visible = matchesQ && matchesStatus;
            card.hidden = !visible;
            if (visible) shown += 1;
        });
        const countEl = document.getElementById('policy-shown-count');
        if (countEl) countEl.textContent = String(shown);
        const emptyEl = document.getElementById('policy-empty');
        if (emptyEl) emptyEl.hidden = shown !== 0;
    }

    function setupPolicyFilter() {
        const searchEl = document.getElementById('policy-search');
        const statusEl = document.getElementById('policy-status-filter');
        if (searchEl) searchEl.addEventListener('input', filterPolicy);
        if (statusEl) statusEl.addEventListener('change', filterPolicy);
    }

    async function setPolicyStatus(docId, status, btn) {
        if (!docId || !status) return;
        setBusy(btn, true);
        try {
            await api(`/api/policy/${encodeURIComponent(docId)}/status`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ status }),
            });
            await refresh();
            showToast(`${docId} marked as ${status}.`, 'success', 'Review status updated');
            if (currentRoute() === 'policy') await route();
            else go('policy');
        } finally {
            setBusy(btn, false);
        }
    }

    // ---------------------------------------------------------------------
    // Stage 5: access tests, incident, quiz & exports
    // ---------------------------------------------------------------------
    function accessMatrixHtml(acc) {
        const matrix = accessMatrix || acc.matrix || {};
        const roles = Array.isArray(acc.roles) && acc.roles.length
            ? acc.roles : Object.keys(matrix);
        const resources = Array.isArray(acc.resources) && acc.resources.length
            ? acc.resources : [];
        const perms = Array.isArray(acc.permissions) && acc.permissions.length
            ? acc.permissions : ['read', 'write', 'modify', 'delete', 'approve'];

        const head = `<tr><th scope="col">Resource</th>${roles.map(role =>
            `<th scope="col">${esc(role)}</th>`).join('')}</tr>`;

        const body = resources.map(resource => {
            const cells = roles.map(role => {
                const cell = (matrix[role] && matrix[role][resource]) || {};
                const group = perms.map(perm => {
                    const on = !!cell[perm];
                    const letter = PERM_LETTERS[perm] || String(perm).charAt(0).toUpperCase();
                    const label = `${PERM_NAMES[perm] || perm} · ${role} on ${resource}`;
                    return `<button type="button" class="perm-btn" data-action="toggle-perm"
                        data-role="${esc(role)}" data-resource="${esc(resource)}" data-perm="${esc(perm)}"
                        aria-pressed="${on ? 'true' : 'false'}"
                        aria-label="${esc(label)}"
                        title="${esc(label)}">${esc(letter)}</button>`;
                }).join('');
                return `<td><span class="perm-group">${group}</span></td>`;
            }).join('');
            return `<tr>
                <th scope="row" style="text-transform:none;font-size:12.5px;letter-spacing:0;background:var(--surface)">${esc(resource)}</th>
                ${cells}
            </tr>`;
        }).join('');

        const legend = perms.map(perm =>
            `<span><b>${esc(PERM_LETTERS[perm] || String(perm).charAt(0).toUpperCase())}</b> ${esc(PERM_NAMES[perm] || perm)}</span>`
        ).join('');

        return `<div class="table-wrap">
            <table class="access-table">
                <thead>${head}</thead>
                <tbody>${body}</tbody>
            </table>
        </div>
        <div class="perm-legend">${legend}</div>
        <p class="hint mt-12">Click any permission to toggle it. The six access tests re-run automatically against the deterministic rule engine.</p>`;
    }

    function testsGridHtml(acc) {
        const tests = Array.isArray(acc && acc.tests) ? acc.tests : [];
        if (!tests.length) return '<p class="hint">No access tests available.</p>';
        return tests.map(t => {
            const passed = !!t.passed;
            return `<div class="test-card">
                <span class="test-icon ${passed ? 'pass' : 'fail'}">${icon(passed ? 'check' : 'x')}</span>
                <div>
                    <div class="test-name">${esc(t.id || '')}${t.id ? ' · ' : ''}${esc(t.name || '')}</div>
                    <div class="test-detail">${esc(t.detail || '')}</div>
                </div>
            </div>`;
        }).join('');
    }

    function incidentHtml(incident) {
        if (!incident || typeof incident !== 'object') {
            return '<p class="hint">No incident exercise available.</p>';
        }
        const events = Array.isArray(incident.events) ? incident.events : [];
        const timeline = events.length
            ? `<ul class="timeline">${events.map(ev => `<li>
                <div><span class="time">${esc(ev.time || '')}</span><span class="phase">${esc(ev.phase || '')}</span></div>
                <span class="action">${esc(ev.action || '')}</span>
                <span class="owner">Owner: ${esc(ev.owner || '—')}</span>
            </li>`).join('')}</ul>`
            : '<p class="hint">No incident events recorded.</p>';

        return `<div class="flex" style="flex-wrap:wrap;margin-bottom:12px">
            ${badge(incident.severity || 'Unknown', bandClass(incident.severity))}
            ${badge(incident.status || 'Unknown', 'info')}
            ${incident.is_exercise ? badge('Tabletop exercise', 'neutral') : ''}
            <span class="badge badge-neutral">${esc(incident.id || '')}</span>
        </div>
        <p class="hint mt-4">${esc(incident.title || '')}</p>
        <div class="mt-16">${timeline}</div>`;
    }

    function quizHtml(quiz) {
        if (!quiz || !Array.isArray(quiz.questions) || !quiz.questions.length) {
            return '<p class="hint">No quiz questions available.</p>';
        }
        const questions = quiz.questions.map((q, idx) => {
            const options = Array.isArray(q.options) ? q.options : [];
            const qid = String(q.id ?? (idx + 1));
            return `<div class="quiz-question">
                <div class="quiz-q-head">
                    <span class="quiz-num">${idx + 1}</span>
                    <span class="quiz-q-text">${esc(q.question || '')}</span>
                </div>
                <div class="option-list">
                    ${options.map((opt, oi) => `<label class="option-card" for="quiz-${esc(qid)}-${oi}">
                        <input type="radio" id="quiz-${esc(qid)}-${oi}" name="q-${esc(qid)}" value="${oi}">
                        <span>${esc(opt)}</span>
                    </label>`).join('')}
                </div>
            </div>`;
        }).join('');
        return `<form id="quiz-form" novalidate>
            ${questions}
            <div class="flex mt-16">
                <button type="submit" class="btn" data-action="submit-quiz">${icon('check')} Submit answers</button>
                <span class="hint" style="margin:0">${quiz.questions.length} questions · 60% to pass</span>
            </div>
        </form>
        <div id="quiz-result" class="mt-16"></div>`;
    }

    function exportsHtml() {
        const groups = [
            {
                title: 'Policy pack',
                iconName: 'file-text',
                items: [
                    { kind: 'policy_pack', fmt: 'docx', name: 'Policy pack', label: 'Word document' },
                    { kind: 'policy_pack', fmt: 'pdf', name: 'Policy pack', label: 'Print-ready PDF' },
                    { kind: 'policy_pack', fmt: 'json', name: 'Policy pack', label: 'Structured JSON' },
                ],
            },
            {
                title: 'Risk register',
                iconName: 'activity',
                items: [
                    { kind: 'risk_register', fmt: 'xlsx', name: 'Risk register', label: 'Excel workbook' },
                    { kind: 'risk_register', fmt: 'json', name: 'Risk register', label: 'Structured JSON' },
                ],
            },
            {
                title: 'Final report',
                iconName: 'shield',
                items: [
                    { kind: 'final_report', fmt: 'pdf', name: 'Final report', label: 'Full pipeline report (PDF)' },
                    { kind: 'final_report', fmt: 'docx', name: 'Final report', label: 'Full pipeline report (Word)' },
                    { kind: 'final_report', fmt: 'json', name: 'Final report', label: 'Full pipeline state (JSON)' },
                ],
            },
        ];
        return groups.map(g => `<div class="export-group">
            <div class="export-group-title">${esc(g.title)}</div>
            <div class="export-grid">
                ${g.items.map(it => `<a class="export-card" href="/api/export/${esc(it.kind)}/${esc(it.fmt)}" download>
                    <span class="export-icon">${icon('download')}</span>
                    <span>
                        <span class="export-name" style="display:block">${esc(it.name)}</span>
                        <span class="export-fmt">.${esc(it.fmt)} · ${esc(it.label)}</span>
                    </span>
                </a>`).join('')}
            </div>
        </div>`).join('');
    }

    function renderAccess() {
        const acc = STATE.access;
        if (!acc) {
            return ctaCard({
                iconName: 'key',
                title: 'Access tests and exports not generated yet',
                text: 'Run the deterministic risk engine in Stage 2 to build the editable access-control matrix, incident timeline, awareness quiz and downloadable deliverables.',
                actionLabel: 'Go to risk engine',
                actionRoute: 'risk',
            });
        }

        accessMatrix = JSON.parse(JSON.stringify(acc.matrix || {}));
        const testsPassed = Number(acc.tests_passed) || 0;
        const testsTotal = Number(acc.tests_total) || (Array.isArray(acc.tests) ? acc.tests.length : 0);
        const allPassed = testsTotal > 0 && testsPassed === testsTotal;
        const rules = Array.isArray(acc.rules) ? acc.rules : [];
        const rulesHtml = rules.length
            ? `<ul class="rules-list">${rules.map(r =>
                `<li><b>${esc(r.name || r.id || 'Rule')}:</b> ${esc(r.description || '')}</li>`
            ).join('')}</ul>`
            : '<p class="hint">No access rules recorded.</p>';

        return `<div class="stack">
            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('key')} Access control matrix</h2>
                        <p class="card-subtitle">Roles × resources × permissions. Toggling a permission updates the matrix and re-runs all automated access tests.</p>
                    </div>
                    <div class="flex">
                        ${badge(`${acc.roles ? acc.roles.length : 0} roles`, 'neutral')}
                        ${badge(`${acc.resources ? acc.resources.length : 0} resources`, 'neutral')}
                    </div>
                </div>
                ${accessMatrixHtml(acc)}
                <div class="card-section">
                    <div class="section-title">${icon('shield')} Access logic rules</div>
                    ${rulesHtml}
                </div>
            </div>

            <div class="card" id="access-tests-card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('badge-check')} Automated access tests</h2>
                        <p class="card-subtitle">Six deterministic assertions evaluated against the current matrix.</p>
                    </div>
                    <div class="flex">
                        <span class="badge ${allPassed ? 'badge-approved' : 'badge-failed'}" id="access-tests-count">${testsPassed}/${testsTotal} passed</span>
                    </div>
                </div>
                <div class="callout ${allPassed ? 'success' : 'warning'}" id="access-tests-callout">
                    ${icon(allPassed ? 'check' : 'alert')}
                    <div>${allPassed
                        ? '<b>All access control tests pass.</b> The matrix satisfies the least-privilege and separation-of-duties rules.'
                        : `<b>${testsTotal - testsPassed} access test(s) failing.</b> Review the failing assertions below and adjust the permission matrix.`}</div>
                </div>
                <div class="tests-grid mt-16" id="access-tests">${testsGridHtml(acc)}</div>
            </div>

            <div class="grid-2">
                <div class="card">
                    <div class="card-header">
                        <div>
                            <h2 class="card-title">${icon('alert')} Incident response exercise</h2>
                            <p class="card-subtitle">Mock incident timeline mapped to detect, contain, recover and PDPL notification duties.</p>
                        </div>
                    </div>
                    ${incidentHtml(acc.incident)}
                </div>
                <div class="card">
                    <div class="card-header">
                        <div>
                            <h2 class="card-title">${icon('users')} Security awareness quiz</h2>
                            <p class="card-subtitle">${esc((acc.quiz && acc.quiz.title) || 'Security Awareness Quiz')} · immediate feedback and explanations.</p>
                        </div>
                    </div>
                    ${quizHtml(acc.quiz)}
                </div>
            </div>

            <div class="card">
                <div class="card-header">
                    <div>
                        <h2 class="card-title">${icon('download')} Export deliverables</h2>
                        <p class="card-subtitle">Download generated artefacts in document, spreadsheet or structured JSON format.</p>
                    </div>
                </div>
                ${exportsHtml()}
            </div>
        </div>`;
    }

    function updateAccessTestsUi() {
        const acc = STATE.access || {};
        const passed = Number(acc.tests_passed) || 0;
        const total = Number(acc.tests_total) || (Array.isArray(acc.tests) ? acc.tests.length : 0);
        const allPassed = total > 0 && passed === total;
        const countEl = document.getElementById('access-tests-count');
        if (countEl) {
            countEl.textContent = `${passed}/${total} passed`;
            countEl.className = `badge ${allPassed ? 'badge-approved' : 'badge-failed'}`;
        }
        const callout = document.getElementById('access-tests-callout');
        if (callout) {
            callout.className = `callout ${allPassed ? 'success' : 'warning'}`;
            callout.innerHTML = `${icon(allPassed ? 'check' : 'alert')}<div>${allPassed
                ? '<b>All access control tests pass.</b> The matrix satisfies the least-privilege and separation-of-duties rules.'
                : `<b>${total - passed} access test(s) failing.</b> Review the failing assertions and adjust the permission matrix.`}</div>`;
        }
        const testsEl = document.getElementById('access-tests');
        if (testsEl) testsEl.innerHTML = testsGridHtml(acc);
    }

    async function togglePerm(btn) {
        if (!btn || !STATE.access) return;
        const role = btn.dataset.role;
        const resource = btn.dataset.resource;
        const perm = btn.dataset.perm;
        if (!role || !resource || !perm) return;
        const previous = btn.getAttribute('aria-pressed') === 'true';
        const next = !previous;
        if (!accessMatrix) accessMatrix = JSON.parse(JSON.stringify(STATE.access.matrix || {}));
        if (!accessMatrix[role]) accessMatrix[role] = {};
        if (!accessMatrix[role][resource]) accessMatrix[role][resource] = {};
        accessMatrix[role][resource][perm] = next;
        btn.setAttribute('aria-pressed', next ? 'true' : 'false');
        btn.classList.add('is-loading');
        try {
            const res = await api('/api/access/matrix', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ matrix: accessMatrix }),
            });
            if (res && res.matrix) {
                STATE.access.matrix = res.matrix;
                accessMatrix = JSON.parse(JSON.stringify(res.matrix));
                const actual = !!(res.matrix[role] && res.matrix[role][resource] && res.matrix[role][resource][perm]);
                btn.setAttribute('aria-pressed', actual ? 'true' : 'false');
            }
            if (res && Array.isArray(res.tests)) STATE.access.tests = res.tests;
            if (res && res.tests_passed !== undefined) {
                STATE.access.tests_passed = res.tests_passed;
                STATE.access.tests_total = Array.isArray(STATE.access.tests)
                    ? STATE.access.tests.length
                    : Number(STATE.access.tests_total) || 0;
            }
            updateAccessTestsUi();
            const acc = STATE.access;
            if (Number(acc.tests_total) > 0 && Number(acc.tests_passed) === Number(acc.tests_total)) {
                showToast('Permission updated — all access tests pass.', 'success');
            }
        } catch (e) {
            accessMatrix[role][resource][perm] = previous;
            btn.setAttribute('aria-pressed', previous ? 'true' : 'false');
            throw e;
        } finally {
            btn.classList.remove('is-loading');
        }
    }

    function renderQuizResult(result) {
        const box = document.getElementById('quiz-result');
        if (!box) return;
        const quiz = (STATE.access && STATE.access.quiz) || {};
        const questions = Array.isArray(quiz.questions) ? quiz.questions : [];
        const results = Array.isArray(result && result.results) ? result.results : [];
        const byId = new Map(results.map(r => [String(r.question_id), r]));
        const passed = !!(result && result.passed);
        const score = Number(result && result.score) || 0;
        const total = Number(result && result.total) || questions.length;
        const percent = Number(result && result.percent) || 0;

        const items = questions.map((q, idx) => {
            const r = byId.get(String(q.id)) || {};
            const options = Array.isArray(q.options) ? q.options : [];
            const selectedIdx = Number.isInteger(Number(r.selected)) && r.selected !== null && r.selected !== ''
                ? Number(r.selected) : null;
            const selectedText = selectedIdx !== null && options[selectedIdx] !== undefined
                ? options[selectedIdx] : 'Not answered';
            const correctIdx = Number.isInteger(Number(r.correct_index))
                ? Number(r.correct_index) : Number(q.correct_index);
            const correctText = options[correctIdx] !== undefined ? options[correctIdx] : '';
            const correct = !!r.correct;
            return `<div class="test-card">
                <span class="test-icon ${correct ? 'pass' : 'fail'}">${icon(correct ? 'check' : 'x')}</span>
                <div>
                    <div class="test-name">${idx + 1}. ${esc(q.question || '')}</div>
                    <div class="test-detail">Your answer: <b>${esc(selectedText)}</b>${correct ? '' : ` · Correct answer: <b>${esc(correctText)}</b>`}</div>
                    <div class="test-detail">${esc(r.explanation || q.explanation || '')}</div>
                </div>
            </div>`;
        }).join('');

        box.innerHTML = `<div class="callout ${passed ? 'success' : 'warning'}">
                ${icon(passed ? 'check' : 'alert')}
                <div><b>Score: ${score}/${total} (${esc(percent)}%) — ${passed ? 'Passed' : 'Not passed yet'}.</b>
                <div class="text-sm mt-4">${passed ? 'Nice work — you met the 60% threshold.' : 'Review the explanations below and try again.'}</div></div>
            </div>
            <div class="stack-sm mt-12">${items}</div>`;
    }

    async function submitQuiz(btn) {
        const form = document.getElementById('quiz-form');
        const quiz = (STATE.access && STATE.access.quiz) || {};
        const questions = Array.isArray(quiz.questions) ? quiz.questions : [];
        if (!form || !questions.length) return;
        const answers = {};
        questions.forEach(q => {
            const checked = form.querySelector(`input[name="q-${String(q.id)}"]:checked`);
            if (checked) answers[String(q.id)] = Number(checked.value);
        });
        if (!Object.keys(answers).length) {
            showToast('Select at least one answer before submitting.', 'warning', 'No answers selected');
            return;
        }
        setBusy(btn, true);
        try {
            const result = await api('/api/quiz/submit', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ answers }),
            });
            renderQuizResult(result);
            const passed = !!(result && result.passed);
            showToast(
                `You scored ${result.score}/${result.total} (${result.percent}%).`,
                passed ? 'success' : 'warning',
                passed ? 'Quiz passed' : 'Keep learning'
            );
        } finally {
            setBusy(btn, false);
        }
    }

    // ---------------------------------------------------------------------
    // Global actions, event delegation & init
    // ---------------------------------------------------------------------
    function toggleSidebar() {
        const sidebar = document.getElementById('sidebar');
        if (sidebar) sidebar.classList.toggle('open');
    }
    window.toggleSidebar = toggleSidebar;

    async function resetPipeline(btn) {
        const ok = window.confirm('Reset the whole pipeline? The current schema, risks, policies and access tests will be cleared.');
        if (!ok) return;
        setBusy(btn, true);
        try {
            await api('/api/reset', { method: 'POST' });
            SCENARIO_RESULT = null;
            selectedFiles = [];
            await refresh();
            showToast('Pipeline reset. Start with a scenario, sample or upload.', 'success', 'Reset complete');
            go('overview');
        } finally {
            setBusy(btn, false);
        }
    }

    function bindStaticEvents() {
        document.addEventListener('click', async (ev) => {
            const target = ev.target && ev.target.closest
                ? ev.target.closest('[data-action]')
                : null;
            if (!target) return;
            const action = target.dataset.action;
            if (!action) return;
            if (target.tagName === 'A' && action !== 'toggle-sidebar') return;
            ev.preventDefault();
            try {
                switch (action) {
                    case 'toggle-sidebar': toggleSidebar(); break;
                    case 'toggle-theme': toggleTheme(); break;
                    case 'reset': await resetPipeline(target); break;
                    case 'refresh': await route(); break;
                    case 'load-sample': await loadSample(target.dataset.sample, target); break;
                    case 'upload-files': await uploadFiles(target); break;
                    case 'clear-files': clearSelectedFiles(); break;
                    case 'remove-file': removeSelectedFile(Number(target.dataset.index)); break;
                    case 'save-schema': await saveSchema(target); break;
                    case 'approve-schema': await approveSchema(target); break;
                    case 'format-json': formatJsonEditor(); break;
                    case 'copy-json': await copyJsonEditor(); break;
                    case 'run-analyze': await runAnalyze(target); break;
                    case 'apply-budget': await applyBudget(target); break;
                    case 'set-policy-status': await setPolicyStatus(target.dataset.docId, target.dataset.status, target); break;
                    case 'run-scenario': await runScenario(target); break;
                    case 'clear-scenario': clearScenario(); break;
                    case 'use-example': useScenarioExample(Number(target.dataset.index)); break;
                    case 'apply-scenario': await applyScenario(target, target.dataset.mode || 'stage1'); break;
                    case 'submit-quiz': await submitQuiz(target); break;
                    case 'toggle-perm': await togglePerm(target); break;
                    default: break;
                }
            } catch (e) {
                showToast(e && e.message ? e.message : String(e), 'error', 'Action failed');
            }
        });

        document.addEventListener('submit', async (ev) => {
            const form = ev.target;
            if (!form || form.id !== 'quiz-form') return;
            ev.preventDefault();
            const btn = form.querySelector('[data-action="submit-quiz"]');
            try {
                await submitQuiz(btn);
            } catch (e) {
                showToast(e && e.message ? e.message : String(e), 'error', 'Could not submit quiz');
            }
        });

        document.addEventListener('keydown', (ev) => {
            if (ev.key === 'Escape') closeSidebar();
        });

        window.addEventListener('hashchange', () => { route(); });
    }

    // Compatibility globals used by older inline handlers / tests
    window.loadSample = function (name, btn) {
        return loadSample(name, btn || document.querySelector(`[data-sample="${CSS.escape ? CSS.escape(name) : name}"]`));
    };
    window.uploadFiles = function (btn) {
        return uploadFiles(btn || document.querySelector('[data-action="upload-files"]'));
    };
    window.saveSchema = function (btn) {
        return saveSchema(btn || document.querySelector('[data-action="save-schema"]'));
    };
    window.approveSchema = function (btn) {
        return approveSchema(btn || document.querySelector('[data-action="approve-schema"]'));
    };
    window.runAnalyze = function (btn) {
        return runAnalyze(btn || document.querySelector('[data-action="run-analyze"]'));
    };
    window.setBudget = function (value) {
        const input = document.getElementById('budget-input');
        if (input && value !== undefined && value !== null && typeof value !== 'object') {
            input.value = value;
        }
        return applyBudget(document.querySelector('[data-action="apply-budget"]'));
    };
    window.setPolicyStatus = function (docId, status, btn) {
        return setPolicyStatus(docId, status, btn);
    };
    window.togglePerm = function (btn) { return togglePerm(btn); };
    window.submitQuiz = function (btn) {
        return submitQuiz(btn || document.querySelector('[data-action="submit-quiz"]'));
    };

    async function init() {
        applyTheme(currentTheme());
        bindStaticEvents();
        try {
            META = await api('/api/meta');
            if (!META || typeof META !== 'object') META = {};
        } catch (e) {
            META = {};
            showToast(e.message, 'error', 'Could not load application metadata');
        }
        try {
            const aiStatus = await api('/api/ai/status');
            if (aiStatus && typeof aiStatus === 'object') {
                META.ai = Object.assign({}, META.ai || {}, aiStatus);
            }
        } catch (e) { /* meta already carries AI status */ }
        updateAiChips();
        await route();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
