"""数据库管理页面路由。"""
from flask import Blueprint, render_template


database_page_bp = Blueprint('database_page', __name__)


@database_page_bp.route('/pages/database.html')
def database_page():
    return render_template('pages/database.html')
