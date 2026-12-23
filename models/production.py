"""生产计划模型。

库存联动口径（2026-12-22 起）：以 produced_quantity 的增量为准。
进度增加时按展开后的 BOM 扣物料、成品入库；进度调减时反向冲回。
所有库存变动与计划更新在同一事务内完成，任一物料不足整次拒绝。
交易记录 reference_no 为 PROD-<计划ID>。在此之前已完成的历史计划
不追溯补扣，只对今后的增量生效。
"""
from datetime import datetime

from models.base import BaseModel
from utils.database import serialize_rows

# 单位换算：同维度内按系数换算（与 BOM.convert_unit_price 的口径一致，
# 计数单位 个/件/套/箱/包 之间按 1:1，与既有成本换算保持一致）
_UNIT_GROUPS = [
    {'kg': 1000, 'g': 1, 'mg': 0.001},
    {'l': 1000, 'ml': 1, 'm³': 1000000, 'm3': 1000000},
    {'个': 1, '件': 1, '套': 1, '箱': 1, '包': 1},
]


def convert_quantity(quantity, from_unit, to_unit):
    """把 quantity 从 from_unit 换算到 to_unit；无法换算时抛 ValueError。"""
    from_unit = str(from_unit or '').strip()
    to_unit = str(to_unit or '').strip()
    if from_unit.lower() == to_unit.lower():
        return float(quantity)
    for group in _UNIT_GROUPS:
        if from_unit.lower() in group and to_unit.lower() in group:
            return float(quantity) * group[from_unit.lower()] / group[to_unit.lower()]
    raise ValueError(
        f"单位无法换算：BOM 单位「{from_unit}」与库存单位「{to_unit}」不兼容，"
        "请先统一单位再更新生产进度"
    )


