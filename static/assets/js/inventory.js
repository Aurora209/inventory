import { apiGet, apiPost, buildMainNav, formatCurrency, escapeHtml, setMessage, debounce, renderPagination } from './api.js?v=2026122255';

document.getElementById('main-nav').innerHTML = buildMainNav('inventory');

const statusEl = document.getElementById('page-status');
const messageEl = document.getElementById('page-message');
const bodyEl = document.getElementById('inventory-body');
const searchInput = document.getElementById('search-input');
const categorySelect = document.getElementById('category-select');
const searchButton = document.getElementById('search-button');
const selectAllEl = document.getElementById('select-all');
const selectedCountEl = document.getElementById('selected-count');
const openCheckButton = document.getElementById('open-check-button');
const checkPanelEl = document.getElementById('inventory-check-panel');
const checkBodyEl = document.getElementById('check-body');
const submitCheckButton = document.getElementById('submit-check-button');
const cancelCheckButton = document.getElementById('cancel-check-button');

let products = [];
let selectedIds = new Set();
let currentPage = 1;
let loadSeq = 0;
const PAGE_SIZE = 20;

const inventoryCheckBackdrop = document.createElement('div');
inventoryCheckBackdrop.className = 'inventory-check-backdrop';
document.body.appendChild(inventoryCheckBackdrop);

function openCheckModal() {
  checkPanelEl.style.display = 'block';
  inventoryCheckBackdrop.style.display = 'block';
  document.body.style.overflow = 'hidden';
}

function closeCheckModal() {
  checkPanelEl.style.display = 'none';
  inventoryCheckBackdrop.style.display = 'none';
  document.body.style.overflow = '';
}

function flattenCategories(categories, level = 0) {
  return categories.flatMap(category => {
    const current = [{ id: category.id, name: `${'　'.repeat(level)}${category.name}` }];
    return current.concat(flattenCategories(category.children || [], level + 1));
  });
}

function getStockStatus(item) {
  if (item.non_stock) return '非库存';
  const qty = Number(item.current_stock ?? item.stock_quantity ?? item.quantity ?? 0);
  const min = Number(item.min_stock ?? 0);
  if (qty <= 0) return '缺货';
  if (qty <= min) return '低库存';
  return '正常';
}

function updateSelectedCount() {
  selectedCountEl.textContent = `已选 ${selectedIds.size} 项`;
}

function renderInventoryTable(items) {
  bodyEl.innerHTML = items.length ? items.map(item => {
    const id = Number(item.id);
    const pricedQty = Number(item.quantity ?? 0);
    const legacyQty = Number(item.legacy_quantity ?? 0);
    const qty = pricedQty + legacyQty;
    const price = Number(item.unit_price ?? item.price ?? 0);
    const checked = selectedIds.has(id) ? 'checked' : '';
    return `
      <tr>
        <td><input type="checkbox" class="row-check" value="${id}" ${checked}></td>
        <td>${escapeHtml(item.sku || '')}</td>
        <td>${escapeHtml(item.name || '')}</td>
        <td>${escapeHtml(item.category_name || '-')}</td>
        <td>${qty} ${escapeHtml(item.unit || '')}${legacyQty ? `（遗留 ${legacyQty}）` : ''}</td>
        <td>${escapeHtml(item.min_stock ?? 0)} ${escapeHtml(item.unit || '')}</td>
        <td>${formatCurrency(price)}</td>
        <td>${formatCurrency(pricedQty * price)}</td>
        <td>${getStockStatus(item)}</td>
      </tr>
    `;
  }).join('') : '<tr><td colspan="9">没有找到库存数据</td></tr>';

  document.querySelectorAll('.row-check').forEach(el => {
    el.addEventListener('change', (event) => {
      const id = Number(event.target.value);
      if (event.target.checked) selectedIds.add(id);
      else selectedIds.delete(id);
      updateSelectedCount();
    });
  });
}

async function loadCategories() {
  const result = await apiGet('/products/categories');
  const categories = flattenCategories(result.data.categories || []);
  categorySelect.innerHTML = '<option value="">全部分类</option>' + categories
    .map(item => `<option value="${item.id}">${escapeHtml(item.name)}</option>`)
    .join('');
}

async function loadStats() {
  const result = await apiGet('/dashboard');
  const summary = result.data.summary;
  document.getElementById('stat-total-products').textContent = summary.total_products ?? 0;
  document.getElementById('stat-total-value').textContent = formatCurrency(summary.total_inventory_value ?? 0);
  document.getElementById('stat-today-incoming').textContent = summary.today_incoming ?? 0;
  document.getElementById('stat-today-outgoing').textContent = summary.today_outgoing ?? 0;
}

async function loadProducts(page = currentPage) {
  const seq = ++loadSeq;
  currentPage = page;
  statusEl.textContent = '正在加载库存...';
  const params = new URLSearchParams({ page: String(page), per_page: String(PAGE_SIZE) });
  if (searchInput.value.trim()) params.set('search', searchInput.value.trim());
  if (categorySelect.value) params.set('category_id', categorySelect.value);

  try {
    const result = await apiGet(`/products?${params.toString()}`);
    if (seq !== loadSeq) return;
    products = result.data || [];
    renderInventoryTable(products);
    renderPagination(document.getElementById('pagination-bar'),
      result.pagination || { page, total_pages: 1, total: products.length },
      (p) => loadProducts(p));
    statusEl.textContent = `已加载 ${products.length} 条库存记录`;
    updateSelectedCount();
  } catch (error) {
    if (seq !== loadSeq) return;
    statusEl.textContent = '加载失败';
    setMessage(messageEl, error.message, 'error');
  }
}

