import { apiGet, apiPost, apiPut, apiDelete, buildMainNav, formatCurrency, escapeHtml, setMessage, debounce, renderPagination, withButtonBusy } from './api.js?v=2026122256';

document.getElementById('main-nav').innerHTML = buildMainNav('products');

const statusEl = document.getElementById('page-status');
const messageEl = document.getElementById('page-message');
const createMessageEl = document.getElementById('create-product-message');
const editMessageEl = document.getElementById('edit-product-message');
const bodyEl = document.getElementById('products-body');
const searchInput = document.getElementById('search-input');
const categorySelect = document.getElementById('category-select');
const searchButton = document.getElementById('search-button');
const exportProductsButton = document.getElementById('export-products-button');
const openCreateProductModalButton = document.getElementById('open-create-product-modal');
const createModal = document.getElementById('create-product-modal');
const closeCreateProductModalButton = document.getElementById('close-create-product-modal');
const createProductButton = document.getElementById('create-product-button');
const productsSummaryEl = document.getElementById('products-summary');
const createSku = document.getElementById('create-sku');
const createName = document.getElementById('create-name');
const createCategorySelect = document.getElementById('create-category-select');
const createQuantity = document.getElementById('create-quantity');
const createMinStock = document.getElementById('create-min-stock');
const createPrice = document.getElementById('create-price');
const createUnit = document.getElementById('create-unit');
const createDescription = document.getElementById('create-description');
const createNonStock = document.getElementById('create-non-stock');
const editModal = document.getElementById('edit-product-modal');
const closeEditModalButton = document.getElementById('close-edit-product-modal');
const cancelEditProductButton = document.getElementById('cancel-edit-product-button');
const editSku = document.getElementById('edit-sku');
const editName = document.getElementById('edit-name');
const editProductType = document.getElementById('edit-product-type');
const editCategorySelect = document.getElementById('edit-category-select');
const editQuantity = document.getElementById('edit-quantity');
const editMinStock = document.getElementById('edit-min-stock');
const editPrice = document.getElementById('edit-price');
const editUnit = document.getElementById('edit-unit');
const editDescription = document.getElementById('edit-description');
const editNonStock = document.getElementById('edit-non-stock');
const editBoxSelect = document.getElementById('edit-box-select');
const editUnitsPerBox = document.getElementById('edit-units-per-box');
const editLinkedSelect = document.getElementById('edit-linked-select');
const saveProductButton = document.getElementById('save-product-button');

let categories = [];
let categoryPathMap = new Map();
let currentEditingProduct = null;
let currentPage = 1;
let loadSeq = 0;
const PAGE_SIZE = 20;

function formatProductType(value) {
  return value === 'raw_material' ? '原材料' : '成品';
}

function flattenCategories(items, level = 0, parentPath = '') {
  return items.flatMap(category => {
    const path = parentPath ? `${parentPath} > ${category.name}` : category.name;
    const current = [{ id: category.id, name: `${'　'.repeat(level)}${category.name}`, path }];
    const children = flattenCategories(category.children || [], level + 1, path);
    return current.concat(children);
  });
}

function getCategoryPath(categoryId, fallback = '-') {
  return categoryPathMap.get(String(categoryId)) || fallback || '-';
}

function getProductStatus(item) {
  if (item.non_stock) return { label: '非库存', className: 'ok' };
  const quantity = Number(item.quantity ?? 0) + Number(item.legacy_quantity ?? 0);
  const minStock = Number(item.min_stock ?? 0);
  if (quantity === 0) {
    return Number(item.sample_quantity ?? 0) > 0
      ? { label: '样品', className: 'warning' }
      : { label: '缺货', className: 'danger' };
  }
  if (minStock > 0 && quantity <= minStock) return { label: '低库存', className: 'warning' };
  return { label: '正常', className: 'ok' };
}

function renderCategoryOptions(selectEl, includeBlankLabel) {
  selectEl.innerHTML = `<option value="">${includeBlankLabel}</option>` + categories
    .map(item => `<option value="${item.id}">${escapeHtml(item.name)}</option>`)
    .join('');
}