class ProductionPlan(BaseModel):
    """生产计划模型"""

    TABLE_NAME = 'production_plans'

    @classmethod
    def create_table(cls):
        """创建生产计划表"""
        query = '''
            CREATE TABLE IF NOT EXISTS production_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                produced_quantity INTEGER DEFAULT 0,
                scheduled_date DATE NOT NULL,
                status TEXT DEFAULT 'pending',
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (product_id) REFERENCES products (id)
            )
        '''
        cls.execute_query(query)

    @classmethod
    def get_all(cls, status=None):
        """获取所有生产计划"""
        query = '''
            SELECT pp.*, p.name as product_name, p.sku as product_sku
            FROM production_plans pp
            JOIN products p ON pp.product_id = p.id
            WHERE 1=1
        '''
        params = []

        if status:
            query += ' AND pp.status = ?'
            params.append(status)

        query += ' ORDER BY pp.scheduled_date DESC, pp.created_at DESC'

        rows = cls.execute_query(query, params)
        return serialize_rows(rows)

    @classmethod
    def create(cls, product_id, quantity, scheduled_date, notes=None):
        """创建生产计划"""
        query = '''
            INSERT INTO production_plans (product_id, quantity, scheduled_date, notes)
            VALUES (?, ?, ?, ?)
        '''
        from utils.database import get_db_connection
        with get_db_connection() as conn:
            try:
                cursor = conn.execute(query, (product_id, quantity, scheduled_date, notes))
                plan_id = cursor.lastrowid
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return cls.get_by_id(plan_id)

    @classmethod
    def get_by_id(cls, plan_id):
        """根据ID获取生产计划"""
        query = '''
            SELECT pp.*, p.name as product_name, p.sku as product_sku
            FROM production_plans pp
            JOIN products p ON pp.product_id = p.id
            WHERE pp.id = ?
        '''
        rows = cls.execute_query(query, (plan_id,))
        return serialize_rows(rows)[0] if rows else None

    @classmethod
    def delete(cls, plan_id):
        """删除生产计划；已生产的计划须先把已生产数量调为 0（冲回库存）才能删。"""
        existing = cls.get_by_id(plan_id)
        if not existing:
            raise ValueError('生产计划不存在')
        if float(existing.get('produced_quantity') or 0) > 0:
            raise ValueError(
                '该计划已有已生产数量并已联动库存，不能直接删除；'
                '请先把已生产数量调为 0 冲回库存后再删除'
            )

        query = 'DELETE FROM production_plans WHERE id = ?'
        return cls.execute_update(query, (plan_id,))

    @classmethod
    def _material_requirements(cls, product_id, produced_delta):
        """展开 BOM，汇总本次增量需要的物料（换算到各物料的库存单位）。

        返回 (requirements, unit_cost)：requirements 为
        {material_id: {'quantity': 库存单位数量, 'name':, 'sku':, 'unit':}}，
        unit_cost 为每件成品的物料成本（无 BOM 时为 None）。
        """
        from models.bom import BOM

        items = BOM.get_by_product_with_components(product_id)
        requirements = {}
        total_cost = 0.0
        for item in items:
            per_unit = float(item.get('quantity_required') or 0)
            if per_unit <= 0:
                continue
            bom_unit = item.get('unit') or item.get('material_unit') or '个'
            stock_unit = item.get('material_unit') or bom_unit
            qty_stock = convert_quantity(per_unit * abs(produced_delta), bom_unit, stock_unit)
            material_id = int(item['material_id'])
            entry = requirements.setdefault(material_id, {
                'non_stock': bool(item.get('material_non_stock')) or bool(item.get('cost_only')),
                'quantity': 0.0,
                'name': item.get('material_name') or str(material_id),
                'sku': item.get('material_sku') or '',
                'unit': stock_unit,
            })
            entry['quantity'] += qty_stock
            # item_cost 是每件成品该物料的成本（已按 BOM 单位换算价格）
            total_cost += float(item.get('item_cost') or 0) * abs(produced_delta)

        unit_cost = (total_cost / abs(produced_delta)) if items and produced_delta else None
        return requirements, unit_cost

    @classmethod
    def _apply_produced_delta(cls, conn, plan, delta, requirements, unit_cost):
        """在调用方事务内按 delta 增减库存并写交易记录。delta>0 生产，<0 冲回。"""
        if not delta:
            return
        plan_id = plan['id']
        product_id = int(plan['product_id'])
        reference_no = f'PROD-{plan_id}'
        today = datetime.now().date().isoformat()
        amount = abs(float(delta))

        def record(pid, txn_type, qty, unit_price, notes, pool='priced'):
            conn.execute(
                '''
                INSERT INTO transactions (product_id, transaction_type, quantity, unit_price,
                                          total_value, reference_no, transaction_date, notes, pool)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (pid, txn_type, qty, unit_price, qty * unit_price,
                 reference_no, today, notes, pool)
            )

        def product_row(pid):
            return conn.execute(
                'SELECT name, sku, quantity, COALESCE(legacy_quantity,0) AS legacy_quantity, COALESCE(sample_quantity,0) AS sample_quantity, price, unit FROM products WHERE id = ?', (pid,)
            ).fetchone()

        if delta > 0:
            # 先全部校验物料库存，任一不足整次拒绝（不做部分扣减）
            from utils import stock as _sp
            for material_id, req in requirements.items():
                if req.get('non_stock'):
                    continue
                material_id = _sp.resolve_id(conn, material_id)
                row = product_row(material_id)
                if row is None:
                    raise ValueError(f"物料 {req['name']} 不存在，无法扣减库存")
                current = (float(row['quantity'] or 0) + float(row['legacy_quantity'] or 0)
                           + float(row['sample_quantity'] or 0))
                if req['quantity'] > current + 1e-9:
                    label = req['name'] + (f"（{req['sku']}）" if req['sku'] else '')
                    raise ValueError(
                        f"物料库存不足：{label} 现有 {current:g}{req['unit']}，"
                        f"本次生产需要 {req['quantity']:g}{req['unit']}，请先补货"
                    )
            from utils import stock as stock_pools
            for material_id, req in requirements.items():
                if req.get('non_stock'):
                    continue
                row = product_row(material_id)
                for pool, qty in stock_pools.deduct(conn, material_id, req['quantity'], include_sample=True):
                    record(material_id, 'out', qty, float(row['price'] or 0),
                           f'生产计划 #{plan_id} 物料消耗' + ({'legacy': '（遗留库存）', 'sample': '（样品）'}.get(pool, '')), pool)
            # 成品入库：按物料成本做移动加权平均（无 BOM 时沿用现价）
            row = product_row(product_id)
            if row is None:
                raise ValueError('生产计划的产品不存在')
            current_qty = float(row['quantity'] or 0)
            current_price = float(row['price'] or 0)
            inbound_price = unit_cost if unit_cost is not None else current_price
            new_qty = current_qty + amount
            if new_qty > 0:
                new_price = ((current_qty * current_price) + (amount * inbound_price)) / new_qty
                conn.execute(
                    'UPDATE products SET quantity = ?, price = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
                    (new_qty, new_price, product_id)
                )
            else:
                conn.execute(
                    'UPDATE products SET quantity = quantity + ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
                    (amount, product_id)
                )
            record(product_id, 'in', amount, inbound_price, f'生产计划 #{plan_id} 成品入库')
        else:
            # 冲回：先确认成品库存够扣（可能已被销售出库）
            row = product_row(product_id)
            if row is None:
                raise ValueError('生产计划的产品不存在')
            current_qty = float(row['quantity'] or 0)
            if amount > current_qty + 1e-9:
                label = (row['name'] or str(product_id)) + (f"（{row['sku']}）" if row['sku'] else '')
                raise ValueError(
                    f"成品库存不足，无法调减生产进度：{label} 现有 {current_qty:g}{row['unit'] or ''}，"
                    f"需要冲回 {amount:g}{row['unit'] or ''}"
                )
            conn.execute(
                'UPDATE products SET quantity = quantity - ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
                (amount, product_id)
            )
            record(product_id, 'out', amount, float(row['price'] or 0),
                   f'生产计划 #{plan_id} 进度调减冲回成品')
            for material_id, req in requirements.items():
                if req.get('non_stock'):
                    continue
                mrow = product_row(material_id)
                if mrow is None:
                    continue
                conn.execute(
                    'UPDATE products SET quantity = quantity + ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
                    (req['quantity'], material_id)
                )
                record(material_id, 'in', req['quantity'], float(mrow['price'] or 0),
                       f'生产计划 #{plan_id} 进度调减退回物料')

    @classmethod
    def record_loss(cls, plan_id, items):
        """记录生产实际损耗：按遗留→计价→样品扣库存，写损耗交易；任一不足整批拒绝。"""
        plan = cls.get_by_id(plan_id)
        if not plan:
            raise ValueError('生产计划不存在')
        if not items:
            raise ValueError('损耗明细不能为空')
        from utils.database import get_db_connection
        from utils import stock as stock_pools
        today = datetime.now().date().isoformat()
        with get_db_connection() as conn:
            try:
                rows = {}
                for it in items:
                    mid = int(it['material_id'])
                    qty = float(it['quantity'])
                    if qty <= 0:
                        raise ValueError('损耗数量必须大于 0')
                    row = conn.execute(
                        'SELECT name, sku, quantity, COALESCE(legacy_quantity,0) AS legacy_quantity, '
                        'COALESCE(sample_quantity,0) AS sample_quantity, price, unit, '
                        'COALESCE(non_stock,0) AS non_stock FROM products WHERE id = ?', (mid,)).fetchone()
                    if row is None:
                        raise ValueError(f'物料 {mid} 不存在')
                    if row['non_stock']:
                        raise ValueError(f"{row['name']} 是非库存物料，无需记录损耗")
                    current = (float(row['quantity'] or 0) + float(row['legacy_quantity'] or 0)
                               + float(row['sample_quantity'] or 0))
                    if qty > current + 1e-9:
                        raise ValueError(
                            f"物料库存不足：{row['name']} 现有 {current:g}{row['unit'] or ''}，损耗 {qty:g} 超出库存")
                    rows[mid] = (row, qty)
                for mid, (row, qty) in rows.items():
                    for pool, part in stock_pools.deduct(conn, mid, qty, include_sample=True):
                        note = f'生产计划 #{plan_id} 物料损耗' + (
                            {'legacy': '（遗留库存）', 'sample': '（样品）'}.get(pool, ''))
                        conn.execute(
                            'INSERT INTO transactions (product_id, transaction_type, quantity, unit_price, '
                            'total_value, reference_no, transaction_date, notes, pool) '
                            "VALUES (?, 'out', ?, ?, ?, ?, ?, ?, ?)",
                            (mid, part, float(row['price'] or 0), part * float(row['price'] or 0),
                             f'LOSS-{plan_id}', today, note, pool))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return {'plan_id': plan_id, 'items': len(rows)}

    @classmethod
    def update(cls, plan_id, product_id=None, quantity=None, scheduled_date=None,
               status=None, notes=None, produced_quantity=None):
        """更新生产计划；produced_quantity 变化时在同一事务内联动库存。"""
        existing = cls.get_by_id(plan_id)
        if not existing:
            raise ValueError('生产计划不存在')

        old_produced = float(existing.get('produced_quantity') or 0)
        new_quantity = float(quantity) if quantity is not None else float(existing['quantity'])
        new_status = status if status is not None else existing.get('status')

        if produced_quantity is not None:
            new_produced = float(produced_quantity)
        elif new_status == 'completed' and existing.get('status') != 'completed':
            # 直接标记完成而未给已生产数量时，视为全部生产完成
            new_produced = new_quantity
        else:
            new_produced = old_produced

        if new_produced < 0:
            raise ValueError('已生产数量不能为负数')
        if new_produced > new_quantity:
            raise ValueError(
                f'已生产数量（{new_produced:g}）不能超过计划数量（{new_quantity:g}）'
            )
        if product_id is not None and int(product_id) != int(existing['product_id']) and old_produced > 0:
            raise ValueError('该计划已有已生产数量并已联动库存，不能更换产品；请先把已生产数量调为 0')
        # 状态机兜底：已完成/已取消计划不能再改进度或复活（仅允许改备注/日期）
        if existing.get('status') in ('completed', 'cancelled'):
            if new_produced != old_produced or (status is not None and status != existing.get('status')):
                label = '已完成' if existing.get('status') == 'completed' else '已取消'
                raise ValueError(f'{label}的生产计划不能再修改进度或状态')

        delta = new_produced - old_produced
        # BOM 展开走只读查询，先在写事务外算好需求
        requirements, unit_cost = ({}, None)
        if delta:
            requirements, unit_cost = cls._material_requirements(existing['product_id'], delta)

        updates = []
        params = []
        if product_id is not None:
            updates.append('product_id = ?')
            params.append(product_id)
        if quantity is not None:
            updates.append('quantity = ?')
            params.append(quantity)
        if scheduled_date is not None:
            updates.append('scheduled_date = ?')
            params.append(scheduled_date)
        if status is not None:
            updates.append('status = ?')
            params.append(status)
        if notes is not None:
            updates.append('notes = ?')
            params.append(notes)
        if produced_quantity is not None or new_produced != old_produced:
            updates.append('produced_quantity = ?')
            params.append(new_produced)
        updates.append('updated_at = CURRENT_TIMESTAMP')

        from utils.database import get_db_connection
        with get_db_connection() as conn:
            try:
                if delta:
                    cls._apply_produced_delta(conn, existing, delta, requirements, unit_cost)
                conn.execute(
                    f'UPDATE production_plans SET {", ".join(updates)} WHERE id = ?',
                    params + [plan_id]
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return cls.get_by_id(plan_id)
