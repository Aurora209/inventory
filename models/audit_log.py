"""审计日志模型。

记录 API 访问事件（method、path、状态码、来源 IP、时间）。
查询全部走 SQL 下推（WHERE + LIMIT），不加载全表。
"""
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from models.base import BaseModel, register_table_columns

logger = logging.getLogger(__name__)


class AuditLog(BaseModel):
    """审计日志"""
    TABLE_NAME = "audit_log"

    @classmethod
    def create_table(cls):
        """创建审计日志表"""
        cls.execute_query('''
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                method TEXT,
                path TEXT,
                status_code INTEGER,
                ip_address TEXT,
                user_agent TEXT,
                detail TEXT,
                created_at TIMESTAMP DEFAULT (datetime('now', 'localtime'))
            )
        ''')
        cls.execute_query(
            "CREATE INDEX IF NOT EXISTS idx_audit_log_created_at ON audit_log (created_at DESC)"
        )
        register_table_columns("audit_log", [
            "id", "event_type", "method", "path", "status_code",
            "ip_address", "user_agent", "detail", "created_at"
        ])

    @classmethod
    def record_event(
        cls,
        event_type: str,
        method: str = None,
        path: str = None,
        status_code: int = None,
        ip_address: str = None,
        user_agent: str = None,
        detail: str = None,
    ) -> Optional[int]:
        """写入一条审计事件；失败仅记日志，不影响业务请求。"""
        try:
            cls.execute_update(
                '''INSERT INTO audit_log
                   (event_type, method, path, status_code, ip_address, user_agent, detail, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (event_type, method, path, status_code,
                 ip_address, user_agent, detail,
                 datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
            )
            return cls.get_last_insert_id()
        except Exception as e:
            logger.warning("审计事件写入失败: %s", e)
            return None

    @classmethod
    def get_events_page(
        cls,
        event_type: str = None,
        start_date: str = None,
        end_date: str = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """分页查询审计事件（SQL 下推，不加载全表）。

        end_date 为「日」粒度，自动扩展到当日 23:59:59.999999。
        """
        query = "SELECT * FROM audit_log WHERE 1=1"
        params: List[Any] = []

        if event_type:
            query += " AND event_type = ?"
            params.append(event_type)
        if start_date:
            query += " AND created_at >= ?"
            params.append(start_date)
        if end_date:
            # 「日」粒度扩展到当日末，避免字符串比较漏掉当天数据
            query += " AND created_at <= ?"
            params.append(f"{end_date} 23:59:59.999999")

        query += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([int(limit), int(offset)])

        return cls.execute_query(query, tuple(params))

    @classmethod
    def count_events(
        cls,
        event_type: str = None,
        start_date: str = None,
        end_date: str = None,
    ) -> int:
        """统计事件数量（SQL 聚合），日期边界与 get_events_page 一致。"""
        query = "SELECT COUNT(*) as total FROM audit_log WHERE 1=1"
        params: List[Any] = []
        if event_type:
            query += " AND event_type = ?"
            params.append(event_type)
        if start_date:
            query += " AND created_at >= ?"
            params.append(start_date)
        if end_date:
            query += " AND created_at <= ?"
            params.append(f"{end_date} 23:59:59.999999")
        rows = cls.execute_query(query, tuple(params))
        return int(rows[0]["total"]) if rows else 0

    @classmethod
    def prune_old_events(cls, retain_days: int = 30) -> int:
        """删除超过保留天数的审计事件，防止无限膨胀。"""
        cutoff = datetime.now() - timedelta(days=retain_days)
        cutoff_str = cutoff.strftime('%Y-%m-%d %H:%M:%S')
        affected = cls.execute_update(
            "DELETE FROM audit_log WHERE created_at < ?", (cutoff_str,)
        )
        if affected:
            logger.info("审计日志清理: 删除 %s 条超过 %s 天的事件", affected, retain_days)
        return affected
