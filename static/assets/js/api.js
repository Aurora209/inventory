import { API_BASE, API_ORIGIN } from './config.js?v=2026122240';

function getErrorMessage(response, data, fallback = '请求失败') {
  return data?.error?.message || data?.message || `${fallback}: ${response.status}`;
}

const REQUEST_TIMEOUT_MS = 30000;

async function fetchWithTimeout(url, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    return await fetch(url, { ...options, signal: options.signal || controller.signal });
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('请求超时，请检查网络后重试');
    throw new Error('无法连接服务器，请确认服务已启动');
  } finally {
    clearTimeout(timer);
  }
}

async function parseJsonResponse(response, fallback) {
  const text = await response.text();
  let data = null;
  if (text) {
    try { data = JSON.parse(text); } catch { /* 非 JSON 响应按状态码报错 */ }
  }
  if (!response.ok || data?.success === false) {
    throw new Error(data ? getErrorMessage(response, data, fallback) : `${fallback}: ${response.status}`);
  }
  return data ?? { success: true };
}

export async function apiRequest(path, options = {}, fallback = '请求失败') {
  const response = await fetchWithTimeout(`${API_BASE}${path}`, { cache: 'no-store', ...options });
  return parseJsonResponse(response, fallback);
}

export async function apiGet(path, fallback = '请求失败') {
  return apiRequest(path, {}, fallback);
}

export async function apiPost(path, body, fallback = '请求失败') {
  return apiRequest(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  }, fallback);
}

export async function apiPut(path, body, fallback = '请求失败') {
  return apiRequest(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  }, fallback);
}

export async function apiDelete(path, fallback = '请求失败') {
  const response = await fetchWithTimeout(`${API_BASE}${path}`, { method: 'DELETE' });
  if (response.status === 204) {
    return { success: true };
  }
  return parseJsonResponse(response, fallback);
}

export async function fetchJsonByUrl(url, fallback = '请求失败', options = {}) {
  const response = await fetchWithTimeout(url, options);
  return parseJsonResponse(response, fallback);
}

export function debounce(fn, delay = 300) {
  let timer = null;
  return function debounced(...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), delay);
  };
}

// localStorage 在隐私模式/配额满时会抛错，统一降级为内存存储，避免整页脚本瘫痪
const memoryStorage = new Map();
export const safeStorage = {
  getItem(key) {
    try { return window.localStorage.getItem(key); }
    catch { return memoryStorage.has(key) ? memoryStorage.get(key) : null; }
  },
  setItem(key, value) {
    try { window.localStorage.setItem(key, value); }
    catch { memoryStorage.set(key, String(value)); }
  },
  removeItem(key) {
    try { window.localStorage.removeItem(key); }
    catch { memoryStorage.delete(key); }
  }
};

// 提交防双击：执行期间禁用按钮，结束后恢复
export async function withButtonBusy(button, fn) {
  if (button?.disabled) return undefined;
  if (button) button.disabled = true;
  try {
    return await fn();
  } finally {
    if (button) button.disabled = false;
  }
}

export { API_ORIGIN };

const currencyFormatter = new Intl.NumberFormat('zh-CN', {
  style: 'currency',
  currency: 'CNY',
  minimumFractionDigits: 2
});

export function formatCurrency(value) {
  return currencyFormatter.format(Number(value || 0));
}

export function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function setMessage(el, text, type = '') {
  if (!el) return;
  el.className = `message ${type}`.trim();
  el.textContent = text;
}

export function buildMainNav(current = '') {
  const primaryLinks = [
    ['/', '仪表板', '⌂', current === 'dashboard'],
    ['/pages/products.html', '产品管理', '□', current === 'products'],
    ['/pages/purchase-orders.html', '采购订单', '↙', current === 'purchase-orders'],
    ['/pages/sales-orders.html', '销售订单', '↗', current === 'sales-orders'],
    ['/pages/bom.html', 'BOM管理', '◇', current === 'bom'],
    ['/pages/production.html', '生产管理', '⚙', current === 'production'],
    ['/pages/inventory.html', '库存管理', '≡', current === 'inventory']
  ];

  const toolLinks = [
    ['/pages/system-config.html', '系统配置', '⚙', current === 'system-config'],
    ['/pages/unit-converter.html', '单位换算器', '⇄', current === 'unit-converter'],
    ['/pages/exchange-rate.html', '汇率换算', '¥', current === 'exchange-rate'],
    ['/pages/categories.html', '产品分类', '▦', current === 'categories'],
    ['/pages/reports.html', '报表中心', '▤', current === 'reports'],
    ['/pages/packing-list.html', '装箱单', '▣', current === 'packing-list'],
    ['/pages/labels.html', '箱唛标签', '⌑', current === 'labels'],
    ['/pages/audit.html', '审计日志', '☰', current === 'audit'],
    ['/pages/database.html', '数据库管理', '⛁', current === 'database']
  ];

  const renderNavLabel = (icon, label) =>
    `<span class="nav-icon" aria-hidden="true">${icon}</span><span>${label}</span>`;

  const primaryHtml = primaryLinks.map(([href, label, icon, active]) =>
    `<li><a href="${href}" class="nav-link${active ? ' active' : ''}"${active ? ' aria-current="page"' : ''}>${renderNavLabel(icon, label)}</a></li>`
  ).join('');

  const toolHtml = toolLinks.map(([href, label, icon, active]) =>
    `<li><a href="${href}" class="nav-link${active ? ' active' : ''}"${active ? ' aria-current="page"' : ''}>${renderNavLabel(icon, label)}</a></li>`
  ).join('');

  return `
    <div class="nav-container">
      <button type="button" class="nav-menu-toggle" aria-expanded="false" aria-label="展开导航菜单">☰ 菜单</button>
      <ul class="nav-list">
        ${primaryHtml}
        <li class="dropdown">
          <button type="button" class="nav-link dropdown-toggle" aria-haspopup="true" aria-expanded="false">${renderNavLabel('⋯', '辅助工具')}</button>
          <ul class="dropdown-menu">
            ${toolHtml}
          </ul>
        </li>
      </ul>
    </div>
  `;
}

