"""
Module models.py: Cung cấp các hàm tương tác CRUD với cơ sở dữ liệu SQLite.
Sử dụng SQL parameterized queries (?) để phòng chống SQL Injection.
"""

from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional
from config.settings import now_local
from database.db import get_db_connection


def create_campaign(
    name: str,
    subject: str,
    total_recipients: int,
    is_test: bool = False,
    content: Optional[str] = None,
    is_html: bool = True,
    smtp_mode: str = "gmail",
) -> int:
    """
    Tạo mới một chiến dịch gửi email trong database.
    Lưu cả nội dung template và định dạng để hỗ trợ xem lại và gửi lại chính xác.
    Trả về id của chiến dịch vừa tạo.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO campaigns (name, subject, total_recipients, status, is_test, content, is_html, smtp_mode, created_at)
            VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                name.strip(),
                subject.strip(),
                total_recipients,
                1 if is_test else 0,
                content or "",
                1 if is_html else 0,
                smtp_mode or "gmail",
                now_local().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        return cursor.lastrowid


def update_campaign_status(campaign_id: int, status: str, completed: bool = False) -> None:
    """
    Cập nhật trạng thái chiến dịch: 'pending', 'running', 'completed', 'stopped', 'failed'.
    """
    completed_at = now_local().strftime("%Y-%m-%d %H:%M:%S") if completed else None
    with get_db_connection() as conn:
        cursor = conn.cursor()
        if completed:
            cursor.execute(
                """
                UPDATE campaigns
                SET status = ?, completed_at = ?
                WHERE id = ?
                """,
                (status, completed_at, campaign_id),
            )
        else:
            cursor.execute(
                """
                UPDATE campaigns
                SET status = ?
                WHERE id = ?
                """,
                (status, campaign_id),
            )


def get_campaign(campaign_id: int) -> Optional[Dict[str, Any]]:
    """
    Lấy thông tin chi tiết một chiến dịch theo ID.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_all_campaigns() -> List[Dict[str, Any]]:
    """
    Lấy danh sách tất cả các chiến dịch, sắp xếp mới nhất lên đầu.
    Kèm theo số lượng gửi thành công, thất bại thực tế.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT c.*,
                   COUNT(CASE WHEN l.status = 'success' THEN 1 END) AS success_count,
                   COUNT(CASE WHEN l.status = 'failed' THEN 1 END) AS failed_count,
                   COUNT(CASE WHEN l.status = 'pending' THEN 1 END) AS pending_count,
                   COUNT(CASE WHEN l.status = 'skipped' THEN 1 END) AS skipped_count
            FROM campaigns c
            LEFT JOIN email_logs l ON c.id = l.campaign_id
            GROUP BY c.id
            ORDER BY c.id DESC
            """
        )
        return [dict(row) for row in cursor.fetchall()]


def is_email_already_sent(campaign_id: int, recipient_email: str) -> bool:
    """
    Chức năng chống gửi trùng:
    Kiểm tra xem email này đã từng được gửi THÀNH CÔNG trong cùng chiến dịch hay chưa.
    Nếu status == 'success' -> trả về True (không gửi lại).
    """
    clean_email = recipient_email.strip().lower()
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT status FROM email_logs
            WHERE campaign_id = ? AND LOWER(recipient_email) = ?
            """,
            (campaign_id, clean_email),
        )
        row = cursor.fetchone()
        if row and row["status"] == "success":
            return True
        return False


def record_email_log(
    campaign_id: int,
    recipient_email: str,
    recipient_name: str,
    status: str,
    error_message: Optional[str] = None,
) -> None:
    """
    Ghi nhận hoặc cập nhật nhật ký gửi email.
    Nếu cặp (campaign_id, recipient_email) đã tồn tại (ví dụ gửi lại), tiến hành cập nhật.
    Nếu chưa, thêm mới bản ghi.
    """
    clean_email = recipient_email.strip().lower()
    sent_at = now_local().strftime("%Y-%m-%d %H:%M:%S") if status in ("success", "failed") else None

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO email_logs (campaign_id, recipient_email, recipient_name, status, sent_at, error_message)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(campaign_id, recipient_email) DO UPDATE SET
                recipient_name = excluded.recipient_name,
                status = excluded.status,
                sent_at = excluded.sent_at,
                error_message = excluded.error_message
            """,
            (campaign_id, clean_email, recipient_name, status, sent_at, error_message),
        )