async function loadCategories() {
  const result = await apiGet('/products/categories');
  categories = flattenCategories(result.data.categories || []);
  categoryPathMap = new Map(categories.map(item => [String(item.id), item.path]));
  renderCategoryOptions(categorySelect, '所有分类');
  renderCategoryOptions(createCategorySelect, '选择分类');
  renderCategoryOptions(editCategorySelect, '选择分类');
}

function inferProductType(categoryId, fallback = 'finished') {
  const path = getCategoryPath(categoryId, '').trim();
  const rootName = path.split(' > ')[0] || '';
  if (!path) return fallback;
  if (rootName.includes('成品')) return 'finished';
  if (rootName.includes('原料') || rootName.includes('原材料') || rootName.includes('包装') || rootName.includes('辅材')) return 'raw_material';
  return fallback;
}

function getProductPayload(mode = 'create') {
  const prefix = mode === 'edit' ? 'edit' : 'create';
  const categoryId = prefix === 'edit' ? editCategorySelect.value : createCategorySelect.value;
  const source = {
    sku: prefix === 'edit' ? editSku.value : createSku.value,
    name: prefix === 'edit' ? editName.value : createName.value,
    product_type: inferProductType(categoryId, prefix === 'edit' ? (editProductType.value || 'finished') : 'finished'),
    category_id: categoryId,
    quantity: prefix === 'edit' ? editQuantity.value : createQuantity.value,
    min_stock: prefix === 'edit' ? editMinStock.value : createMinStock.value,
    price: prefix === 'edit' ? editPrice.value : createPrice.value,
    unit: prefix === 'edit' ? editUnit.value : createUnit.value,
    description: prefix === 'edit' ? editDescription.value : createDescription.value
  };

  if (!source.sku.trim() || !source.name.trim()) {
    throw new Error('请至少填写 SKU 和产品名称');
  }

  return {
    sku: source.sku.trim(),
    name: source.name.trim(),
    product_type: source.product_type,
    category_id: source.category_id ? Number(source.category_id) : null,
    quantity: Number(source.quantity || 0),
    min_stock: source.min_stock === '' ? null : Number(source.min_stock || 0),
    price: Number(source.price || 0),
    unit: String(source.unit || '个').trim() || '个',
    description: String(source.description || '').trim(),
    non_stock: Boolean(prefix === 'edit' ? editNonStock?.checked : createNonStock?.checked),
    box_product_id: prefix === 'edit' && editBoxSelect?.value ? Number(editBoxSelect.value) : null,
    units_per_box: prefix === 'edit' ? Number(editUnitsPerBox?.value || 0) : 0,
    linked_product_id: prefix === 'edit' && editLinkedSelect?.value ? Number(editLinkedSelect.value) : null
  };
}

function openCreateModal() {
  createModal.style.display = 'block';
  document.body.style.overflow = 'hidden';
}

function closeCreateModal() {
  createModal.style.display = 'none';
  document.body.style.overflow = '';
}

function resetCreateForm() {
  createSku.value = '';
  createName.value = '';
  createCategorySelect.value = '';
  createQuantity.value = '0';
  createMinStock.value = '0';
  createPrice.value = '0';
  createUnit.value = '个';
  createDescription.value = '';
  if (createNonStock) createNonStock.checked = false;
}

function openEditModal(product) {
  currentEditingProduct = product;
  editSku.value = product.sku || '';
  editName.value = product.name || '';
  editProductType.value = product.product_type || 'finished';
  editCategorySelect.value = product.category_id || '';
  editQuantity.value = product.quantity ?? 0;
  editMinStock.value = product.min_stock ?? 0;
  editPrice.value = product.price ?? 0;
  editUnit.value = product.unit || '个';
  editDescription.value = product.description || '';
  if (editNonStock) editNonStock.checked = Boolean(product.non_stock);
  if (editUnitsPerBox) editUnitsPerBox.value = product.units_per_box || '';
  if (editBoxSelect) {
    apiGet('/products/options').then(res => {
      const opts = (res.data || []).filter(pr => pr.category_name === '纸箱' || /^BOX-/i.test(pr.sku || ''));
      editBoxSelect.innerHTML = '<option value="">不绑定纸箱</option>' + opts.map(pr =>
        `<option value="${pr.id}">${escapeHtml(pr.sku || '')} ${escapeHtml(pr.name || '')}</option>`).join('');
      editBoxSelect.value = product.box_product_id || '';
      if (editLinkedSelect) {
        const raw = (res.data || []).filter(pr => pr.product_type === 'raw_material' && Number(pr.id) !== Number(product.id));
        editLinkedSelect.innerHTML = '<option value="">不关联</option>' + raw.map(pr =>
          `<option value="${pr.id}">${escapeHtml(pr.sku || '')} ${escapeHtml(pr.name || '')}</option>`).join('');
        editLinkedSelect.value = product.linked_product_id || '';
      }
    }).catch(() => {});
  }
  editModal.style.display = 'block';
  document.body.style.overflow = 'hidden';
}

