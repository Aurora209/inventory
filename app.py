"""Flask 应用入口与应用工厂。"""
from flask import Flask, Response, jsonify, request
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
import os
import logging

# 加载项目配置
from config import config, config_dict_legacy
from utils.api_response import APIResponse

def create_app(config_name=None):
    app = Flask(__name__, template_folder='templates', static_folder='static')

    # 初始化日志配置
    try:
        from logging_config import setup_logging
        setup_logging(False)
    except Exception:
        pass

    # 根据环境变量或参数选择配置
    if not config_name:
        config_name = os.getenv('FLASK_CONFIG', 'production')
    
    # 根据环境名称加载配置
    if config_name in ['development', 'production', 'testing']:
        selected_config = config_dict_legacy[config_name]
    else:
        selected_config = config_dict_legacy['production']
    app.config.from_object(selected_config)

    # 使用配置中的 DEBUG 值设置日志
    try:
        from logging_config import setup_logging
        setup_logging(app.config.get('DEBUG', False))
    except Exception as e:
        logging.getLogger(__name__).warning(f"无法加载日志配置: {e}")

    # 确保当前环境的数据和日志目录存在
    selected_config.ensure_data_dir()

    # 初始化扩展
    cors_origins = app.config.get('CORS_ORIGINS', '*')
    if isinstance(cors_origins, str) and cors_origins != '*':
        cors_origins = [origin.strip() for origin in cors_origins.split(',') if origin.strip()]
    CORS(app, resources={r"/api/*": {"origins": cors_origins}})

    # 注册路由
    from routes.categories import categories_bp
    from routes.products import products_bp
    from routes.bom import bom_bp
    from routes.dashboard import dashboard_bp
    from routes.orders import orders_bp
    from routes.production import production_bp
    from routes.transactions import transactions_bp
    from routes.inventory import inventory_bp
    from routes.reports import reports_bp
    from routes.database import database_bp
    from routes.exchange_rates import exchange_rates_bp
    from routes.audit import audit_bp
    from routes.pages import register_page_routes
    
    app.register_blueprint(categories_bp, url_prefix='/api')
    app.register_blueprint(products_bp, url_prefix='/api')
    app.register_blueprint(bom_bp, url_prefix='/api')
    app.register_blueprint(dashboard_bp, url_prefix='/api')
    app.register_blueprint(orders_bp, url_prefix='/api')
    app.register_blueprint(production_bp, url_prefix='/api')
    app.register_blueprint(transactions_bp, url_prefix='/api')
    app.register_blueprint(inventory_bp, url_prefix='/api')
    app.register_blueprint(reports_bp, url_prefix='/api')
    app.register_blueprint(database_bp, url_prefix='/api')
    app.register_blueprint(exchange_rates_bp, url_prefix='/api')
    app.register_blueprint(audit_bp, url_prefix='/api')
    register_page_routes(app)

    # CSS 合并：按 styles.css 的 @import 顺序拼成单文件，避免每页 27 个串行请求
    _css_bundle_cache = {}

    @app.route('/static/assets/css/bundle.css')
    def css_bundle():
        import hashlib
        import re as _re
        css_dir = os.path.join(app.static_folder, 'assets', 'css')
        manifest_path = os.path.join(css_dir, 'styles.css')
        try:
            manifest_mtime = os.path.getmtime(manifest_path)
            imports = _re.findall(r'@import url\("([^"?]+)', open(manifest_path, encoding='utf-8').read())
            stamp = max([manifest_mtime] + [os.path.getmtime(os.path.join(css_dir, name)) for name in imports])
        except OSError:
            return Response('/* css bundle unavailable */', mimetype='text/css', status=500)
        cached = _css_bundle_cache.get('bundle')
        if not cached or cached[0] != stamp:
            parts = []
            for name in imports:
                with open(os.path.join(css_dir, name), encoding='utf-8') as fh:
                    parts.append(f'/* {name} */\n' + fh.read())
            body = '\n'.join(parts)
            etag = hashlib.sha256(body.encode('utf-8')).hexdigest()[:16]
            _css_bundle_cache['bundle'] = (stamp, body, etag)
            cached = _css_bundle_cache['bundle']
        _, body, etag = cached
        if request.headers.get('If-None-Match') == etag:
            return Response(status=304)
        response = Response(body, mimetype='text/css')
        response.headers['ETag'] = etag
        response.headers['Cache-Control'] = 'no-cache'
        return response


    # 初始化数据库
    try:
        from utils.database import init_database
        init_database()
        logging.getLogger(__name__).info("数据库初始化完成")
    except Exception as e:
        logging.getLogger(__name__).error(f"数据库初始化失败: {e}")

    # 每日自动备份（当天无备份时补一份，失败不影响启动）
    try:
        from utils.backup import ensure_daily_backup
        ensure_daily_backup()
    except Exception as e:
        logging.getLogger(__name__).warning("每日自动备份失败: %s", e)

    # 审计日志保留期清理（默认保留 30 天，失败不影响启动）
    try:
        from models.audit_log import AuditLog
        pruned = AuditLog.prune_old_events(retain_days=30)
        if pruned:
            logging.getLogger(__name__).info("审计日志清理完成: %s 条", pruned)
    except Exception as e:
        logging.getLogger(__name__).warning("审计日志清理失败: %s", e)

    # SECRET_KEY 未显式设置时提醒（生产环境建议务必设置）
    if not os.getenv('SECRET_KEY'):
        logging.getLogger(__name__).warning(
            "SECRET_KEY 未通过环境变量设置，当前使用默认值；生产环境请设置 SECRET_KEY 环境变量"
        )
    
    # 错误处理
    @app.errorhandler(HTTPException)
    def handle_http_exception(error):
        if error.code == 404 and not request.path.startswith('/api/'):
            return (
                '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8" />'
                '<title>页面不存在 - 库存管理系统</title></head>'
                '<body style="font-family:sans-serif;text-align:center;padding:64px">'
                '<h1>404 页面不存在</h1><p>你访问的页面不存在或已被移动。</p>'
                '<p><a href="/">返回仪表板</a></p></body></html>'
            ), 404
        return APIResponse.error(
            message=error.description or '请求处理失败',
            code=error.code or 500,
            error_code=error.name.upper().replace(' ', '_') if getattr(error, 'name', None) else 'HTTP_ERROR'
        )

    @app.errorhandler(Exception)
    def handle_unexpected_exception(error):
        logging.getLogger(__name__).exception("未处理异常: %s", error)
        return APIResponse.internal_error()
    
    # 静态资源缓存与 gzip：带 ?v= 版本号的资源长期缓存，文本响应压缩传输
    @app.after_request
    def _static_cache_and_gzip(response):
        if request.path.startswith('/static/') and request.args.get('v'):
            response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        elif response.mimetype == 'text/html':
            response.headers['Cache-Control'] = 'no-cache'
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        response.headers.setdefault('Referrer-Policy', 'same-origin')
        if (response.status_code == 200
                and 'gzip' in (request.headers.get('Accept-Encoding') or '')
                and not response.headers.get('Content-Encoding')
                and (response.mimetype or '').startswith(('text/', 'application/json', 'application/javascript'))):
            response.direct_passthrough = False
            data = response.get_data()
            if len(data) > 1024:
                import gzip as _gzip
                response.set_data(_gzip.compress(data, compresslevel=6))
                response.headers['Content-Encoding'] = 'gzip'
                response.headers['Content-Length'] = str(len(response.get_data()))
                response.headers.add('Vary', 'Accept-Encoding')
        return response

    # 审计日志：自动记录 /api/ 访问（排除审计查询端点自身，避免自记录）
    @app.after_request
    def _audit_api_access(response):
        # 跳过审计查询端点本身，防止无限自记录
        if not request.path.startswith('/api/') or request.path.startswith('/api/audit/'):
            return response
        try:
            from models.audit_log import AuditLog
            AuditLog.record_event(
                event_type='api_access',
                method=request.method,
                path=request.path,
                status_code=response.status_code,
                ip_address=request.remote_addr,
                user_agent=(request.headers.get('User-Agent') or '')[:200],
            )
        except Exception:
            # 审计失败绝不影响业务响应
            pass
        return response

    # 健康检查
    @app.route('/health')
    def health_check():
        return jsonify({
            'status': 'healthy',
            'message': '库存管理系统API运行正常'
        })
    
    return app

if __name__ == '__main__':
    app = create_app()
    
    app.run(
        host=os.environ.get('FLASK_RUN_HOST', '0.0.0.0'),
        port=int(os.environ.get('FLASK_RUN_PORT', '5001')),
        debug=app.config['DEBUG'],
        use_reloader=False
    )