def get_email_logs(
    campaign_id: Optional[int] = None,
    status: Optional[str] = None,
    search_keyword: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Truy vấn danh sách nhật ký gửi email theo bộ lọc: chiến dịch, trạng thái, từ khóa tìm kiếm.
    """
    query = """
        SELECT l.*, c.name as campaign_name, c.is_test
        FROM email_logs l
        JOIN campaigns c ON l.campaign_id = c.id
        WHERE 1=1
    """
    params: List[Any] = []

    if campaign_id:
        query += " AND l.campaign_id = ?"
        params.append(campaign_id)

    if status and status != "Tất cả":
        query += " AND l.status = ?"
        params.append(status)

    if search_keyword:
        query += " AND (l.recipient_email LIKE ? OR l.recipient_name LIKE ?)"
        pattern = f"%{search_keyword.strip()}%"
        params.extend([pattern, pattern])

    query += " ORDER BY l.id DESC"

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(query, tuple(params))
        return [dict(row) for row in cursor.fetchall()]


def get_dashboard_summary() -> Dict[str, Any]:
    """
    Tổng hợp số liệu thực tế cho màn hình Dashboard tổng quan:
    - Tổng số chiến dịch
    - Tổng số email đã gửi
    - Số email thành công
    - Số email thất bại
    - Số email đang chờ
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) AS total FROM campaigns")
        total_campaigns = cursor.fetchone()["total"]

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total_emails,
                COUNT(CASE WHEN status = 'success' THEN 1 END) AS success_count,
                COUNT(CASE WHEN status = 'failed' THEN 1 END) AS failed_count,
                COUNT(CASE WHEN status = 'pending' THEN 1 END) AS pending_count,
                COUNT(CASE WHEN status = 'skipped' THEN 1 END) AS skipped_count
            FROM email_logs
            """
        )
        row = cursor.fetchone()

        return {
            "total_campaigns": total_campaigns,
            "total_emails": row["total_emails"] if row else 0,
            "success_count": row["success_count"] if row else 0,
            "failed_count": row["failed_count"] if row else 0,
            "pending_count": row["pending_count"] if row else 0,
            "skipped_count": row["skipped_count"] if row else 0,
        }


def delete_campaign(campaign_id: int) -> bool:
    """
    Xóa một chiến dịch và toàn bộ log liên quan (nhờ CASCADE).
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))
        return cursor.rowcount > 0


# =============================================================================
# CÁC HÀM QUẢN LÝ LỊCH HẸN GỬI (SCHEDULED_JOBS)
# =============================================================================

def compute_next_monthly_run(
    target_day: int,
    target_time: Any,
    from_dt: Optional[datetime] = None,
) -> datetime:
    """
    Tính mốc thời gian tiếp theo cho lịch lặp lại hàng tháng.
    Tự động xử lý số ngày trong tháng (ví dụ: ngày 31 ở tháng 2 sẽ lùi về ngày cuối tháng 2).
    """
    import calendar
    now = from_dt or now_local()
    year = now.year
    month = now.month

    # Thử tháng hiện tại trước
    max_days_current = calendar.monthrange(year, month)[1]
    day_current = min(max(1, int(target_day)), max_days_current)
    candidate = datetime(year, month, day_current, target_time.hour, target_time.minute, getattr(target_time, "second", 0))

    if candidate > now:
        return candidate

    # Nếu đã qua thời điểm của tháng hiện tại, chuyển sang tháng kế tiếp
    if month == 12:
        year += 1
        month = 1
    else:
        month += 1

    max_days_next = calendar.monthrange(year, month)[1]
    day_next = min(max(1, int(target_day)), max_days_next)
    return datetime(year, month, day_next, target_time.hour, target_time.minute, getattr(target_time, "second", 0))


