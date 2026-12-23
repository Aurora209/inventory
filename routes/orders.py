"""订单相关路由。"""
from flask import Blueprint, request, current_app
import logging
from models.order import Order
from services.order_service import OrderService
from utils.api_response import APIResponse
from utils.error_handler import handle_api_errors, validate_required_fields
from utils.validators import OrderValidator, DataValidator

logger = logging.getLogger(__name__)

orders_bp = Blueprint('orders', __name__)

@orders_bp.route('/orders', methods=['GET'])
@handle_api_errors
def get_orders():
    """获取订单列表"""
    logger.debug("获取订单列表请求: %s", dict(request.args))
    
    order_type = request.args.get('order_type', '').strip() or None
    status = request.args.get('status', '').strip() or None
    search = request.args.get('search', '').strip().lower() or None
    supplier_filter = request.args.get('supplier', '').strip().lower() or None
    product_filter = request.args.get('product', '').strip().lower() or None
    page = DataValidator.validate_integer(request.args.get('page', 1), 'page', min_value=1)
    per_page = DataValidator.validate_integer(request.args.get('per_page', 20), 'per_page', min_value=1, max_value=100)
    
    # 验证订单类型
    if order_type and order_type not in ['purchase', 'sales']:
        return APIResponse.error("订单类型必须是 'purchase' 或 'sales'")
    
    # 验证状态
    if status and status not in ['pending', 'completed', 'cancelled']:
        return APIResponse.error("订单状态无效")
    
    # 获取订单数据（搜索/筛选/分页全部 SQL 下推，不再全量加载）
    orders, total = Order.get_orders_page(
        order_type=order_type,
        status=status,
        search=search,
        supplier=supplier_filter,
        product=product_filter,
        page=page,
        per_page=per_page
    )

    return APIResponse.paginated(
        data=orders,
        total=total,
        page=page,
        per_page=per_page,
        message="获取订单列表成功"
    )

@orders_bp.route('/orders', methods=['POST'])
@handle_api_errors
@validate_required_fields('order_type', 'customer_supplier', 'order_date')
def create_order():
    """创建订单"""
    logger.info("创建订单请求")
    data = request.get_json()
    
    if not data:
        return APIResponse.error("请求数据不能为空")
    
    current_app.logger.info("收到创建订单请求: %s", data)
    
    # 委托到 OrderService 处理创建、完成状态交易和库存同步，确保写入在同一事务内完成
    order = OrderService.create_order(data)
    
    logger.info("订单创建成功: ID=%s, 订单号=%s", order['id'], order.get('order_number'))
    return APIResponse.created(
        data=order,
        message="订单创建成功",
        location=f"/api/orders/{order['id']}"
    )

@orders_bp.route('/orders/<int:order_id>', methods=['GET'])
@handle_api_errors
def get_order(order_id):
    """获取单个订单详情"""
    logger.debug("获取订单详情: ID=%s", order_id)
    
    DataValidator.validate_integer(order_id, 'order_id', min_value=1)
    
    order = Order.get_by_id(order_id)
    if not order:
        return APIResponse.not_found("订单不存在")
    
    return APIResponse.success(
        data=order,
        message="获取订单详情成功"
    )

@orders_bp.route('/orders/<int:order_id>', methods=['PUT'])
@handle_api_errors
def update_order(order_id):
    """更新订单"""
    logger.info("更新订单请求: ID=%s", order_id)
    data = request.get_json()
    
    DataValidator.validate_integer(order_id, 'order_id', min_value=1)
    
    if not data:
        return APIResponse.error("请求数据不能为空")
    
    current_app.logger.info("更新订单 %s: %s", order_id, data)
    
    # 委托到 OrderService 处理更新逻辑
    order = OrderService.update_order(order_id, data)
    
    logger.info("订单更新成功: ID=%s", order_id)
    return APIResponse.success(
        data=order,
        message="订单更新成功"
    )

def _delete_order_by_id(order_id):
    """删除订单的共享处理逻辑。"""
    logger.info("删除订单请求: ID=%s", order_id)

    DataValidator.validate_integer(order_id, 'order_id', min_value=1)

    result = Order.delete(order_id)

    logger.info("订单删除成功: ID=%s", order_id)
    return APIResponse.success(
        data={'deleted_count': result},
        message="订单删除成功"
    )

@orders_bp.route('/orders/<int:order_id>', methods=['DELETE'])
@handle_api_errors
def delete_order(order_id):
    """删除订单"""
    return _delete_order_by_id(order_id)

@orders_bp.route('/orders/<int:order_id>/delete', methods=['POST'])
@handle_api_errors
def post_delete_order(order_id):
    """删除订单（POST 兼容端点，供前端在 DELETE 被环境拦截时使用）。"""
    return _delete_order_by_id(order_id)