function closeEditModal() {
  editModal.style.display = 'none';
  document.body.style.overflow = '';
  currentEditingProduct = null;
}

async function createProduct() {
  try {
    const payload = getProductPayload('create');
    await apiPost('/products', payload, '创建产品失败');
    resetCreateForm();
    closeCreateModal();
    setMessage(createMessageEl, '产品创建成功', 'ok');
    await loadProducts();
  } catch (error) {
    setMessage(createMessageEl, error.message, 'error');
  }
}

async function saveProduct() {
  try {
    if (!currentEditingProduct?.id) throw new Error('没有可编辑的产品');
    const payload = getProductPayload('edit');
    await apiPut(`/products/${currentEditingProduct.id}`, payload, '保存产品失败');
    closeEditModal();
    setMessage(editMessageEl, '产品保存成功', 'ok');
    await loadProducts();
  } catch (error) {
    setMessage(editMessageEl, error.message, 'error');
  }
}

async function deleteProduct(product) {
  if (!window.confirm(`确定删除产品「${product.name || product.sku}」吗？`)) return;

  try {
    await apiDelete(`/products/${product.id}`, '删除产品失败');
    setMessage(messageEl, '产品删除成功', 'ok');
    await loadProducts();
  } catch (error) {
    setMessage(messageEl, error.message, 'error');
  }
}

async function loadStats() {
  try {
    const result = await apiGet('/dashboard');
    const summary = result.data.summary || {};
    document.getElementById('stat-total-products').textContent = summary.total_products ?? 0;
    document.getElementById('stat-low-stock').textContent = summary.low_stock_only_count ?? 0;
    document.getElementById('stat-zero-stock').textContent = summary.zero_stock_count ?? 0;
    document.getElementById('stat-total-categories').textContent = categories.length;
  } catch { /* 统计失败不阻塞列表 */ }
}

