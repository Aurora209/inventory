from flask import Blueprint, request
import logging
from utils.backup import backup_database, list_backups, cleanup_old_backups, restore_database
from utils.api_response import APIResponse
import os
from config import config

logger = logging.getLogger(__name__)

database_bp = Blueprint('database', __name__)

@database_bp.route('/database/backup', methods=['POST'])
def create_backup():
    """创建数据库备份"""
    try:
        logger.debug('create_backup called')
        backup_file = backup_database()
        if backup_file:
            return APIResponse.success(
                data={'backup_file': backup_file},
                message='数据库备份创建成功'
            )
        else:
            return APIResponse.internal_error('数据库备份创建失败')
    except Exception as e:
        logger.exception('Error creating backup: %s', e)
        return APIResponse.internal_error()

@database_bp.route('/database/backups', methods=['GET'])
def get_backups():
    """获取备份列表"""
    try:
        logger.debug('get_backups called')
        backups = list_backups()
        return APIResponse.success(data={'backups': backups}, message='获取备份列表成功')
    except Exception as e:
        logger.exception('Error listing backups: %s', e)
        return APIResponse.internal_error()

@database_bp.route('/database/restore', methods=['POST'])
def restore_backup():
    """恢复数据库备份"""
    try:
        logger.debug('restore_backup called')
        data = request.get_json(silent=True) or {}
        backup_file = data.get('backup_file')
        
        if not backup_file:
            return APIResponse.error('备份文件路径不能为空', code=400, error_code='VALIDATION_ERROR')
        
        backup_dir = os.path.abspath(os.path.join(config.DATA_DIR, 'backups'))
        requested_path = os.path.abspath(backup_file)
        if not requested_path.startswith(backup_dir + os.sep):
            return APIResponse.error('备份文件必须位于备份目录内', code=400, error_code='VALIDATION_ERROR')

        if not os.path.exists(requested_path):
            return APIResponse.error('备份文件不存在', code=400, error_code='VALIDATION_ERROR')
        
        if restore_database(requested_path):
            return APIResponse.success(message='数据库恢复成功')
        else:
            logger.error('restore_database returned False for file: %s', requested_path)
            return APIResponse.internal_error('数据库恢复失败')
    except Exception as e:
        logger.exception('Error restoring backup: %s', e)
        return APIResponse.internal_error()

@database_bp.route('/database/cleanup', methods=['POST'])
def cleanup_backups():
    """清理旧备份"""
    try:
        logger.debug('cleanup_backups called')
        data = request.get_json(silent=True) or {}
        try:
            keep_count = int(data.get('keep_count', 10))
        except (TypeError, ValueError):
            return APIResponse.error('保留数量必须是整数', code=400, error_code='VALIDATION_ERROR')
        if keep_count < 0:
            return APIResponse.error('保留数量不能小于0', code=400, error_code='VALIDATION_ERROR')

        cleanup_old_backups(keep_count)
        return APIResponse.success(message=f'备份清理完成，保留最近 {keep_count} 个备份')
    except Exception as e:
        logger.exception('Error cleaning backups: %s', e)
        return APIResponse.internal_error()
@database_bp.route('/database/export', methods=['GET'])
def export_database():
    """导出当前数据库为可下载的 .db 文件（一致性快照）。"""
    from flask import send_file, after_this_request
    import datetime
    backup_file = backup_database()
    if not backup_file or not os.path.exists(backup_file):
        return APIResponse.internal_error('数据库导出失败')
    download_name = f"inventory_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    return send_file(backup_file, as_attachment=True, download_name=download_name,
                     mimetype='application/octet-stream')


@database_bp.route('/database/import', methods=['POST'])
def import_database():
    """上传 .db 文件并恢复为当前数据库（恢复前自动备份当前库）。"""
    from utils.backup import validate_database_file
    import tempfile
    uploaded = request.files.get('file')
    if uploaded is None or not uploaded.filename:
        return APIResponse.error('请选择要导入的数据库文件', code=400, error_code='VALIDATION_ERROR')
    if not uploaded.filename.lower().endswith(('.db', '.sqlite', '.sqlite3')):
        return APIResponse.error('只支持 .db / .sqlite 数据库文件', code=400, error_code='VALIDATION_ERROR')

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.db')
    tmp_path = tmp.name
    tmp.close()
    try:
        uploaded.save(tmp_path)
        ok, message = validate_database_file(tmp_path)
        if not ok:
            return APIResponse.error(f'导入文件校验失败：{message}', code=400, error_code='VALIDATION_ERROR')
        # 恢复前先备份当前库，误导入可回滚
        backup_database()
        if restore_database(tmp_path):
            # 导入的旧库可能缺新字段，立即跑一遍建表/迁移，避免页面查询失败
            from utils.database import init_database
            init_database()
            return APIResponse.success(message='数据库导入恢复成功，恢复前已自动备份当前库')
        return APIResponse.internal_error('数据库导入恢复失败')
    except Exception as e:
        logger.exception('Error importing database: %s', e)
        return APIResponse.internal_error()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