@orders_bp.route('/orders/<int:order_id>/complete', methods=['POST'])
@handle_api_errors
def complete_order(order_id):
    """完成订单"""
    logger.info("完成订单请求: ID=%s", order_id)
    
    DataValidator.validate_integer(order_id, 'order_id', min_value=1)
    
    # 获取订单
    order = Order.get_by_id(order_id)
    if not order:
        return APIResponse.not_found("订单不存在")
    
    if order['status'] == 'completed':
        return APIResponse.error("订单已经是完成状态")
    
    # 更新订单状态为完成
    updated_order = OrderService.update_order(order_id, {'status': 'completed'})
    
    logger.info("订单完成成功: ID=%s", order_id)
    return APIResponse.success(
        data=updated_order,
        message="订单完成成功"
    )

@orders_bp.route('/orders/<int:order_id>/revert', methods=['POST'])
@handle_api_errors
def revert_order(order_id):
    """将已完成订单恢复为待处理"""
    logger.info("恢复订单请求: ID=%s", order_id)
    
    DataValidator.validate_integer(order_id, 'order_id', min_value=1)
    
    order = Order.get_by_id(order_id)
    if not order:
        return APIResponse.not_found("订单不存在")
    
    if order['status'] != 'completed':
        return APIResponse.error("只有已完成的订单才能恢复为待处理")
    
    updated_order = OrderService.update_order(order_id, {'status': 'pending'})
    
    logger.info("订单恢复成功: ID=%s", order_id)
    return APIResponse.success(
        data=updated_order,
        message="已恢复为待处理"
    )

@orders_bp.route('/orders/<int:order_id>/cancel', methods=['POST'])
@handle_api_errors
def cancel_order(order_id):
    """取消订单"""
    logger.info("取消订单请求: ID=%s", order_id)
    
    DataValidator.validate_integer(order_id, 'order_id', min_value=1)
    
    # 获取订单
    order = Order.get_by_id(order_id)
    if not order:
        return APIResponse.not_found("订单不存在")
    
    if order['status'] == 'cancelled':
        return APIResponse.error("订单已经是取消状态")
    
    # 更新订单状态为取消
    updated_order = OrderService.update_order(order_id, {'status': 'cancelled'})
    
    logger.info("订单取消成功: ID=%s", order_id)
    return APIResponse.success(
        data=updated_order,
        message="订单取消成功"
    )

@orders_bp.route('/orders/stats', methods=['GET'])
@handle_api_errors
def get_order_stats():
    """获取订单统计（SQL 聚合，不再全量加载订单）"""
    logger.debug("获取订单统计请求")
    
    stats = Order.get_statistics()
    
    return APIResponse.success(
        data=stats,
        message="获取订单统计成功"
    )


@orders_bp.route('/orders/<int:order_id>/packing', methods=['PUT'])
@handle_api_errors
def update_order_packing(order_id):
    """只更新装箱配置（每箱数量/包装规格），不触碰库存与交易记录。

    装箱单保存此前走整单 PUT，已完成订单会触发库存回滚重建；
    专用接口按明细行 id 更新，避免库存抖动与销售单库存校验误伤。
    """
    from utils.database import db_manager
    data = request.get_json(silent=True) or {}
    items = data.get('items')
    if not isinstance(items, list) or not items:
        return APIResponse.error('items 不能为空', code=400, error_code='VALIDATION_ERROR')
    with db_manager.get_connection() as conn:
        exists = conn.execute('SELECT id FROM orders WHERE id = ?', (order_id,)).fetchone()
        if not exists:
            return APIResponse.error('订单不存在', code=404, error_code='NOT_FOUND')
        for item in items:
            item_id = item.get('id')
            units_per_box = item.get('units_per_box', 1)
            packaging = item.get('packaging', '')
            if not isinstance(units_per_box, (int, float)) or units_per_box < 1:
                return APIResponse.error('每箱数量必须大于等于 1', code=400, error_code='VALIDATION_ERROR')
            cursor = conn.execute(
                'UPDATE order_items SET units_per_box = ?, packaging = ? WHERE id = ? AND order_id = ?',
                (int(units_per_box), str(packaging or ''), item_id, order_id)
            )
            if cursor.rowcount == 0:
                conn.rollback()
                return APIResponse.error(f'订单明细不存在: {item_id}', code=400, error_code='VALIDATION_ERROR')
        conn.commit()
    return APIResponse.success(message='装箱配置已保存')


@orders_bp.route('/orders/counterparts', methods=['GET'])
@handle_api_errors
def get_order_counterparts():
    """供应商/客户下拉选项：按订单类型返回去重名称与订单数。"""
    from utils.database import db_manager, serialize_rows
    order_type = request.args.get('order_type', '').strip() or None
    if order_type and order_type not in ['purchase', 'sales']:
        return APIResponse.error("订单类型必须是 'purchase' 或 'sales'")
    sql = """SELECT customer_supplier AS name, COUNT(*) AS order_count
             FROM orders
             WHERE customer_supplier IS NOT NULL AND TRIM(customer_supplier) != ''"""
    params = []
    if order_type:
        sql += ' AND order_type = ?'
        params.append(order_type)
    sql += ' GROUP BY customer_supplier ORDER BY order_count DESC, name'
    with db_manager.get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return APIResponse.success(data=serialize_rows(rows), message='获取往来方列表成功')