def create_scheduled_job(
    campaign_name: str,
    subject: str,
    additional_note: str,
    is_test: bool,
    scheduled_time: str,
    file_path: str,
    attachments_json: str = "[]",
    total_recipients: int = 0,
    email_type: str = "diem",
    frequency: str = "once",
    repeat_day: Optional[int] = None,
    custom_content: Optional[str] = None,
) -> int:
    """
    Tạo một lịch hẹn gửi mới với trạng thái mặc định là 'chờ'.
    email_type: 'diem', 'nam_moi', 'lich_hoc', 'bao_cao', 'thanh_toan'.
    frequency: 'once' (gửi 1 lần) hoặc 'monthly' (lặp lại hàng tháng).
    repeat_day: ngày trong tháng (1-31) khi frequency='monthly'.
    custom_content: nội dung email tùy chỉnh do người dùng soạn thảo trực tiếp.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO scheduled_jobs (
                campaign_name, subject, additional_note, is_test,
                scheduled_time, status, file_path, attachments_json,
                total_recipients, email_type, frequency, repeat_day, custom_content, created_at
            )
            VALUES (?, ?, ?, ?, ?, 'chờ', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                campaign_name.strip(),
                subject.strip(),
                additional_note or "",
                1 if is_test else 0,
                scheduled_time,
                file_path,
                attachments_json,
                total_recipients,
                email_type or "diem",
                frequency or "once",
                repeat_day,
                custom_content,
                now_local().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        return cursor.lastrowid


def reschedule_monthly_job(job_id: int, next_time_str: str) -> bool:
    """
    Tái lập lịch cho job định kỳ hàng tháng sang mốc thời gian kế tiếp.
    Cập nhật trạng thái trở lại 'chờ' và lưu thời điểm vừa gửi vào executed_at,
    đồng thời xóa campaign_id và claimed_at để chu kỳ mới tạo chiến dịch mới.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'chờ', scheduled_time = ?, executed_at = ?, error_message = NULL,
                claimed_at = NULL, campaign_id = NULL
            WHERE id = ?
            """,
            (
                next_time_str,
                now_local().strftime("%Y-%m-%d %H:%M:%S"),
                job_id,
            ),
        )
        return cursor.rowcount > 0


def get_pending_scheduled_jobs() -> List[Dict[str, Any]]:
    """
    Lấy danh sách các lịch hẹn đang ở trạng thái 'chờ', sắp xếp theo thời điểm gửi gần nhất.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT * FROM scheduled_jobs
            WHERE status = 'chờ'
            ORDER BY scheduled_time ASC
            """
        )
        return [dict(row) for row in cursor.fetchall()]


def is_file_in_pending_scheduled_jobs(file_path: str) -> bool:
    """
    Kiểm tra xem một đường dẫn file đính kèm có đang được sử dụng bởi lịch hẹn nào ở trạng thái 'chờ' không.
    """
    import json
    jobs = get_pending_scheduled_jobs()
    for job in jobs:
        try:
            atts = json.loads(job.get("attachments_json") or "[]")
            if file_path in atts:
                return True
        except Exception:
            pass
    return False


def cleanup_scheduled_csv_file(file_path: Optional[str], exclude_job_id: Optional[int] = None) -> bool:
    """
    Xóa an toàn file CSV người nhận được sinh tự động cho lịch hẹn giờ nếu:
    - Đường dẫn hợp lệ và file có tồn tại trên đĩa.
    - Tên file chứa tiền tố 'scheduled_' (chỉ xóa file tạm sinh tự động, không xóa file gốc của người dùng).
    - File KHÔNG đang được sử dụng bởi job nào khác ở trạng thái 'chờ' hoặc 'đang gửi'.
    """
    if not file_path:
        return False

    try:
        p = Path(file_path)
        if not p.exists() or not p.is_file():
            return False

        # Chỉ xóa nếu là file CSV tạm được tạo tự động cho scheduled job
        if not p.name.startswith("scheduled_"):
            return False

        # Kiểm tra xem có job nào khác đang ở trạng thái 'chờ' hoặc 'đang gửi' cùng trỏ vào file này không
        with get_db_connection() as conn:
            cursor = conn.cursor()
            if exclude_job_id:
                cursor.execute(
                    """
                    SELECT COUNT(*) as cnt FROM scheduled_jobs
                    WHERE file_path = ? AND status IN ('chờ', 'đang gửi') AND id != ?
                    """,
                    (str(file_path), exclude_job_id),
                )
            else:
                cursor.execute(
                    """
                    SELECT COUNT(*) as cnt FROM scheduled_jobs
                    WHERE file_path = ? AND status IN ('chờ', 'đang gửi')
                    """,
                    (str(file_path),),
                )
            row = cursor.fetchone()
            if row and row["cnt"] > 0:
                # File đang được job khác chờ sử dụng, tuyệt đối không xóa!
                return False

        p.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def cancel_scheduled_job(job_id: int) -> bool:
    """
    Hủy một lịch hẹn đang chờ. Đổi trạng thái sang 'đã hủy' và dọn file CSV tạm an toàn.
    """
    file_path = None
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT file_path FROM scheduled_jobs WHERE id = ? AND status = 'chờ'", (job_id,))
        row = cursor.fetchone()
        if row:
            file_path = row["file_path"]

        cursor.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'đã hủy'
            WHERE id = ? AND status = 'chờ'
            """,
            (job_id,),
        )
        cancelled = cursor.rowcount > 0

    if cancelled and file_path:
        cleanup_scheduled_csv_file(file_path, exclude_job_id=job_id)

    return cancelled