async function buildCheckPanel() {
  let selectedProducts = products.filter(item => selectedIds.has(Number(item.id)));
  // 跨页/跨筛选勾选的产品不在当前页时补拉，避免勾了却不盘
  if (selectedProducts.length < selectedIds.size) {
    try {
      const result = await apiGet('/products/options');
      const byId = new Map((result.data || []).map(item => [Number(item.id), item]));
      selectedProducts = [...selectedIds].map(id => byId.get(id)).filter(Boolean);
    } catch (error) {
      setMessage(messageEl, `加载已选产品失败：${error.message}`, 'error');
      return;
    }
  }
  if (!selectedProducts.length) {
    setMessage(messageEl, '请先选择至少一个产品再盘点', 'error');
    return;
  }

  checkBodyEl.innerHTML = selectedProducts.map(item => {
    const pricedQty = Number(item.quantity ?? 0);
    const legacyQty = Number(item.legacy_quantity ?? 0);
    return `
      <tr data-id="${item.id}" data-system="${pricedQty}" data-system-legacy="${legacyQty}">
        <td>${escapeHtml(item.name || '')}</td>
        <td>计价 ${pricedQty} / 遗留 ${legacyQty} ${escapeHtml(item.unit || '')}</td>
        <td>计价 <input class="input actual-input" type="number" min="0" value="${pricedQty}" />
            遗留 <input class="input actual-legacy-input" type="number" min="0" value="${legacyQty}" /> ${escapeHtml(item.unit || '')}</td>
        <td class="difference-cell">0</td>
      </tr>
    `;
  }).join('');

  openCheckModal();

  checkBodyEl.querySelectorAll('.actual-input, .actual-legacy-input').forEach(input => {
    input.addEventListener('input', (event) => {
      const row = event.target.closest('tr');
      const diff = (Number(row.querySelector('.actual-input').value || 0) - Number(row.dataset.system))
        + (Number(row.querySelector('.actual-legacy-input').value || 0) - Number(row.dataset.systemLegacy));
      row.querySelector('.difference-cell').textContent = diff;
    });
  });
}

async function submitInventoryCheck() {
  if (submitCheckButton.disabled) return;
  const rows = Array.from(checkBodyEl.querySelectorAll('tr'));
  const items = [];
  for (const row of rows) {
    const input = row.querySelector('.actual-input');
    const raw = input.value.trim();
    const actualQty = Number(raw);
    if (raw === '' || !Number.isFinite(actualQty) || actualQty < 0) {
      input.focus();
      input.style.borderColor = '#dc2626';
      setMessage(messageEl, '盘点实际库存不能为空、不能为负数，请修正标红行后再提交', 'error');
      return;
    }
    input.style.borderColor = '';
    const systemQty = Number(row.dataset.system);
    const legacyInput = row.querySelector('.actual-legacy-input');
    items.push({
      product_id: Number(row.dataset.id),
      system_quantity: systemQty,
      actual_quantity: actualQty,
      actual_legacy_quantity: Number(legacyInput?.value || 0),
      difference: actualQty - systemQty
    });
  }

  submitCheckButton.disabled = true;
  try {
    await apiPost('/inventory/check', { items }, '库存盘点失败');
  } catch (error) {
    setMessage(messageEl, error.message, 'error');
    return;
  } finally {
    submitCheckButton.disabled = false;
  }

  setMessage(messageEl, '库存盘点提交成功', 'ok');
  closeCheckModal();
  const refresh = await Promise.allSettled([loadStats(), loadProducts()]);
  if (refresh.some(r => r.status === 'rejected')) {
    setMessage(messageEl, '盘点已提交，但列表刷新失败，请手动刷新页面', 'error');
  }
}

searchButton.addEventListener('click', () => loadProducts(1));
searchInput.addEventListener('input', debounce(() => loadProducts(1), 300));
searchInput.addEventListener('keydown', (event) => { if (event.key === 'Enter') loadProducts(1); });
categorySelect.addEventListener('change', () => loadProducts(1));
selectAllEl.addEventListener('change', (event) => {
  if (event.target.checked) products.forEach(item => selectedIds.add(Number(item.id)));
  else selectedIds.clear();
  renderInventoryTable(products);
  updateSelectedCount();
});
openCheckButton.addEventListener('click', buildCheckPanel);
submitCheckButton.addEventListener('click', submitInventoryCheck);
cancelCheckButton.addEventListener('click', closeCheckModal);
inventoryCheckBackdrop.addEventListener('click', closeCheckModal);
document.addEventListener('keydown', (event) => { if (event.key === 'Escape') closeCheckModal(); });

const initResults = await Promise.allSettled([loadCategories(), loadStats(), loadProducts(1)]);
const initFailed = initResults.find(r => r.status === 'rejected');
if (initFailed) setMessage(messageEl, `部分数据加载失败：${initFailed.reason.message}`, 'error');
else setMessage(messageEl, '库存页面已就绪', 'ok');
