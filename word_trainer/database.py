"""
database.py — SQLite3 数据库操作
=================================
负责所有与 dict.db 的交互，包括读取复习队列、批量落盘等。
commit 策略: 单次更新即时 commit；批量更新在事务中一次性 commit。
"""

import sqlite3
import os
import time
import logging
from typing import Any

logger = logging.getLogger("word_trainer.database")

# 数据库路径：项目根目录下的 dict.db
DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "dict.db",
)


class Database:
    """封装所有数据库操作的安全接口。"""

    def __init__(self, db_path: str | None = None) -> None:
        """
        参数:
            db_path: 数据库文件路径，默认使用项目根目录下的 dict.db。
        """
        self.db_path = db_path or DB_PATH
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.ensure_schema()

    # ── 表结构维护 ────────────────────────────────────────────────────

    def ensure_schema(self) -> None:
        """
        确保 words 表包含 group_completed 列 (用于追踪组通关状态)。
        SQLite 的 ALTER TABLE ADD COLUMN 在列已存在时不会报错。
        """
        try:
            self.conn.execute(
                "ALTER TABLE words ADD COLUMN group_completed INTEGER DEFAULT 0"
            )
            self.conn.commit()
        except sqlite3.OperationalError:
            # 列已存在，忽略
            pass

    # ── 查询 ──────────────────────────────────────────────────────────

    def get_review_queue(self) -> list[dict[str, Any]]:
        """
        获取今日待复习的单词队列 (仅未通关的单词)。

        筛选条件:
          - next_review <= 当前时间戳
          - group_completed = 0 (未通关)
        排序规则: 按 box_id 升序，再按 next_review 升序。

        当所有待复习词都已通关时，自动重置 group_completed
        标志进入下一轮复习周期。
        """
        now = int(time.time())
        cursor = self.conn.execute(
            """
            SELECT id, word, phonetic, trans, box_id, next_review
            FROM words
            WHERE next_review <= ? AND group_completed = 0
            ORDER BY box_id ASC, next_review ASC
            """,
            (now,),
        )
        rows = [dict(row) for row in cursor.fetchall()]

        # 如果没有待复习且未通关的词 → 重置所有标志，开启下一轮
        if not rows:
            self._reset_completed_flags()
            cursor = self.conn.execute(
                """
                SELECT id, word, phonetic, trans, box_id, next_review
                FROM words
                WHERE next_review <= ?
                ORDER BY box_id ASC, next_review ASC
                """,
                (now,),
            )
            rows = [dict(row) for row in cursor.fetchall()]
            if rows:
                logger.info("🔄 所有组已通关！重置标志，进入下一轮复习")

        return rows

    def get_total_count(self) -> int:
        """获取词库总单词数。"""
        cursor = self.conn.execute("SELECT COUNT(*) FROM words")
        return cursor.fetchone()[0]

    def get_review_count(self) -> int:
        """获取当前待复习单词数。"""
        now = int(time.time())
        cursor = self.conn.execute(
            "SELECT COUNT(*) FROM words WHERE next_review <= ?",
            (now,),
        )
        return cursor.fetchone()[0]

    # ── 单条更新 (即时落盘) ───────────────────────────────────────────

    def update_word(self, word_id: int, box_id: int, next_review: int) -> None:
        """
        更新某个单词的 SRS 状态，并立即提交。

        参数:
            word_id:   单词 ID
            box_id:    新的盒子编号
            next_review: 下一次复习的 Unix 时间戳
        """
        self.conn.execute(
            "UPDATE words SET box_id = ?, next_review = ? WHERE id = ?",
            (box_id, next_review, word_id),
        )
        self.conn.commit()

    # ── 批量更新 (事务落盘 — 用于组通关写入) ──────────────────────────

    def batch_update_words(
        self,
        updates: list[tuple[int, int, int]],
    ) -> None:
        """
        批量更新多个单词的 SRS 状态（使用 executemany + 显式事务）。

        参数:
            updates: 列表，每项为 (box_id, next_review, id) 三元组。

        说明:
            此方法在一个事务内完成所有更新，性能远优于逐条 commit。
            事务在提交前可被 rollback，保证数据一致性。
        """
        try:
            self.conn.execute("BEGIN")
            self.conn.executemany(
                "UPDATE words SET box_id = ?, next_review = ? WHERE id = ?",
                updates,
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # ── 组通关标记 ────────────────────────────────────────────────────

    def batch_complete_group(self, word_ids: list[int]) -> None:
        """
        将一组单词标记为「已通关」(group_completed = 1)。
        下次启动时不会再加载这些单词，直到所有单词都通关后统一重置。
        """
        try:
            self.conn.execute("BEGIN")
            for wid in word_ids:
                self.conn.execute(
                    "UPDATE words SET group_completed = 1 WHERE id = ?",
                    (wid,),
                )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def _reset_completed_flags(self) -> None:
        """将所有单词的 group_completed 重置为 0，开启下一轮复习。"""
        self.conn.execute("UPDATE words SET group_completed = 0")
        self.conn.commit()

    # ── 生命周期 ──────────────────────────────────────────────────────

    def close(self) -> None:
        """安全关闭数据库连接。"""
        try:
            self.conn.commit()
        except Exception:
            pass
        self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *args) -> None:
        self.close()
