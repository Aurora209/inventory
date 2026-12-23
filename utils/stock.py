"""双池库存：遗留池（只记数量不计成本）+ 计价池（正常成本）。

products.quantity = 计价池数量；products.legacy_quantity = 遗留池数量。
出库先扣遗留池、再扣计价池；采购入库只进计价池。
transactions.pool 记录每笔交易所属池，回滚按池原路退回。
"""

def ensure_stock_columns(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(products)")}
    if 'legacy_quantity' not in cols:
        conn.execute("ALTER TABLE products ADD COLUMN legacy_quantity REAL DEFAULT 0")
    tcols = {r[1] for r in conn.execute("PRAGMA table_info(transactions)")}
    if tcols and 'pool' not in tcols:
        conn.execute("ALTER TABLE transactions ADD COLUMN pool TEXT DEFAULT 'priced'")

def resolve_id(conn, product_id):
    """关联物料共享库存：沿 linked_product_id 找到主物料。"""
    seen = set()
    pid = int(product_id)
    while pid not in seen:
        seen.add(pid)
        try:
            row = conn.execute(
                'SELECT linked_product_id FROM products WHERE id=?', (pid,)).fetchone()
        except Exception:
            return pid
        if not row or not row[0]:
            return pid
        pid = int(row[0])
    return pid

def deduct(conn, product_id, quantity, include_sample=False):
    product_id = resolve_id(conn, product_id)
    """先扣遗留池再扣计价池（生产领用可 include_sample 最后扣样品池）。

    返回 [(pool, qty), ...]。调用方须先校验总量。销售出库不扣样品池。
    """
    row = conn.execute(
        'SELECT quantity, COALESCE(legacy_quantity,0) AS legacy, '
        'COALESCE(sample_quantity,0) AS sample FROM products WHERE id=?',
        (product_id,)).fetchone()
    legacy = float(row['legacy'] or 0) if row else 0.0
    priced = float(row['quantity'] or 0) if row else 0.0
    sample = float(row['sample'] or 0) if row else 0.0
    from_legacy = min(legacy, quantity)
    rest = quantity - from_legacy
    from_priced = min(priced, rest) if include_sample else rest
    from_sample = rest - from_priced if include_sample else 0.0
    conn.execute(
        'UPDATE products SET legacy_quantity=?, quantity=?, sample_quantity=?, '
        'updated_at=CURRENT_TIMESTAMP WHERE id=?',
        (legacy - from_legacy, priced - from_priced, sample - from_sample, product_id))
    parts = []
    if from_legacy > 0:
        parts.append(('legacy', from_legacy))
    if from_priced > 0:
        parts.append(('priced', from_priced))
    if from_sample > 0:
        parts.append(('sample', from_sample))
    return parts

def add(conn, product_id, quantity, pool='priced'):
    product_id = resolve_id(conn, product_id)
    col = {'legacy': 'legacy_quantity', 'sample': 'sample_quantity'}.get(pool, 'quantity')
    conn.execute(
        f'UPDATE products SET {col}=COALESCE({col},0)+?, updated_at=CURRENT_TIMESTAMP WHERE id=?',
        (quantity, product_id))

def total_available(conn, product_id):
    product_id = resolve_id(conn, product_id)
    row = conn.execute(
        'SELECT quantity, COALESCE(legacy_quantity,0) AS legacy FROM products WHERE id=?',
        (product_id,)).fetchone()
    if not row:
        return 0.0
    return float(row['quantity'] or 0) + float(row['legacy'] or 0)
