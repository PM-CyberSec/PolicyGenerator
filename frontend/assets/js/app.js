/* AI Security Policy Generator & Risk Pipeline - Frontend (6-tab pipeline). */
(function () {
    'use strict';

    const API = '';

    // ---- API helper (hardened: never throws a raw JSON.parse error) ----
    async function api(path, opts) {
        const res = await fetch(API + path, opts);
        const ct = (res.headers.get('content-type') || '').toLowerCase();
        let body;
        if (ct.includes('application/json')) {
            const text = await res.text();
            try { body = text ? JSON.parse(text) : null; }
            catch (e) { throw new Error(`Invalid JSON from server (${res.status}): ${String(text).slice(0, 120)}`); }
        } else {
            const text = await res.text();
            try { body = JSON.parse(text); } catch (e) { body = text; }
        }
        if (!res.ok) {
            const detail = body && typeof body === 'object' && (body.detail || body.message)
                ? (body.detail || body.message)
                : (typeof body === 'string' ? body : '');
            throw new Error(`HTTP ${res.status}: ${detail || res.statusText}`);
        }
        return body;
    }

    // ---- Safe helpers (no [object Object] / [object HTMLSpanElement]) ----
    function esc(v) {
        if (v === null || v === undefined) return '';
        if (typeof v === 'object') { try { v = JSON.stringify(v); } catch (e) { v = String(v); } }
        return String(v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }
    function badge(text, cls) {
        const t = (text === null || text === undefined || text === '') ? 'N/A' : String(text);
        const auto = t.toLowerCase().replace(/[^a-z]+/g, '-').replace(/^-|-$/g, '');
        return `<span class="badge badge-${cls || auto}">${esc(t)}</span>`;
    }
    function pct(v) { return (v === null || v === undefined) ? 'N/A' : `${v}%`; }
    function money(v) { return (v === null || v === undefined) ? 'N/A' : `EGP ${Number(v).toLocaleString()}`; }
    function bandClass(b) { return (b || 'low').toLowerCase().replace(/[^a-z]+/g, ''); }

    // ---- Global state ----
    let STATE = {};
    let QUIZ_STATE = null;
    let accessMatrix = null;

    async function refresh() {
        try { STATE = await api('/api/state'); } catch (e) { STATE = {}; }
    }

    // ---- Router ----
    const TITLES = {
        overview: 'Pipeline Overview',
        upload: '1. Data Upload & AI Cleaning',
        risk: '2. Risk & Probability Engine',
        compliance: '3. Compliance Mapping',
        policy: '4. Policy Pack Generator',
        access: '5. Access Tests, Incident & Export',
    };
    const RENDERERS = {
        overview: renderOverview,
        upload: renderUpload,
        risk: renderRisk,
        compliance: renderCompliance,
        policy: renderPolicy,
        access: renderAccess,
    };

    function currentRoute() {
        const h = (location.hash || '#/overview').replace(/^#\//, '');
        return RENDERERS[h] ? h : 'overview';
    }

    async function route() {
        const r = currentRoute();
        document.querySelectorAll('.nav-item').forEach(n =>
            n.classList.toggle('active', n.dataset.route === r));
        document.getElementById('page-title').textContent = TITLES[r];
        const content = document.getElementById('page-content');
        content.innerHTML = '<div class="loading">Loading...</div>';
        await refresh();
        try {
            const html = await RENDERERS[r]();
            content.innerHTML = html;
            afterRender(r);
        } catch (e) {
            content.innerHTML = `<div class="card"><h2>Error</h2><p class="problem">${esc(e.message)}</p></div>`;
        }
        document.getElementById('sidebar').classList.remove('open');
    }

    function afterRender(r) {
        if (r === 'access') bindAccess();
        if (r === 'risk') bindRisk();
        if (r === 'policy') { /* review buttons use inline onclick */ }
    }

    function toast(msg) { alert(msg); }

    // ---- Overview ----
    function has(stage) { return STATE && STATE[stage]; }
    function stageDone() {
        return {
            upload: !!(STATE.schema && STATE.schema_reviewed),
            risk: !!STATE.risk,
            compliance: !!STATE.compliance,
            policy: !!STATE.policy,
            access: !!STATE.access,
        };
    }

    function renderOverview() {
        const d = stageDone();
        const org = (STATE.schema && STATE.schema.organization) || {};
        const risk = STATE.risk;
        const summary = risk ? risk.summary : {};
        const sel = risk ? risk.control_selection : {};
        const comp = STATE.compliance;
        const pol = STATE.policy;
        const acc = STATE.access;

        const steps = [
            ['1', 'Upload & Clean', d.upload],
            ['2', 'Risk Engine', d.risk],
            ['3', 'Compliance', d.compliance],
            ['4', 'Policy Pack', d.policy],
            ['5', 'Access & Export', d.access],
        ];
        let stepHtml = '<div class="steps">' + steps.map(([n, label, done]) =>
            `<div class="step ${done ? 'done' : ''}"><b>${n}.</b> ${esc(label)} ${done ? '✓' : ''}</div>`
        ).join('') + '</div>';

        let html = `<div class="card"><h2>Pipeline Overview</h2>${stepHtml}`;
        if (!STATE.schema) {
            html += `<p>Start by uploading raw organization data on the <b>Data Upload &amp; AI Cleaning</b> tab, or load one of the sample organizations.</p>
                <div class="row">
                    <div class="col"><h3>Sample Organizations</h3><div class="flex flex-wrap">`;
            html += `<button class="btn btn-secondary" onclick="loadSample('nilecart_ecommerce.json')">NileCart E-Commerce (JSON)</button>`;
            html += `<button class="btn btn-secondary" onclick="loadSample('nilecare_clinics.csv')">NileCare Clinics (CSV)</button>`;
            html += `</div><p class="hint">Switching the sample recalculates risks, controls and generates a different policy pack.</p></div></div>`;
            html += `</div>`;
            return html;
        }

        html += `<h3>Organization</h3><p><b>${esc(org.name)}</b> · ${esc(org.sector)} · ${esc(org.country)}</p>`;
        html += `<div class="metrics-grid">
            <div class="metric-card neutral"><div class="metric-value">${(STATE.schema.assets || []).length}</div><div class="metric-label">Assets</div></div>
            <div class="metric-card moderate"><div class="metric-value">${(STATE.schema.risks || []).length}</div><div class="metric-label">Risks</div></div>
            <div class="metric-card neutral"><div class="metric-value">${(STATE.schema.roles || []).length}</div><div class="metric-label">Roles</div></div>
            <div class="metric-card low"><div class="metric-value">${sel.chosen_count || 0}</div><div class="metric-label">Controls Chosen</div></div>
            <div class="metric-card high"><div class="metric-value">${comp ? comp.total_mappings : 0}</div><div class="metric-label">Compliance Mappings</div></div>
            <div class="metric-card low"><div class="metric-value">${pol ? pol.document_count : 0}</div><div class="metric-label">Policy Documents</div></div>
            <div class="metric-card ${acc && acc.tests_passed === acc.tests_total ? 'low' : 'high'}"><div class="metric-value">${acc ? acc.tests_passed + '/' + acc.tests_total : '0/0'}</div><div class="metric-label">Access Tests Passed</div></div>
        </div>`;

        if (summary.risk_count) {
            html += `<div class="row mt-16">
                <div class="col"><div class="metric-card moderate"><div class="metric-value">${summary.average_inherent_score}</div><div class="metric-label">Avg Inherent Score</div></div></div>
                <div class="col"><div class="metric-card low"><div class="metric-value">${summary.average_residual_score}</div><div class="metric-label">Avg Residual Score</div></div></div>
                <div class="col"><div class="metric-card low"><div class="metric-value">${summary.risk_reduction_percent}%</div><div class="metric-label">Risk Reduction</div></div></div>
                <div class="col"><div class="metric-card neutral"><div class="metric-value">${money(summary.total_annual_loss_expectancy)}</div><div class="metric-label">Total ALE</div></div></div>
            </div>`;
        }

        html += `<div class="flex mt-16"><button class="btn" onclick="go('upload')">Go to Stage 1</button>`;
        if (d.risk) html += `<button class="btn btn-secondary" onclick="go('risk')">View Risk Engine</button>`;
        if (d.policy) html += `<button class="btn btn-secondary" onclick="go('policy')">View Policy Pack</button>`;
        if (d.access) html += `<button class="btn btn-secondary" onclick="go('access')">View Access & Export</button>`;
        html += `</div></div>`;
        return html;
    }

    // ---- Stage 1: Upload & Cleaning ----
    async function renderUpload() {
        const clean = STATE.clean || {};
        const schema = STATE.schema;
        let html = `<div class="card"><h2>Upload Raw Data</h2>
            <p>Upload JSON, CSV, XLSX, TXT, YAML, PDF or DOCX. The AI cleaner structures the data into one unified schema (Organization, Assets, Data Flows, Roles, Risks, Budget).</p>
            <input type="file" id="file-input" multiple>
            <div class="flex mt-16"><button class="btn" onclick="uploadFiles()">Upload &amp; Clean</button>
            <button class="btn btn-secondary" onclick="loadSample('nilecart_ecommerce.json')">Load NileCart sample</button>
            <button class="btn btn-secondary" onclick="loadSample('nilecare_clinics.csv')">Load NileCare sample</button></div>
            <div id="upload-result" class="mt-16"></div>
        </div>`;

        if (schema) {
            html += `<div class="card"><h2>Cleaning Result</h2>
                <div class="metrics-grid">
                    <div class="metric-card neutral"><div class="metric-value">${esc(clean.provider || 'local')}</div><div class="metric-label">AI Provider</div></div>
                    <div class="metric-card low"><div class="metric-value">${(schema.assets || []).length}</div><div class="metric-label">Assets</div></div>
                    <div class="metric-card moderate"><div class="metric-value">${(schema.risks || []).length}</div><div class="metric-label">Risks</div></div>
                    <div class="metric-card neutral"><div class="metric-value">${(schema.roles || []).length}</div><div class="metric-label">Roles</div></div>
                    <div class="metric-card neutral"><div class="metric-value">${(schema.data_flows || []).length}</div><div class="metric-label">Data Flows</div></div>
                </div>`;
            if (clean.problems && clean.problems.length) {
                html += `<div class="mt-16"><h3>Issues to review</h3><ul>` +
                    clean.problems.map(p => `<li class="problem">${esc(p)}</li>`).join('') + `</ul></div>`;
            } else {
                html += `<p class="ok mt-16">✓ Schema looks valid. Review the data below, then approve to continue.</p>`;
            }
            html += `</div>`;

            // Org summary + editable raw JSON.
            html += `<div class="card"><h2>Organization</h2>
                <div class="row"><div class="col"><p><b>${esc(schema.organization.name)}</b></p><p class="hint">${esc(schema.organization.sector)} · ${esc(schema.organization.country)}</p></div>
                <div class="col"><label>Control Budget (EGP)</label><input type="number" id="org-budget" value="${esc(schema.budget ? schema.budget.total_egp : 30000)}"></div></div>
                <p class="hint">Edit the unified JSON if needed, then save &amp; approve.</p>
                <label>Unified JSON Schema (editable)</label>
                <textarea id="schema-editor" spellcheck="false">${esc(JSON.stringify(schema, null, 2))}</textarea>
                <div class="flex mt-16">
                    <button class="btn btn-secondary" onclick="saveSchema()">Save Schema</button>
                    <button class="btn btn-success" onclick="approveSchema()">Approve &amp; Continue to Stage 2</button>
                </div>
            </div>`;

            // Previews.
            html += schemaPreview('Assets', schema.assets, ['id', 'name', 'type', 'owner', 'department', 'classification', 'value_egp', 'criticality']);
            html += schemaPreview('Risks', schema.risks, ['id', 'title', 'asset_id', 'likelihood', 'impact', 'threat']);
            html += schemaPreview('Roles', schema.roles, ['id', 'name', 'description']);
            html += schemaPreview('Data Flows', schema.data_flows, ['id', 'name', 'source', 'destination', 'protocol']);
        }
        return html;
    }

    function schemaPreview(title, rows, cols) {
        if (!rows || !rows.length) return '';
        let h = `<div class="card"><h2>${esc(title)} (${rows.length})</h2><div class="table-wrap"><table><thead><tr>`;
        h += cols.map(c => `<th>${esc(c)}</th>`).join('') + `</tr></thead><tbody>`;
        rows.forEach(r => {
            h += `<tr>` + cols.map(c => `<td>${esc(r[c])}</td>`).join('') + `</tr>`;
        });
        h += `</tbody></table></div></div>`;
        return h;
    }

    // ---- Stage 2: Risk engine ----
    function renderRisk() {
        if (!STATE.risk) {
            return `<div class="card"><h2>Risk & Probability Engine</h2>
                <p>Approve the cleaned schema in Stage 1 first, then run the engine.</p>
                <button class="btn" onclick="runAnalyze()">Run Risk & Probability Engine</button></div>`;
        }
        const risk = STATE.risk;
        const summary = risk.summary;
        const sel = risk.control_selection;
        let html = `<div class="card"><h2>Risk & Probability Engine</h2>
            <div class="metrics-grid">
                <div class="metric-card moderate"><div class="metric-value">${summary.average_inherent_score}</div><div class="metric-label">Avg Inherent</div></div>
                <div class="metric-card low"><div class="metric-value">${summary.average_residual_score}</div><div class="metric-label">Avg Residual</div></div>
                <div class="metric-card low"><div class="metric-value">${summary.risk_reduction_percent}%</div><div class="metric-label">Risk Reduction</div></div>
                <div class="metric-card neutral"><div class="metric-value">${money(summary.total_annual_loss_expectancy)}</div><div class="metric-label">Total ALE</div></div>
            </div>
            <div class="flex mt-16"><label style="margin:0">Control Budget (EGP)</label>
                <input type="number" id="budget-input" style="width:140px" value="${esc(risk.budget_egp)}">
                <button class="btn btn-sm" onclick="setBudget()">Apply Budget</button></div>
        </div>`;

        html += riskMatrixHtml(risk.risk_matrix);
        html += riskTableHtml(risk.risks);
        html += controlSelectionHtml(sel);
        return html;
    }

    function riskMatrixHtml(matrix) {
        // matrix: rows (impact 5..1) x cols (likelihood 1..5)
        let h = `<div class="card"><h2>5×5 Risk Matrix (inherent)</h2><p class="hint">Rows = impact (5 top), columns = likelihood (1→5).</p><div class="matrix"><div class="axis"></div>`;
        for (let l = 1; l <= 5; l++) h += `<div class="axis">L${l}</div>`;
        matrix.forEach(row => {
            h += `<div class="axis">I${row[0].impact}</div>`;
            row.forEach(c => {
                h += `<div class="cell ${bandClass(c.band)}" title="L${c.likelihood}×I${c.impact}=${c.score} (${esc(c.band)})">${c.score}</div>`;
            });
        });
        h += `</div></div>`;
        return h;
    }

    function riskTableHtml(risks) {
        let h = `<div class="card"><h2>Risk Register</h2><div class="table-wrap"><table><thead><tr>
            <th>Risk</th><th>Asset</th><th>L</th><th>I</th><th>Inherent</th><th>Residual</th><th>SLE (EGP)</th><th>ALE (EGP)</th><th>P(&ge;1)</th><th>MC P90 (EGP)</th>
            </tr></thead><tbody>`;
        [...risks].sort((a, b) => b.inherent.score - a.inherent.score).forEach(r => {
            const fin = r.financial || {};
            const sle = fin.sle && fin.sle.sle;
            const ale = fin.annual_loss_expectancy;
            const p1 = r.probability && r.probability.poisson ? r.probability.poisson.probability_at_least_one : null;
            const p90 = r.probability && r.probability.monte_carlo ? r.probability.monte_carlo.ale_p90 : null;
            h += `<tr><td>${esc(r.title)}</td><td>${esc(r.asset_id)}</td><td>${esc(r.inherent.likelihood)}</td><td>${esc(r.inherent.impact)}</td>
                <td>${badge(r.inherent.score + ' ' + r.inherent.band, bandClass(r.inherent.band))}</td>
                <td>${badge(r.residual_with_chosen.score, bandClass(r.residual_with_chosen.band))}</td>
                <td>${money(sle)}</td><td>${money(ale)}</td><td>${p1 != null ? (p1 * 100).toFixed(0) + '%' : 'N/A'}</td><td>${money(p90)}</td></tr>`;
        });
        h += `</tbody></table></div></div>`;
        return h;
    }

    function controlSelectionHtml(sel) {
        let h = `<div class="card"><h2>Control Selection (within EGP ${sel.budget.toLocaleString()})</h2>
            <p>Chosen ${sel.chosen_count} controls for <b>${money(sel.total_cost)}</b> (${sel.utilization_percent}% of budget), remaining <b>${money(sel.remaining_budget)}</b>.</p>
            <div class="table-wrap"><table><thead><tr><th>ID</th><th>Control</th><th>Category</th><th>Cost (EGP)</th><th>Effectiveness</th><th>Risks Addressed</th></tr></thead><tbody>`;
        (sel.chosen || []).forEach(c => {
            h += `<tr><td>${esc(c.id)}</td><td>${esc(c.name)}<br><span class="hint">${esc(c.description)}</span></td><td>${esc(c.category)}</td>
                <td>${money(c.cost)}</td><td>${Math.round((c.effectiveness || 0) * 100)}%</td><td>${esc((c.risk_ids || []).join(', '))}</td></tr>`;
        });
        h += `</tbody></table></div></div>`;
        return h;
    }

    function bindRisk() {
        // budget input handled by inline onclick setBudget()
    }

    // ---- Stage 3: Compliance ----
    function renderCompliance() {
        if (!STATE.compliance) {
            return `<div class="card"><h2>Compliance Mapping</h2><p>Run the risk engine first (Stage 2).</p><button class="btn" onclick="go('risk')">Go to Risk Engine</button></div>`;
        }
        const comp = STATE.compliance;
        let html = `<div class="card"><h2>Compliance Mapping</h2>
            <p><b>${comp.total_mappings}</b> traceable mappings across ${Object.keys(comp.grouped).length} frameworks:
            ISO/IEC 27001:2022, NIST CSF 2.0, Egyptian PDPL (Law 151/2020).</p></div>`;
        Object.values(comp.grouped).forEach(fw => {
            html += `<div class="card"><h2>${esc(fw.framework)} <span class="badge badge-neutral">${fw.mapping_count} mappings</span></h2>
                <p class="hint">${esc(fw.source)}</p><div class="table-wrap"><table><thead><tr>
                <th>Requirement</th><th>Title</th><th>Control</th><th>Risks</th><th>Evidence</th></tr></thead><tbody>`;
            fw.mappings.forEach(m => {
                html += `<tr><td><b>${esc(m.requirement)}</b></td><td>${esc(m.requirement_title)}</td>
                    <td>${esc(m.control_name)} <span class="hint">(${esc(m.control_id)})</span></td>
                    <td>${esc((m.risk_ids || []).join(', '))}</td><td class="hint">${esc(m.evidence)}</td></tr>`;
            });
            html += `</tbody></table></div></div>`;
        });
        return html;
    }

    // ---- Stage 4: Policy pack ----
    function renderPolicy() {
        if (!STATE.policy) {
            return `<div class="card"><h2>Policy Pack Generator</h2><p>Run the risk engine first (Stage 2) to generate the policy pack.</p><button class="btn" onclick="go('risk')">Go to Risk Engine</button></div>`;
        }
        const pack = STATE.policy;
        let html = `<div class="card"><h2>Policy Pack — ${esc(pack.organization)}</h2>
            <div class="metrics-grid">
                <div class="metric-card neutral"><div class="metric-value">${pack.document_count}</div><div class="metric-label">Documents</div></div>
                <div class="metric-card moderate"><div class="metric-value">${pack.review_summary.Draft}</div><div class="metric-label">Draft</div></div>
                <div class="metric-card low"><div class="metric-value">${pack.review_summary.Reviewed}</div><div class="metric-label">Reviewed</div></div>
                <div class="metric-card low"><div class="metric-value">${pack.review_summary.Approved}</div><div class="metric-label">Approved</div></div>
            </div>
            <p class="hint mt-16">Each document has a human review status: Draft → Reviewed → Approved.</p></div>`;

        pack.documents.forEach(d => {
            html += `<div class="card"><h2>${esc(d.id)} — ${esc(d.title)}</h2>
                <div class="flex flex-wrap mb-12">
                    ${badge(d.type, 'neutral')} ${badge(d.review_status, d.review_status === 'Approved' ? 'approved' : (d.review_status === 'Reviewed' ? 'reviewed' : 'draft'))}
                    <span class="hint">Owner: ${esc(d.owner)}</span>
                </div>
                <p><b>Scope:</b> ${esc(d.scope)}</p>
                <h3>Policy Statements</h3><ul>${(d.policy_statements || []).map(s => `<li>${esc(s)}</li>`).join('')}</ul>
                <div class="row">
                    <div class="col"><h3>Related Risks</h3><p class="hint">${esc((d.related_risks || []).join(', ')) || 'None'}</p></div>
                    <div class="col"><h3>Related Controls</h3><p class="hint">${esc((d.related_controls || []).join(', ')) || 'None'}</p></div>
                </div>
                <h3>ISO / PDPL References</h3><ul>${(d.references || []).map(r => `<li>${esc(r)}</li>`).join('')}</ul>
                <h3>KPIs</h3><div class="table-wrap"><table><thead><tr><th>KPI</th><th>Target</th></tr></thead><tbody>` +
                (d.kpis || []).map(k => `<tr><td>${esc(k.name)}</td><td>${esc(k.target)}</td></tr>`).join('') +
                `</tbody></table></div>
                <div class="flex mt-16">
                    <button class="btn btn-sm btn-secondary" onclick="setPolicyStatus('${esc(d.id)}','Reviewed')">Mark Reviewed</button>
                    <button class="btn btn-sm btn-success" onclick="setPolicyStatus('${esc(d.id)}','Approved')">Approve</button>
                    <button class="btn btn-sm btn-warning" onclick="setPolicyStatus('${esc(d.id)}','Draft')">Reset to Draft</button>
                </div>
            </div>`;
        });
        return html;
    }

    // ---- Stage 5: Access, incident, quiz, export ----
    function renderAccess() {
        if (!STATE.access) {
            return `<div class="card"><h2>Access Tests, Incident & Export</h2><p>Run the risk engine first (Stage 2).</p><button class="btn" onclick="go('risk')">Go to Risk Engine</button></div>`;
        }
        const acc = STATE.access;
        accessMatrix = acc.matrix;
        let html = `<div class="card"><h2>Access Control Matrix</h2>
            <p class="hint">Click a permission letter to toggle it. Changes re-run the 6 access tests.</p>
            <div class="table-wrap"><table class="access-table"><thead><tr><th>Role \\ Resource</th>`;
        acc.resources.forEach(res => html += `<th>${esc(res)}</th>`);
        html += `</tr></thead><tbody>`;
        acc.roles.forEach(role => {
            html += `<tr><td><b>${esc(role)}</b></td>`;
            acc.resources.forEach(res => {
                const perms = acc.matrix[role][res];
                html += `<td>`;
                acc.permissions.forEach(p => {
                    const on = perms[p];
                    const letter = p.charAt(0).toUpperCase();
                    html += `<button class="btn btn-sm ${on ? 'btn-success' : 'btn-secondary'}" style="padding:2px 6px;margin:1px"
                        data-role="${esc(role)}" data-res="${esc(res)}" data-perm="${esc(p)}"
                        onclick="togglePerm(this)">${letter}</button>`;
                });
                html += `</td>`;
            });
            html += `</tr>`;
        });
        html += `</tbody></table></div>
            <p class="hint">R=Read W=Write M=Modify D=Delete A=Approve</p>
            <h3>Logic Rules</h3><ul>${acc.rules.map(r => `<li><b>${esc(r.id)}: ${esc(r.name)}</b> — ${esc(r.description)}</li>`).join('')}</ul>
        </div>`;

        // Access tests
        html += `<div class="card"><h2>Access Tests (<span id="tests-count">${acc.tests_passed}/${acc.tests_total}</span> passed)</h2>
            <div id="tests-container">${accessTestsHtml(acc.tests)}</div></div>`;

        // Incident timeline
        const inc = acc.incident;
        html += `<div class="card"><h2>Incident Exercise — ${esc(inc.title)}</h2>
            <p class="hint">${esc(inc.id)} · Severity: ${badge(inc.severity)} · Status: ${badge(inc.status)} · ${inc.is_exercise ? 'Exercise' : 'Real'}</p>
            <ul class="timeline">`;
        inc.events.forEach(ev => {
            html += `<li><span class="time">${esc(ev.time)}</span> · <span class="phase">${esc(ev.phase)}</span> — ${esc(ev.action)} <span class="hint">(${esc(ev.owner)})</span></li>`;
        });
        html += `</ul></div>`;

        // Quiz
        html += renderQuiz(acc.quiz);

        // Export
        html += exportPanel();
        return html;
    }

    function accessTestsHtml(tests) {
        let h = `<div class="table-wrap"><table><thead><tr><th>Test</th><th>Result</th><th>Detail</th></tr></thead><tbody>`;
        tests.forEach(t => {
            h += `<tr><td>${esc(t.name)}</td><td>${badge(t.passed ? 'PASS' : 'FAIL', t.passed ? 'pass' : 'fail')}</td><td class="hint">${esc(t.detail)}</td></tr>`;
        });
        h += `</tbody></table></div>`;
        return h;
    }

    function renderQuiz(quiz) {
        let h = `<div class="card"><h2>${esc(quiz.title)}</h2><form id="quiz-form">`;
        quiz.questions.forEach(q => {
            h += `<div class="mb-12"><b>${q.id}.</b> ${esc(q.question)}<div>`;
            q.options.forEach((opt, i) => {
                h += `<label style="display:flex;align-items:center;gap:8px;color:var(--text);margin:4px 0">
                    <input type="radio" style="width:auto" name="q${q.id}" value="${i}">${esc(opt)}</label>`;
            });
            h += `</div></div>`;
        });
        h += `<button type="button" class="btn" onclick="submitQuiz()">Submit Quiz</button>
            <div id="quiz-result" class="mt-16"></div></form></div>`;
        return h;
    }

    function exportPanel() {
        const items = [
            ['policy_pack', 'docx', 'Policy Pack (DOCX)'],
            ['policy_pack', 'pdf', 'Policy Pack (PDF)'],
            ['policy_pack', 'json', 'Policy Pack (JSON)'],
            ['risk_register', 'xlsx', 'Risk Register (XLSX)'],
            ['risk_register', 'json', 'Risk Register (JSON)'],
            ['final_report', 'docx', 'Final Report (DOCX)'],
            ['final_report', 'pdf', 'Final Report (PDF)'],
            ['final_report', 'json', 'Final Report (JSON)'],
        ];
        let h = `<div class="card"><h2>Export</h2><p class="hint">Download the policy pack, risk register and final report.</p><div class="flex flex-wrap">`;
        items.forEach(([kind, fmt, label]) => {
            h += `<a class="btn btn-secondary" style="text-decoration:none" href="/api/export/${kind}/${fmt}" download>${esc(label)}</a>`;
        });
        h += `</div></div>`;
        return h;
    }

    function bindAccess() {
        // access matrix toggles use inline onclick togglePerm()
    }

    // ---- Global actions ----
    function go(route) { location.hash = '#/' + route; }
    window.go = go;

    window.toggleSidebar = function () { document.getElementById('sidebar').classList.toggle('open'); };

    window.loadSample = async function (name) {
        try {
            const samples = await api('/api/samples');
            const s = samples.find(x => x.name === name);
            if (!s) { toast('Sample not found: ' + name); return; }
            const file = new File([s.content], s.name, { type: 'application/octet-stream' });
            const fd = new FormData();
            fd.append('files', file);
            if (currentRoute() !== 'upload') { go('upload'); }
            await doUpload(fd);
        } catch (e) { toast('Error: ' + e.message); }
    };

    window.uploadFiles = async function () {
        const input = document.getElementById('file-input');
        if (!input || !input.files.length) { toast('Select files first'); return; }
        const fd = new FormData();
        for (const f of input.files) fd.append('files', f);
        await doUpload(fd);
    };

    async function doUpload(fd) {
        const out = document.getElementById('upload-result');
        if (out) out.innerHTML = 'Cleaning...';
        try {
            const res = await api('/api/upload', { method: 'POST', body: fd });
            await refresh();
            route();
        } catch (e) {
            if (out) out.innerHTML = `<p class="problem">Error: ${esc(e.message)}</p>`;
            else toast('Error: ' + e.message);
        }
    }

    window.saveSchema = async function () {
        try {
            const text = document.getElementById('schema-editor').value;
            const schema = JSON.parse(text);
            const budgetEl = document.getElementById('org-budget');
            if (budgetEl) schema.budget = { total_egp: parseFloat(budgetEl.value) || 30000, currency: 'EGP' };
            await api('/api/schema', {
                method: 'PUT', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ schema, reviewed: false }),
            });
            await refresh();
            toast('Schema saved. Review, then Approve.');
            route();
        } catch (e) { toast('Invalid JSON or error: ' + e.message); }
    };

    window.approveSchema = async function () {
        try {
            // Save editor first if present.
            const editor = document.getElementById('schema-editor');
            if (editor) {
                const schema = JSON.parse(editor.value);
                const budgetEl = document.getElementById('org-budget');
                if (budgetEl) schema.budget = { total_egp: parseFloat(budgetEl.value) || 30000, currency: 'EGP' };
                await api('/api/schema', {
                    method: 'PUT', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ schema, reviewed: true }),
                });
            }
            await api('/api/schema/approve', { method: 'POST' });
            await api('/api/analyze', { method: 'POST' });
            await refresh();
            toast('Approved. Risk engine, compliance, policy pack and access tests generated.');
            go('risk');
        } catch (e) { toast('Error: ' + e.message); }
    };

    window.runAnalyze = async function () {
        try {
            await api('/api/analyze', { method: 'POST' });
            await refresh();
            route();
        } catch (e) { toast('Error: ' + e.message); }
    };

    window.setBudget = async function () {
        try {
            const val = parseFloat(document.getElementById('budget-input').value);
            await api('/api/budget', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ budget_egp: val }),
            });
            await refresh();
            route();
        } catch (e) { toast('Error: ' + e.message); }
    };

    window.setPolicyStatus = async function (docId, status) {
        try {
            await api(`/api/policy/${encodeURIComponent(docId)}/status`, {
                method: 'PUT', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ status }),
            });
            await refresh();
            route();
        } catch (e) { toast('Error: ' + e.message); }
    };

    window.togglePerm = async function (btn) {
        const role = btn.dataset.role, res = btn.dataset.res, perm = btn.dataset.perm;
        accessMatrix[role][res][perm] = !accessMatrix[role][res][perm];
        const on = accessMatrix[role][res][perm];
        btn.classList.toggle('btn-success', on);
        btn.classList.toggle('btn-secondary', !on);
        try {
            const r = await api('/api/access/matrix', {
                method: 'PUT', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ matrix: accessMatrix }),
            });
            STATE.access.tests = r.tests;
            STATE.access.tests_passed = r.tests_passed;
            const c = document.getElementById('tests-count');
            if (c) c.textContent = `${r.tests_passed}/${STATE.access.tests_total}`;
            const tc = document.getElementById('tests-container');
            if (tc) tc.innerHTML = accessTestsHtml(r.tests);
        } catch (e) { toast('Error: ' + e.message); }
    };

    window.submitQuiz = async function () {
        const form = document.getElementById('quiz-form');
        const answers = {};
        form.querySelectorAll('input[type=radio]:checked').forEach(r => {
            answers[r.name.replace('q', '')] = parseInt(r.value, 10);
        });
        try {
            const res = await api('/api/quiz/submit', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ answers }),
            });
            let h = `<p><b>Score: ${res.score}/${res.total} (${res.percent}%)</b> — ${res.passed ? 'PASS' : 'FAIL'}</p><div class="table-wrap"><table><thead><tr><th>#</th><th>Result</th><th>Explanation</th></tr></thead><tbody>`;
            res.results.forEach(r => {
                h += `<tr><td>${esc(r.question_id)}</td><td>${badge(r.correct ? 'Correct' : 'Incorrect', r.correct ? 'pass' : 'fail')}</td><td class="hint">${esc(r.explanation)}</td></tr>`;
            });
            h += `</tbody></table></div>`;
            document.getElementById('quiz-result').innerHTML = h;
        } catch (e) { toast('Error: ' + e.message); }
    };

    // ---- Boot ----
    window.addEventListener('hashchange', route);
    (async function init() {
        try {
            const m = await api('/api/meta');
            const badgeEl = document.getElementById('ai-badge');
            if (badgeEl) badgeEl.textContent = 'AI: ' + (m.ai ? m.ai.provider : 'local');
            const actorEl = document.getElementById('actor-label');
            if (actorEl) actorEl.textContent = m.actor || 'Student';
        } catch (e) { /* non-fatal */ }
        route();
    })();

    // expose for debugging
    window.__app = { api, getState: () => STATE };
})();