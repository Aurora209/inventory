import { apiGet, apiPost, apiRequest, buildMainNav, escapeHtml, setMessage, withButtonBusy } from './api.js?v=2026122254';
import { API_BASE } from './config.js?v=2026122254';

document.getElementById('main-nav').innerHTML = buildMainNav('database');
const statusEl = document.getElementById('page-status');
const messageEl = document.getElementById('page-message');
const backupsBody = document.getElementById('db-backups-body');

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

async function loadBackups() {
  try {
    const result = await apiGet('/database/backups', '加载备份列表失败');
    const backups = result.data?.backups || [];
    backupsBody.innerHTML = backups.length ? backups.map(b => `
      <tr>
        <td>${escapeHtml(b.filename)}</td>
        <td>${formatSize(b.size)}</td>
        <td>${escapeHtml(String(b.created_time).replace('T', ' ').slice(0, 19))}</td>
        <td><button type="button" class="btn btn-secondary btn-sm" data-restore="${escapeHtml(b.path)}">恢复</button></td>
      </tr>`).join('')
      : '<tr><td colspan="4">暂无备份</td></tr>';
    backupsBody.querySelectorAll('[data-restore]').forEach(btn => {
      btn.addEventListener('click', async () => {
        if (!confirm('确定恢复到这个备份吗？当前数据将被覆盖（恢复前会自动备份当前库）。')) return;
        await withButtonBusy(btn, async () => {
          try {
            await apiPost('/database/restore', { backup_file: btn.dataset.restore }, '恢复失败');
            setMessage(messageEl, '数据库恢复成功', 'ok');
            await loadBackups();
          } catch (error) {
            setMessage(messageEl, error.message, 'error');
          }
        });
      });
    });
    statusEl.textContent = '加载完成';
  } catch (error) {
    statusEl.textContent = '加载失败';
    setMessage(messageEl, error.message, 'error');
  }
}

document.getElementById('db-export').addEventListener('click', (event) => {
  withButtonBusy(event.currentTarget, async () => {
    const response = await fetch(`${API_BASE}/database/export`, { cache: 'no-store' });
    if (!response.ok) throw new Error('导出失败');
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename="?([^";]+)"?/);
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = match ? match[1] : 'inventory.db';
    a.click();
    URL.revokeObjectURL(url);
    setMessage(messageEl, '数据库已导出', 'ok');
  }).catch(error => setMessage(messageEl, error.message, 'error'));
});

document.getElementById('db-import').addEventListener('click', (event) => {
  const input = document.getElementById('db-import-file');
  const file = input.files?.[0];
  if (!file) {
    setMessage(messageEl, '请先选择要导入的 .db 文件', 'error');
    return;
  }
  if (!confirm(`确定导入 ${file.name} 并覆盖当前数据库吗？恢复前会自动备份当前库。`)) return;
  withButtonBusy(event.currentTarget, async () => {
    const form = new FormData();
    form.append('file', file);
    await apiRequest('/database/import', { method: 'POST', body: form }, '导入失败');
    setMessage(messageEl, '数据库导入恢复成功', 'ok');
    input.value = '';
    await loadBackups();
  }).catch(error => setMessage(messageEl, error.message, 'error'));
});

document.getElementById('db-backup-now').addEventListener('click', (event) => {
  withButtonBusy(event.currentTarget, async () => {
    await apiPost('/database/backup', {}, '备份失败');
    setMessage(messageEl, '备份创建成功', 'ok');
    await loadBackups();
  }).catch(error => setMessage(messageEl, error.message, 'error'));
});

loadBackups();
