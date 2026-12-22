"""审计日志路由。"""
from flask import Blueprint, request
import logging
from models.audit_log import AuditLog
from utils.api_response import APIResponse
from utils.validators import DataValidator
from utils.error_handler import handle_api_errors

logger = logging.getLogger(__name__)

audit_bp = Blueprint('audit', __name__)


@audit_bp.route('/audit/events', methods=['GET'])
@handle_api_errors
def get_audit_events():
    """获取审计事件（API 访问记录），SQL 下推分页。

    参数：
        event_type  事件类型（默认 api_access）
        start_date  起始日期 YYYY-MM-DD（可选）
        end_date    结束日期 YYYY-MM-DD（可选）
        page / per_page  分页（per_page 上限 500）
    """
    event_type = request.args.get('event_type', 'api_access').strip() or 'api_access'
    start_date = request.args.get('start_date', '').strip() or None
    end_date = request.args.get('end_date', '').strip() or None
    page = DataValidator.validate_integer(request.args.get('page', 1), 'page', min_value=1)
    per_page = DataValidator.validate_integer(
        request.args.get('per_page', 100), 'per_page', min_value=1, max_value=500
    )

    events = AuditLog.get_events_page(
        event_type=event_type,
        start_date=start_date,
        end_date=end_date,
        limit=per_page,
        offset=(page - 1) * per_page,
    )
    total = AuditLog.count_events(
        event_type=event_type,
        start_date=start_date,
        end_date=end_date,
    )

    return APIResponse.success(
        data={'events': events, 'total': total, 'page': page, 'per_page': per_page},
        message='获取审计日志成功'
    )


# 兼容前端旧端点名（login-events 实为 API 访问审计）
@audit_bp.route('/audit/login-events', methods=['GET'])
def get_login_events():
    return get_audit_events()