// 通用分页条：上一页 / 页码信息 / 下一页
export function renderPagination(el, pagination, onPage) {
  if (!el) return;
  const page = Number(pagination?.page || 1);
  const totalPages = Math.max(1, Number(pagination?.total_pages || 1));
  const total = Number(pagination?.total || 0);
  el.innerHTML = totalPages <= 1 ? '' : `
    <button type="button" class="btn btn-secondary btn-sm" data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''}>上一页</button>
    <span class="pagination-info">第 ${page} / ${totalPages} 页 · 共 ${total} 条</span>
    <button type="button" class="btn btn-secondary btn-sm" data-page="${page + 1}" ${page >= totalPages ? 'disabled' : ''}>下一页</button>`;
  el.querySelectorAll('button[data-page]').forEach(btn => {
    btn.addEventListener('click', () => onPage(Number(btn.dataset.page)));
  });
}

// 辅助工具下拉：点击/键盘可开合（hover 之外补齐触屏与键盘）
document.addEventListener('click', (event) => {
  const toggle = event.target.closest('.dropdown-toggle');
  document.querySelectorAll('.dropdown.open').forEach(drop => {
    if (!toggle || drop !== toggle.closest('.dropdown')) {
      drop.classList.remove('open');
      drop.querySelector('.dropdown-toggle')?.setAttribute('aria-expanded', 'false');
    }
  });
  if (toggle) {
    const drop = toggle.closest('.dropdown');
    const open = drop.classList.toggle('open');
    toggle.setAttribute('aria-expanded', String(open));
  }
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  document.querySelectorAll('.dropdown.open').forEach(drop => {
    drop.classList.remove('open');
    drop.querySelector('.dropdown-toggle')?.setAttribute('aria-expanded', 'false');
  });
});

// 移动端汉堡菜单
document.addEventListener('click', (event) => {
  const toggle = event.target.closest('.nav-menu-toggle');
  if (!toggle) return;
  const container = toggle.closest('.nav-container');
  const open = container.classList.toggle('nav-open');
  toggle.setAttribute('aria-expanded', String(open));
});

// 弹窗焦点管理：打开时聚焦首个可聚焦元素、Tab 在弹窗内循环、关闭回焦到打开前的元素
const modalReturnFocus = new Map();
function visibleModals() {
  return [...document.querySelectorAll('.modal-overlay')].filter(el => {
    const style = getComputedStyle(el);
    return style.display !== 'none' && style.visibility !== 'hidden';
  });
}
function modalFocusables(modal) {
  return [...modal.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')]
    .filter(el => !el.disabled && el.offsetParent !== null);
}
function syncModalFocus() {
  const open = visibleModals();
  for (const modal of open) {
    if (!modalReturnFocus.has(modal)) {
      modalReturnFocus.set(modal, document.activeElement);
      const first = modalFocusables(modal)[0];
      if (first && !modal.contains(document.activeElement)) first.focus();
    }
  }
  for (const [modal, returnTo] of [...modalReturnFocus]) {
    if (!open.includes(modal)) {
      modalReturnFocus.delete(modal);
      if (returnTo && document.contains(returnTo)) returnTo.focus();
    }
  }
}
new MutationObserver(syncModalFocus).observe(document.documentElement, {
  attributes: true, attributeFilter: ['style', 'class'], subtree: true
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Tab') return;
  const open = visibleModals();
  if (!open.length) return;
  const modal = open[open.length - 1];
  const focusables = modalFocusables(modal);
  if (!focusables.length) return;
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault(); first.focus();
  } else if (!modal.contains(document.activeElement)) {
    event.preventDefault(); first.focus();
  }
});
