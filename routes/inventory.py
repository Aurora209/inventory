from flask import Blueprint, request
import logging
from datetime import datetime
from utils.api_response import APIResponse
from utils.database import get_db_connection

logger = logging.getLogger(__name__)

inventory_bp = Blueprint('inventory', __name__)

@inventory_bp.route('/inventory/check', methods=['POST'])
def inventory_check():
    """库存盘点"""
    try:
        logger.debug('inventory_check called')
        data = request.get_json(silent=True) or {}
        items = data.get('items', [])

        if not isinstance(items, list) or not items:
            logger.warning('盘点项目为空')
            return APIResponse.error('盘点项目不能为空', code=400, error_code='VALIDATION_ERROR')
        
        check_results = []
        with get_db_connection() as conn:
            try:
                for item in items:
                    if not isinstance(item, dict):
                        return APIResponse.error('盘点项目格式错误', code=400, error_code='VALIDATION_ERROR')

                    product_id = item.get('product_id')
                    submitted_system_quantity = item.get('system_quantity')
                    actual_quantity = item.get('actual_quantity')
                    
                    if product_id is None or actual_quantity is None:
                        continue
                    
                    try:
                        product_id = int(product_id)
                        actual_quantity = float(actual_quantity)
                    except (TypeError, ValueError):
                        return APIResponse.error('实际库存数量必须为数字', code=400, error_code='VALIDATION_ERROR')
                    if actual_quantity < 0:
                        return APIResponse.error('实际库存数量不能为负数', code=400, error_code='VALIDATION_ERROR')
                    
                    # 更新产品库存：以后端当前库存为准，避免前端显示值过期导致盘点不生效或重复累加
                    product = conn.execute('SELECT id, quantity, COALESCE(legacy_quantity,0) AS legacy_quantity, price FROM products WHERE id = ?', (product_id,)).fetchone()
                    if product:
                        system_quantity = float(product['quantity'] or 0)
                        system_legacy = float(product['legacy_quantity'] or 0)
                        # actual_quantity=计价池实盘；actual_legacy_quantity=遗留池实盘（缺省保持不变）
                        actual_legacy = item.get('actual_legacy_quantity')
                        actual_legacy = system_legacy if actual_legacy is None else float(actual_legacy)
                        if actual_legacy < 0:
                            return APIResponse.error('实际遗留库存不能为负数', code=400, error_code='VALIDATION_ERROR')
                        adjust_quantity = actual_quantity - system_quantity
                        adjust_legacy = actual_legacy - system_legacy
                        now = datetime.now()
                        for pool, adjust, sys_qty, act_qty in (
                                ('priced', adjust_quantity, system_quantity, actual_quantity),
                                ('legacy', adjust_legacy, system_legacy, actual_legacy)):
                            if adjust == 0:
                                continue
                            unit_price = float(product['price'] or 0) if pool == 'priced' else 0
                            conn.execute(
                                '''INSERT INTO transactions (product_id, transaction_type, quantity, unit_price, total_value,
                                                          reference_no, transaction_date, notes, pool)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                                (product_id, 'in' if adjust > 0 else 'out', abs(adjust), unit_price,
                                 abs(adjust) * unit_price,
                                 f'CHECK-{now.strftime("%Y%m%d%H%M%S")}', now.strftime('%Y-%m-%d'),
                                 f'库存盘点调整({pool}): 系统数量 {sys_qty}, 实际数量 {act_qty}', pool))
                            col = 'legacy_quantity' if pool == 'legacy' else 'quantity'
                            conn.execute(
                                f'UPDATE products SET {col} = COALESCE({col},0) + ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
                                (adjust, product_id))
                        check_results.append({
                            'product_id': product_id,
                            'submitted_system_quantity': submitted_system_quantity,
                            'system_quantity': system_quantity,
                            'actual_quantity': actual_quantity,
                            'difference': adjust_quantity,
                            'system_legacy_quantity': system_legacy,
                            'actual_legacy_quantity': actual_legacy,
                            'legacy_difference': adjust_legacy,
                        })
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        
        return APIResponse.success(
            data={'results': check_results},
            message='库存盘点完成'
        )

    except Exception as e:
        logger.exception('Error in inventory_check: %s', e)
        return APIResponse.internal_error()
