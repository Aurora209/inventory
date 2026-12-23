import { apiGet, buildMainNav, escapeHtml, setMessage } from './api.js?v=2026122248';

document.getElementById('main-nav').innerHTML = buildMainNav('audit');

const state = {
  page: 1,
  perPage: 100,
  startDate: '',
  endDate: '',
};

const bodyEl = document.getElementById('audit-body');
const pageInfoEl = document.getElementById('audit-page-info');
const statusEl = document.getElementById('page-status');
const messageEl = document.getElementById('page-message');
const prevBtn = document.getElementById('audit-prev');
const nextBtn = document.getElementById('audit-next');
const refreshBtn = document.getElementById('audit-refresh');

refreshBtn.addEventListener('click', () => {
  state.startDate = document.getElementById('audit-start-date').value || '';
  state.endDate = document.getElementById('audit-end-date').value || '';
  state.perPage = parseInt(document.getElementById('audit-per-page').value, 10) || 100;
  state.page = 1;
  load();
});

prevBtn.addEventListener('click', () => {
  if (state.page > 1) { state.page -= 1; load(); }
});
nextBtn.addEventListener('click', () => {
  state.page += 1;
  load();
});

function renderEvents(events) {
  if (!events.length) {
    bodyEl.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#888;">暂无审计事件</td></tr>';
    return;
  }
  bodyEl.innerHTML = events.map((e) => {
    const code = e.status_code ?? 0;
    const codeClass = code >= 500 ? 'alert-red' : (code >= 400 ? 'alert-amber' : '');
    return `
    <tr>
      <td>${escapeHtml(e.created_at || '')}</td>
      <td><span class="badge">${escapeHtml(e.method || '')}</span></td>
      <td title="${escapeHtml(e.path || '')}">${escapeHtml(e.path || '')}</td>
      <td class="${codeClass}">${code ? code : '—'}</td>
      <td>${escapeHtml(e.ip_address || '')}</td>
      <td title="${escapeHtml(e.user_agent || '')}" style="max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(e.user_agent || '')}</td>
    </tr>`;
  }).join('');
}

let loadSeq = 0;
async function load() {
  const seq = ++loadSeq;
  prevBtn.disabled = true;
  nextBtn.disabled = true;
  statusEl.textContent = '加载中...';
  setMessage(messageEl, '');

  const params = new URLSearchParams({
    event_type: 'api_access',
    page: state.page,
    per_page: state.perPage,
  });
  if (state.startDate) params.set('start_date', state.startDate);
  if (state.endDate) params.set('end_date', state.endDate);

  try {
    const result = await apiGet(`/audit/events?${params.toString()}`);
    if (seq !== loadSeq) return;
    const events = result.data?.events || [];
    const total = result.data?.total || 0;
    renderEvents(events);
    const totalPages = Math.max(1, Math.ceil(total / state.perPage));
    pageInfoEl.textContent = `第 ${state.page} / ${totalPages} 页 · 共 ${total} 条`;
    nextBtn.disabled = state.page >= totalPages;
    statusEl.textContent = `共 ${total} 条记录`;
  } catch (err) {
    if (seq !== loadSeq) return;
    statusEl.textContent = '加载失败';
    setMessage(messageEl, `加载审计日志失败：${err.message || err}`, 'error');
    console.error(err);
  }
}

load();
