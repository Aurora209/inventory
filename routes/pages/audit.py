"""审计日志页面路由。"""
from flask import Blueprint, render_template


audit_page_bp = Blueprint('audit_page', __name__)


@audit_page_bp.route('/pages/audit.html')
def audit_page():
    return render_template('pages/audit.html')