def claim_due_scheduled_jobs(now_str: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Tìm và nhận các lịch hẹn đã đến hạn (hoặc quá hạn cần gửi bù).
    Sử dụng cập nhật nguyên tử 'chờ' -> 'đang gửi' kèm claimed_at để đảm bảo không bị chạy trùng lặp.
    """
    if now_str is None:
        now_str = now_local().strftime("%Y-%m-%d %H:%M:%S")

    claimed = []
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT * FROM scheduled_jobs
            WHERE status = 'chờ' AND scheduled_time <= ?
            ORDER BY scheduled_time ASC
            """,
            (now_str,),
        )
        candidates = [dict(row) for row in cursor.fetchall()]

        for job in candidates:
            cursor.execute(
                """
                UPDATE scheduled_jobs
                SET status = 'đang gửi', claimed_at = ?
                WHERE id = ? AND status = 'chờ'
                """,
                (now_str, job["id"]),
            )
            if cursor.rowcount > 0:
                job["claimed_at"] = now_str
                claimed.append(job)

    return claimed


def reclaim_stuck_scheduled_jobs(timeout_minutes: int = 30) -> int:
    """
    Thu hồi các job bị kẹt ở trạng thái 'đang gửi' quá thời gian quy định (mặc định 30 phút).
    Chuyển trạng thái từ 'đang gửi' về lại 'chờ' để worker quét lại.
    Giữ nguyên campaign_id (nếu đã lưu) để lần chạy sau tái sử dụng campaign_id, chống gửi trùng.
    Cập nhật nguyên tử bằng UPDATE có điều kiện để chống 2 luồng cùng thu hồi.
    Trả về số lượng job được thu hồi.
    """
    from datetime import timedelta
    cutoff = now_local() - timedelta(minutes=timeout_minutes)
    cutoff_str = cutoff.strftime("%Y-%m-%d %H:%M:%S")

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'chờ', claimed_at = NULL
            WHERE status = 'đang gửi'
              AND (
                  (claimed_at IS NOT NULL AND claimed_at <= ?)
                  OR
                  (claimed_at IS NULL AND scheduled_time <= ?)
              )
            """,
            (cutoff_str, cutoff_str),
        )
        return cursor.rowcount


def set_scheduled_job_campaign(job_id: int, campaign_id: int) -> None:
    """
    Lưu campaign_id vào scheduled_jobs ngay khi bắt đầu gửi, để nếu job bị ngắt giữa chừng
    thì lần chạy sau sẽ dùng lại đúng campaign_id này.
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE scheduled_jobs
            SET campaign_id = ?
            WHERE id = ?
            """,
            (campaign_id, job_id),
        )


def finish_scheduled_job(job_id: int, status: str, error_message: Optional[str] = None) -> None:
    """
    Cập nhật kết quả sau khi gửi job ('đã gửi' hoặc 'lỗi').
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE scheduled_jobs
            SET status = ?, executed_at = ?, error_message = ?
            WHERE id = ?
            """,
            (
                status,
                now_local().strftime("%Y-%m-%d %H:%M:%S"),
                error_message,
                job_id,
            ),
        )
