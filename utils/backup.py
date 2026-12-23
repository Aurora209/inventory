import os
import shutil
import sqlite3
import datetime
import logging
from contextlib import closing

from config import config
from utils.database import db_manager

logger = logging.getLogger(__name__)


def _ensure_backup_dir():
    backup_dir = os.path.join(config.DATA_DIR, 'backups')
    os.makedirs(backup_dir, exist_ok=True)
    return backup_dir


def backup_database():
    """备份数据库文件。

    使用 SQLite backup API，从当前在线数据库连接生成一致性快照，
    兼容 WAL 模式，避免仅复制主数据库文件导致遗漏 wal 中未 checkpoint 的数据。
    """
    try:
        if not os.path.exists(config.DATABASE_PATH):
            logger.info("数据库文件不存在，无需备份")
            return None

        backup_dir = _ensure_backup_dir()
        # 含微秒，避免同一秒内的两次备份相互覆盖
        timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        backup_file = os.path.join(backup_dir, f'inventory_backup_{timestamp}.db')

        with db_manager.get_connection() as source_conn:
            try:
                source_conn.execute('PRAGMA wal_checkpoint(PASSIVE)')
            except Exception:
                logger.debug('WAL checkpoint skipped', exc_info=True)

            with closing(sqlite3.connect(backup_file)) as dest_conn:
                source_conn.backup(dest_conn)
                dest_conn.commit()

        logger.info("数据库备份完成: %s", backup_file)
        return backup_file

    except Exception as e:
        logger.error("数据库备份失败: %s", e, exc_info=True)
        return None


def restore_database(backup_file):
    """恢复数据库文件。"""
    try:
        if not os.path.exists(backup_file):
            logger.warning("备份文件不存在: %s", backup_file)
            return False

        config.ensure_data_dir()

        db_manager.close_all_connections()

        for suffix in ('', '-wal', '-shm'):
            target = f"{config.DATABASE_PATH}{suffix}"
            if suffix == '':
                shutil.copy2(backup_file, target)
            elif os.path.exists(target):
                os.remove(target)

        db_manager.reset_pool()
        logger.info("数据库恢复完成: %s", config.DATABASE_PATH)
        return True

    except Exception as e:
        logger.error("数据库恢复失败: %s", e, exc_info=True)
        try:
            db_manager.reset_pool()
        except Exception:
            logger.debug('failed to reset pool after restore failure', exc_info=True)
        return False


def list_backups():
    """列出所有备份文件"""
    backup_dir = os.path.join(config.DATA_DIR, 'backups')
    if not os.path.exists(backup_dir):
        return []

    backups = []
    for file in os.listdir(backup_dir):
        if file.startswith('inventory_backup_') and file.endswith('.db'):
            file_path = os.path.join(backup_dir, file)
            file_time = os.path.getmtime(file_path)
            backups.append({
                'filename': file,
                'path': file_path,
                'size': os.path.getsize(file_path),
                'created_time': datetime.datetime.fromtimestamp(file_time)
            })

    backups.sort(key=lambda x: x['created_time'], reverse=True)
    return backups


def ensure_daily_backup():
    """确保每天至少有一份备份：当天没有备份时自动创建一份，并清理旧备份。

    在应用启动时调用，代价只是一次目录扫描。清理失败不影响启动。
    """
    try:
        today = datetime.date.today()
        backups = list_backups()
        has_today = any(b['created_time'].date() == today for b in backups)
        if not has_today:
            backup_database()
    except Exception as e:
        logger.error("每日自动备份检查失败: %s", e, exc_info=True)
    finally:
        # 无论备份创建是否成功，都顺手清理旧备份（独立失败不影响启动）
        try:
            cleanup_old_backups(keep_count=10)
        except Exception as e:
            logger.warning("备份清理失败（不影响启动）: %s", e)


def cleanup_old_backups(keep_count=10):
    """清理旧的备份文件，只保留指定数量的最新备份"""
    backups = list_backups()
    if len(backups) <= keep_count:
        return

    for backup in backups[keep_count:]:
        try:
            os.remove(backup['path'])
            logger.info("删除旧备份: %s", backup['filename'])
        except Exception as e:
            logger.error("删除备份文件失败 %s: %s", backup['filename'], e)


REQUIRED_TABLES = {'categories', 'products', 'bom', 'transactions', 'orders', 'order_items', 'production_plans'}


def validate_database_file(path):
    """校验上传文件是否为本系统可用的 SQLite 数据库，返回 (ok, message)。"""
    try:
        with open(path, 'rb') as fh:
            header = fh.read(16)
        if header != b'SQLite format 3\x00':
            return False, '文件不是 SQLite 数据库'
        with closing(sqlite3.connect(f'file:{path}?mode=ro', uri=True)) as conn:
            integrity = conn.execute('PRAGMA integrity_check').fetchone()
            if not integrity or integrity[0] != 'ok':
                return False, '数据库完整性校验失败'
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        missing = REQUIRED_TABLES - tables
        if missing:
            return False, f'缺少必需数据表: {", ".join(sorted(missing))}'
        return True, 'ok'
    except Exception as e:
        logger.warning('validate_database_file failed: %s', e)
        return False, '无法读取数据库文件'
