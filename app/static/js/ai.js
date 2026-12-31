// ============================================
// AI.JS — [volk] AI assistant (Ollama) settings, admin only
// ============================================
// Used by recipe import to write steps from YouTube captions and tidy messy
// descriptions. Server side: app/ai.py, /ai/config and /ai/test.

import * as state from './state.js';
import { authFetch, authHeaders } from './api.js';
import { T } from './i18n.js';

const $ = id => document.getElementById(id);

function setStatus(msg, kind = 'info') {
    const el = $('aiStatus');
    if (!el) return;
    el.textContent = msg;
    el.className = 'text-xs mt-1 ' + (kind === 'ok' ? 'text-green-600 dark:text-green-400'
        : kind === 'error' ? 'text-red-600 dark:text-red-400' : 'text-gray-500 dark:text-gray-400');
}

function syncEnabledUi() {
    const on = $('aiEnabled').checked;
    $('aiOptions').classList.toggle('opacity-50', !on);
}

export async function loadAIConfig() {
    if (!$('aiEnabled')) return;
    try {
        const res = await authFetch(`${state.API_URL}/ai/config`);
        if (!res.ok) return;
        const c = await res.json();
        $('aiEnabled').checked = !!c.enabled;
        $('aiBaseUrl').value = c.base_url || '';
        $('aiModel').value = c.model || '';
        $('aiTimeout').value = c.timeout_seconds || 240;
        syncEnabledUi();
        setStatus(c.enabled ? T('ai.statusOn').replace('{model}', c.model) : T('ai.statusOff'));
    } catch (e) { /* settings modal still works without it */ }
}

export async function testAIConnection() {
    const url = $('aiBaseUrl').value.trim();
    if (!url) { setStatus(T('ai.needUrl'), 'error'); return; }
    setStatus(T('ai.testing'));
    try {
        const res = await authFetch(`${state.API_URL}/ai/test`, {
            method: 'POST', headers: authHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify({ base_url: url })
        });
        const data = await res.json();
        if (!res.ok || !data.ok) { setStatus(data.error || data.detail || T('ai.testFailed'), 'error'); return; }
        const list = $('aiModelList');
        list.innerHTML = data.models.map(m => `<option value="${m.replace(/"/g, '&quot;')}"></option>`).join('');
        const model = $('aiModel').value.trim();
        const found = !model || data.models.includes(model);
        setStatus(T('ai.testOk').replace('{n}', data.models.length) +
            (found ? '' : ' ' + T('ai.modelMissing').replace('{model}', model)), found ? 'ok' : 'error');
    } catch (e) {
        setStatus(T('ai.testFailed'), 'error');
    }
}

export async function saveAIConfig() {
    const body = {
        enabled: $('aiEnabled').checked,
        base_url: $('aiBaseUrl').value.trim(),
        model: $('aiModel').value.trim(),
        timeout_seconds: parseInt($('aiTimeout').value, 10) || 240,
    };
    try {
        const res = await authFetch(`${state.API_URL}/ai/config`, {
            method: 'PUT', headers: authHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify(body)
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) { setStatus(data.detail || T('ai.saveFailed'), 'error'); return; }
        setStatus(body.enabled ? T('ai.savedOn').replace('{model}', body.model) : T('ai.savedOff'), 'ok');
    } catch (e) {
        setStatus(T('ai.saveFailed'), 'error');
    }
}

window.loadAIConfig = loadAIConfig;
window.testAIConnection = testAIConnection;
window.saveAIConfig = saveAIConfig;
window.syncAIEnabledUi = syncEnabledUi;