async function loadProducts(page = currentPage) {
  const seq = ++loadSeq;
  currentPage = page;
  try {
    statusEl.textContent = '正在加载产品...';
    const params = new URLSearchParams();
    if (searchInput.value.trim()) params.set('search', searchInput.value.trim());
    if (categorySelect.value) params.set('category_id', categorySelect.value);
    params.set('page', String(page));
    params.set('per_page', String(PAGE_SIZE));

    const result = await apiGet(`/products?${params.toString()}`);
    if (seq !== loadSeq) return;
    let products = result.data || [];
    const pagination = result.pagination || { page, total_pages: 1, total: products.length };
    productsSummaryEl.textContent = `共 ${pagination.total} 个产品`;
    renderPagination(document.getElementById('pagination-bar'), pagination, (p) => loadProducts(p));

    const boxSkuById = {};
    try {
      const opts = await apiGet('/products/options');
      (opts.data || []).forEach(pr => { boxSkuById[pr.id] = pr.sku; });
    } catch {}
    bodyEl.innerHTML = products.length ? products.map(item => {
      const pricedQty = Number(item.quantity ?? 0);
      const legacyQty = Number(item.legacy_quantity ?? 0);
      const quantity = pricedQty + legacyQty;
      const price = Number(item.unit_price ?? item.price ?? 0);
      const status = getProductStatus(item);
      return `
        <tr>
          <td>${escapeHtml(item.sku || '')}</td>
          <td>${escapeHtml(item.name || '')}</td>
          <td>${escapeHtml(getCategoryPath(item.category_id, item.category_name))}</td>
          <td>${escapeHtml(quantity)}${escapeHtml(item.unit || '')}${legacyQty ? `（遗留 ${legacyQty}）` : ''}${Number(item.sample_quantity ?? 0) ? `（样品 ${item.sample_quantity}）` : ''}</td>
          <td>${formatCurrency(price)}</td>
          <td>${formatCurrency(pricedQty * price)}</td>
          <td>${item.box_product_id ? `${escapeHtml(boxSkuById[item.box_product_id] || '')} ×${escapeHtml(item.units_per_box || '')}` : (item.product_type === 'finished' ? '<span class="muted">未维护</span>' : '')}</td>
          <td><span class="product-status-badge ${status.className}">${escapeHtml(status.label)}</span></td>
          <td>
            <div class="products-row-actions">
              <button class="edit-product-btn btn btn-secondary btn-sm" data-id="${item.id}">编辑</button>
              <button class="convert-pool-btn btn btn-secondary btn-sm" data-id="${item.id}">池转换</button>
              <button class="archive-product-btn btn btn-secondary btn-sm" data-id="${item.id}">弃置归档</button>
              <button class="delete-product-btn btn btn-danger btn-sm" data-id="${item.id}">删除</button>
            </div>
          </td>
        </tr>
      `;
    }).join('') : '<tr><td colspan="9">没有找到产品</td></tr>';

    document.querySelectorAll('.edit-product-btn').forEach(button => {
      button.addEventListener('click', () => {
        const product = products.find(item => Number(item.id) === Number(button.dataset.id));
        if (product) openEditModal(product);
      });
    });

    document.querySelectorAll('.convert-pool-btn').forEach(button => {
      button.addEventListener('click', () => {
        const product = products.find(item => Number(item.id) === Number(button.dataset.id));
        if (product) openConvertPoolDialog(product);
      });
    });

    document.querySelectorAll('.archive-product-btn').forEach(button => {
      button.addEventListener('click', async () => {
        const product = products.find(item => Number(item.id) === Number(button.dataset.id));
        if (!product) return;
        if (!confirm(`弃置归档 ${product.sku}？三池数量将清零并写弃置记录，产品默认隐藏（可恢复）。`)) return;
        const reason = prompt('弃置原因（可空）', '') || '';
        try {
          await apiPost(`/products/${product.id}/archive`, { reason }, '归档失败');
          setMessage(messageEl, '已弃置归档', 'ok');
          await loadProducts();
        } catch (error) { setMessage(messageEl, error.message, 'error'); }
      });
    });

    document.querySelectorAll('.delete-product-btn').forEach(button => {
      button.addEventListener('click', async () => {
        const product = products.find(item => Number(item.id) === Number(button.dataset.id));
        if (product) await deleteProduct(product);
      });
    });

    statusEl.textContent = `已加载 ${products.length} 条产品`;
    setMessage(messageEl, '产品列表加载成功', 'ok');
  } catch (error) {
    statusEl.textContent = '加载失败';
    setMessage(messageEl, error.message, 'error');
  }
}

searchButton?.addEventListener('click', () => loadProducts(1));
searchInput.addEventListener('input', debounce(() => loadProducts(1), 300));
searchInput.addEventListener('keydown', (event) => {
  if (event.key === 'Enter') loadProducts(1);
});
categorySelect.addEventListener('change', () => loadProducts(1));
exportProductsButton?.addEventListener('click', () => withButtonBusy(exportProductsButton, exportProductsCsv));

