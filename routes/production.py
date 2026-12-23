from flask import Blueprint, request, jsonify
import logging
from models.production import ProductionPlan
from utils.api_response import APIResponse

logger = logging.getLogger(__name__)

production_bp = Blueprint('production', __name__)

@production_bp.route('/production', methods=['GET'])
def get_production_plans():
    """获取生产计划列表"""
    try:
        logger.debug('get_production_plans called with args: %s', dict(request.args))
        status = request.args.get('status')

        plans = ProductionPlan.get_all(status=status if status else None)
        return APIResponse.success(data=plans, message='获取生产计划成功')
    except Exception as e:
        logger.exception('Error in get_production_plans: %s', e)
        return APIResponse.internal_error()

@production_bp.route('/production', methods=['POST'])
def create_production_plan():
    """创建生产计划"""
    try:
        logger.debug('create_production_plan called')
        data = request.get_json()

        required_fields = ['product_id', 'quantity', 'scheduled_date']
        for field in required_fields:
            if not data.get(field):
                logger.warning('Missing required field for production plan: %s', field)
                return APIResponse.error(f'{field}不能为空', code=400, error_code='VALIDATION_ERROR')

        plan = ProductionPlan.create(
            product_id=data['product_id'],
            quantity=data['quantity'],
            scheduled_date=data['scheduled_date'],
            notes=data.get('notes')
        )

        return APIResponse.created(data=plan, message='创建生产计划成功')
    except Exception as e:
        logger.exception('Error in create_production_plan: %s', e)
        return APIResponse.internal_error()

@production_bp.route('/production/<int:plan_id>', methods=['DELETE'])
def delete_production_plan(plan_id):
    """删除生产计划"""
    try:
        logger.debug('delete_production_plan called with id: %s', plan_id)
        result = ProductionPlan.delete(plan_id)
        return APIResponse.success(data={'deleted_count': result}, message='生产计划删除成功')
    except ValueError as e:
        logger.warning('ValueError in delete_production_plan: %s', e)
        return APIResponse.error(str(e), code=400, error_code='VALIDATION_ERROR')
    except Exception as e:
        logger.exception('Error in delete_production_plan: %s', e)
        return APIResponse.internal_error()

@production_bp.route('/production/<int:plan_id>', methods=['PUT'])
def update_production_plan(plan_id):
    """更新生产计划"""
    try:
        logger.debug('update_production_plan called with id: %s', plan_id)
        data = request.get_json(silent=True) or {}

        # 更新生产计划
        plan = ProductionPlan.update(
            plan_id=plan_id,
            product_id=data.get('product_id'),
            quantity=data.get('quantity'),
            scheduled_date=data.get('scheduled_date'),
            status=data.get('status'),
            notes=data.get('notes'),
            produced_quantity=data.get('produced_quantity')
        )

        return APIResponse.success(data=plan, message='更新生产计划成功')
    except ValueError as e:
        logger.warning('ValueError in update_production_plan: %s', e)
        return APIResponse.error(str(e), code=400, error_code='VALIDATION_ERROR')
    except Exception as e:
        logger.exception('Error in update_production_plan: %s', e)
        return APIResponse.internal_error()


@production_bp.route('/production/<int:plan_id>/loss', methods=['POST'])
def record_production_loss(plan_id):
    """记录生产实际损耗"""
    try:
        data = request.get_json(silent=True) or {}
        items = data.get('items')
        if not isinstance(items, list) or not items:
            return APIResponse.error('items 不能为空', code=400, error_code='VALIDATION_ERROR')
        result = ProductionPlan.record_loss(plan_id, items)
        return APIResponse.success(data=result, message='损耗已记录')
    except ValueError as e:
        return APIResponse.error(str(e), code=400, error_code='VALIDATION_ERROR')
    except Exception as e:
        logger.exception('Error in record_production_loss: %s', e)
        return APIResponse.internal_error()


@production_bp.route('/production/<int:plan_id>/loss', methods=['GET'])
def list_production_loss(plan_id):
    """查询生产计划损耗历史"""
    try:
        from utils.database import get_db_connection
        with get_db_connection() as conn:
            rows = conn.execute(
                "SELECT t.id, t.quantity, t.unit_price, t.total_value, t.transaction_date, t.notes, t.pool, "
                "p.name AS material_name, p.sku AS material_sku, p.unit AS material_unit "
                "FROM transactions t JOIN products p ON p.id = t.product_id "
                "WHERE t.reference_no = ? ORDER BY t.id DESC", (f'LOSS-{plan_id}',)).fetchall()
        return APIResponse.success(data=[dict(r) for r in rows])
    except Exception as e:
        logger.exception('Error in list_production_loss: %s', e)
        return APIResponse.internal_error()


@production_bp.route('/production/<int:plan_id>/loss/<int:txn_id>', methods=['PUT', 'DELETE'])
def modify_production_loss(plan_id, txn_id):
    """编辑/删除一条损耗记录，库存按差额回补或扣减（同池）。"""
    try:
        from utils.database import get_db_connection
        from utils import stock as stock_pools
        with get_db_connection() as conn:
            try:
                row = conn.execute(
                    'SELECT * FROM transactions WHERE id = ? AND reference_no = ?',
                    (txn_id, f'LOSS-{plan_id}')).fetchone()
                if row is None:
                    return APIResponse.error('损耗记录不存在', code=404, error_code='NOT_FOUND')
                pid, pool = int(row['product_id']), row['pool'] or 'priced'
                old_qty = float(row['quantity'])
                if request.method == 'DELETE':
                    stock_pools.add(conn, pid, old_qty, pool)
                    conn.execute('DELETE FROM transactions WHERE id = ?', (txn_id,))
                    conn.commit()
                    return APIResponse.success(message='损耗记录已删除，库存已回补')
                data = request.get_json(silent=True) or {}
                new_qty = float(data.get('quantity') or 0)
                if new_qty <= 0:
                    return APIResponse.error('损耗数量必须大于 0（删除请用删除按钮）',
                                             code=400, error_code='VALIDATION_ERROR')
                delta = new_qty - old_qty
                if delta > 0:
                    prod = conn.execute(
                        'SELECT quantity, COALESCE(legacy_quantity,0) AS legacy_quantity, '
                        'COALESCE(sample_quantity,0) AS sample_quantity FROM products WHERE id = ?',
                        (pid,)).fetchone()
                    current = (float(prod['quantity'] or 0) + float(prod['legacy_quantity'] or 0)
                               + float(prod['sample_quantity'] or 0))
                    if delta > current + 1e-9:
                        return APIResponse.error('库存不足，无法增加损耗', code=400,
                                                 error_code='VALIDATION_ERROR')
                    stock_pools.deduct(conn, pid, delta, include_sample=True)
                elif delta < 0:
                    stock_pools.add(conn, pid, -delta, pool)
                price = float(row['unit_price'] or 0)
                conn.execute(
                    'UPDATE transactions SET quantity = ?, total_value = ? WHERE id = ?',
                    (new_qty, new_qty * price, txn_id))
                conn.commit()
                return APIResponse.success(message='损耗记录已更新')
            except Exception:
                conn.rollback()
                raise
    except Exception as e:
        logger.exception('Error in modify_production_loss: %s', e)
        return APIResponse.internal_error()
