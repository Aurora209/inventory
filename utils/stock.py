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

def deduct(conn, product_id, quantity):
    """先扣遗留池再扣计价池，返回 [(pool, qty), ...]。调用方须先校验总量。"""
    row = conn.execute(
        'SELECT quantity, COALESCE(legacy_quantity,0) AS legacy FROM products WHERE id=?',
        (product_id,)).fetchone()
    legacy = float(row['legacy'] or 0) if row else 0.0
    priced = float(row['quantity'] or 0) if row else 0.0
    from_legacy = min(legacy, quantity)
    from_priced = quantity - from_legacy
    conn.execute(
        'UPDATE products SET legacy_quantity=?, quantity=?, updated_at=CURRENT_TIMESTAMP WHERE id=?',
        (legacy - from_legacy, priced - from_priced, product_id))
    parts = []
    if from_legacy > 0:
        parts.append(('legacy', from_legacy))
    if from_priced > 0:
        parts.append(('priced', from_priced))
    return parts

def add(conn, product_id, quantity, pool='priced'):
    col = {'legacy': 'legacy_quantity', 'sample': 'sample_quantity'}.get(pool, 'quantity')
    conn.execute(
        f'UPDATE products SET {col}=COALESCE({col},0)+?, updated_at=CURRENT_TIMESTAMP WHERE id=?',
        (quantity, product_id))

def total_available(conn, product_id):
    row = conn.execute(
        'SELECT quantity, COALESCE(legacy_quantity,0) AS legacy FROM products WHERE id=?',
        (product_id,)).fetchone()
    if not row:
        return 0.0
    return float(row['quantity'] or 0) + float(row['legacy'] or 0)
