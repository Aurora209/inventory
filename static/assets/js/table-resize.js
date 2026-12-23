// 表格列宽手动调整：拖动表头右边缘，宽度按页面+表序号存 localStorage
(function () {
  const KEY = 'table-col-widths:' + location.pathname;
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) { saved = {}; }

  function save() { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {} }

  function enhance(table, tableIndex) {
    if (table.dataset.resizable) return;
    table.dataset.resizable = '1';
    const ths = table.querySelectorAll('thead th');
    if (!ths.length) return;
    const widths = saved[tableIndex] || {};
    ths.forEach((th, colIndex) => {
      if (widths[colIndex]) th.style.width = widths[colIndex] + 'px';
      th.style.position = 'relative';
      const handle = document.createElement('span');
      handle.className = 'col-resize-handle';
      handle.title = '拖动调整列宽，双击恢复默认';
      th.appendChild(handle);
      handle.addEventListener('mousedown', (event) => {
        event.preventDefault();
        const startX = event.clientX;
        const startW = th.offsetWidth;
        table.style.tableLayout = 'fixed';
        function onMove(e) {
          const w = Math.max(40, startW + e.clientX - startX);
          th.style.width = w + 'px';
        }
        function onUp() {
          document.removeEventListener('mousemove', onMove);
          document.removeEventListener('mouseup', onUp);
          saved[tableIndex] = saved[tableIndex] || {};
          saved[tableIndex][colIndex] = th.offsetWidth;
          save();
        }
        document.addEventListener('mousemove', onMove);
        document.addEventListener('mouseup', onUp);
      });
      handle.addEventListener('dblclick', () => {
        th.style.width = '';
        if (saved[tableIndex]) { delete saved[tableIndex][colIndex]; save(); }
      });
    });
  }

  function scan() {
    document.querySelectorAll('table').forEach((table, i) => enhance(table, i));
  }
  scan();
  new MutationObserver(scan).observe(document.body, { childList: true, subtree: true });
})();
