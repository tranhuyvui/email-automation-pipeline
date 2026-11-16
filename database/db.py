"""
Module db.py: Quản lý kết nối SQLite và khởi tạo cấu trúc cơ sở dữ liệu.
Áp dụng contextmanager để đảm bảo kết nối luôn được đóng an toàn sau khi sử dụng.
"""

import sqlite3
from contextlib import contextmanager
from typing import Generator
from config.settings import DB_FILE


@contextmanager
def get_db_connection() -> Generator[sqlite3.Connection, None, None]:
    """
    Context manager cung cấp kết nối SQLite an toàn.
    Tự động commit khi hoàn thành và rollback nếu xảy ra ngoại lệ.
    """
    import config.settings as app_settings
    # check_same_thread=False để hỗ trợ Streamlit đa luồng
    conn = sqlite3.connect(str(app_settings.DB_FILE), check_same_thread=False)
    conn.row_factory = sqlite3.Row  # Cho phép truy cập dữ liệu theo tên cột
    conn.execute("PRAGMA foreign_keys = ON")  # Bật kiểm tra khóa ngoại
    try:
        yield conn
        conn.commit()
    except Exception as exc:
        conn.rollback()
        raise exc
    finally:
        conn.close()


def init_db() -> None:
    """
    Khởi tạo cấu trúc các bảng trong cơ sở dữ liệu nếu chưa tồn tại.
    Bao gồm bảng campaigns và email_logs với ràng buộc UNIQUE chống gửi trùng.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()

        # 1. Bảng lưu trữ thông tin chiến dịch
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS campaigns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                subject TEXT NOT NULL,
                total_recipients INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending',
                is_test INTEGER DEFAULT 0,
                content TEXT,
                is_html INTEGER DEFAULT 1,
                smtp_mode TEXT DEFAULT 'gmail',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP
            )
            """
        )

        # Đảm bảo bảng campaigns có các cột mới nếu đã tồn tại từ trước (Migration an toàn)
        cursor.execute("PRAGMA table_info(campaigns)")
        existing_cols = [row[1] for row in cursor.fetchall()]
        if "content" not in existing_cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN content TEXT")
        if "is_html" not in existing_cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN is_html INTEGER DEFAULT 1")
        if "smtp_mode" not in existing_cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN smtp_mode TEXT DEFAULT 'gmail'")

        # 2. Bảng lưu chi tiết từng email trong chiến dịch
        # Ràng buộc UNIQUE(campaign_id, recipient_email) để chống gửi trùng lặp tuyệt đối
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS email_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id INTEGER NOT NULL,
                recipient_email TEXT NOT NULL,
                recipient_name TEXT,
                status TEXT NOT NULL,
                sent_at TIMESTAMP,
                error_message TEXT,
                FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE,
                UNIQUE (campaign_id, recipient_email)
            )
            """
        )

        # 3. Bảng lưu trữ lịch hẹn gửi email tự động (scheduled_jobs)
        cursor.execute("PRAGMA table_info(scheduled_jobs)")
        sch_existing_cols = [row[1] for row in cursor.fetchall()]
        if sch_existing_cols and "job_name" in sch_existing_cols:
            cursor.execute("DROP TABLE scheduled_jobs")

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_name TEXT NOT NULL,
                subject TEXT NOT NULL,
                additional_note TEXT,
                is_test INTEGER DEFAULT 1,
                scheduled_time TEXT NOT NULL,
                status TEXT DEFAULT 'chờ',
                file_path TEXT NOT NULL,
                attachments_json TEXT DEFAULT '[]',
                total_recipients INTEGER DEFAULT 0,
                email_type TEXT DEFAULT 'diem',
                frequency TEXT DEFAULT 'once',
                repeat_day INTEGER DEFAULT NULL,
                custom_content TEXT DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                executed_at TIMESTAMP,
                error_message TEXT
            )
            """
        )

        # Kiểm tra và thêm các cột mới nếu chưa có (Migration an toàn không mất dữ liệu)
        cursor.execute("PRAGMA table_info(scheduled_jobs)")
        sch_cols = [row[1] for row in cursor.fetchall()]
        if "email_type" not in sch_cols:
            cursor.execute("ALTER TABLE scheduled_jobs ADD COLUMN email_type TEXT DEFAULT 'diem'")
        if "frequency" not in sch_cols:
            cursor.execute("ALTER TABLE scheduled_jobs ADD COLUMN frequency TEXT DEFAULT 'once'")
        if "repeat_day" not in sch_cols:
            cursor.execute("ALTER TABLE scheduled_jobs ADD COLUMN repeat_day INTEGER DEFAULT NULL")
        if "custom_content" not in sch_cols:
            cursor.execute("ALTER TABLE scheduled_jobs ADD COLUMN custom_content TEXT DEFAULT NULL")
        if "claimed_at" not in sch_cols:
            cursor.execute("ALTER TABLE scheduled_jobs ADD COLUMN claimed_at TIMESTAMP DEFAULT NULL")
        if "campaign_id" not in sch_cols:
            cursor.execute("ALTER TABLE scheduled_jobs ADD COLUMN campaign_id INTEGER DEFAULT NULL")

        # Tạo index hỗ trợ tìm kiếm nhanh
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_logs_campaign_status ON email_logs(campaign_id, status)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_scheduled_status_time ON scheduled_jobs(status, scheduled_time)"
        )