async function exportProductsCsv() {
  try {
    const rows = [];
    let page = 1;
    for (;;) {
      const params = new URLSearchParams({ page: String(page), per_page: '100' });
      if (searchInput.value.trim()) params.set('search', searchInput.value.trim());
      if (categorySelect.value) params.set('category_id', categorySelect.value);
      const result = await apiGet(`/products?${params.toString()}`);
      rows.push(...(result.data || []));
      if (!result.pagination?.has_next) break;
      page += 1;
    }
    const cell = (v) => { let s = String(v ?? ''); if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`; return `"${s.replace(/"/g, '""')}"`; };
    const header = ['SKU', '产品名称', '分类', '库存', '单位', '单价', '库存价值', '最低库存'];
    const lines = rows.map(item => {
      const pricedQty = Number(item.quantity ?? 0);
      const qty = pricedQty + Number(item.legacy_quantity ?? 0);
      const price = Number(item.unit_price ?? item.price ?? 0);
      return [item.sku, item.name, getCategoryPath(item.category_id, item.category_name),
        qty, item.unit, price, (pricedQty * price).toFixed(2), item.min_stock ?? 0].map(cell).join(',');
    });
    const blob = new Blob(['\ufeff' + [header.map(cell).join(','), ...lines].join('\n')],
      { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'products.csv';
    a.click();
    URL.revokeObjectURL(url);
    setMessage(messageEl, `已导出 ${rows.length} 个产品`, 'ok');
  } catch (error) {
    setMessage(messageEl, `导出失败：${error.message}`, 'error');
  }
}
openCreateProductModalButton.addEventListener('click', openCreateModal);
createProductButton.addEventListener('click', () => withButtonBusy(createProductButton, createProduct));
saveProductButton.addEventListener('click', () => withButtonBusy(saveProductButton, saveProduct));
closeCreateProductModalButton.addEventListener('click', closeCreateModal);
closeEditModalButton.addEventListener('click', closeEditModal);
cancelEditProductButton.addEventListener('click', closeEditModal);
createModal.addEventListener('click', (event) => {
  if (event.target === createModal) closeCreateModal();
});
editModal.addEventListener('click', (event) => {
  if (event.target === editModal) closeEditModal();
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && createModal.style.display !== 'none') closeCreateModal();
  if (event.key === 'Escape' && editModal.style.display !== 'none') closeEditModal();
});

await Promise.allSettled([loadCategories(), loadProducts(1)]);
await loadStats();

// 池转换弹窗：左选转出、右选转入、填数量，一次确认
function openConvertPoolDialog(product) {
  document.getElementById('convert-pool-dialog')?.remove();
  const pools = [
    ['priced', `计价池（${product.quantity ?? 0}）`],
    ['legacy', `遗留池（${product.legacy_quantity ?? 0}）`],
    ['sample', `样品池（${product.sample_quantity ?? 0}）`],
  ];
  const options = (selected) => pools.map(([value, label]) =>
    `<option value="${value}"${value === selected ? ' selected' : ''}>${label}</option>`).join('');
  const dialog = document.createElement('dialog');
  dialog.id = 'convert-pool-dialog';
  dialog.innerHTML = `
    <h3 style="margin:0 0 12px">池转换 · ${escapeHtml(product.sku)}</h3>
    <div style="display:flex;align-items:center;gap:10px">
      <label>转出<br><select id="convert-from">${options('sample')}</select></label>
      <span aria-hidden="true" style="font-size:20px">→</span>
      <label>转入<br><select id="convert-to">${options('priced')}</select></label>
      <label>数量<br><input id="convert-qty" type="number" min="0" step="any" style="width:90px"></label>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:10px;margin-top:16px">
      <button type="button" class="btn btn-secondary" id="convert-cancel">取消</button>
      <button type="button" class="btn btn-primary" id="convert-confirm">确认转换</button>
    </div>`;
  document.body.appendChild(dialog);
  dialog.querySelector('#convert-cancel').addEventListener('click', () => dialog.close());
  dialog.querySelector('#convert-confirm').addEventListener('click', async () => {
    const from = dialog.querySelector('#convert-from').value;
    const to = dialog.querySelector('#convert-to').value;
    const qty = Number(dialog.querySelector('#convert-qty').value);
    if (from === to) { setMessage(messageEl, '转出和转入不能是同一个池', 'error'); return; }
    if (!(qty > 0)) { setMessage(messageEl, '请输入大于 0 的数量', 'error'); return; }
    try {
      await apiPost(`/products/${product.id}/convert-pool`,
        { from_pool: from, to_pool: to, quantity: qty }, '池转换失败');
      dialog.close();
      setMessage(messageEl, '池转换完成', 'ok');
      await loadProducts();
    } catch (error) { setMessage(messageEl, error.message, 'error'); }
  });
  dialog.showModal();
  dialog.querySelector('#convert-qty').focus();
}
