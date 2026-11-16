"""
Module scheduler.py: Bộ lập lịch nền thực thi các lịch gửi email đã hẹn giờ.
Sử dụng threading tiêu chuẩn, kiểm tra mỗi 30 giây, hỗ trợ gửi bù nếu ứng dụng mở lại sau giờ hẹn.
"""

import threading
import time
import json
import html
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Any, Optional

import pandas as pd

from config.settings import get_smtp_config, now_local
from database.db import init_db
from database.models import (
    claim_due_scheduled_jobs,
    finish_scheduled_job,
    cleanup_scheduled_csv_file,
    compute_next_monthly_run,
    reschedule_monthly_job,
    reclaim_stuck_scheduled_jobs,
    set_scheduled_job_campaign,
)
from modules.email_sender import EmailSender
from modules.campaign_manager import CampaignManager
from modules.email_template import (
    EmailTemplateManager,
    EMAIL_TYPE_CONFIGS,
    normalize_email_type,
    clean_recipients_data,
)
from modules.data_handler import read_data_file

_scheduler_instance = None
_scheduler_lock = threading.RLock()


class BackgroundScheduler:
    """
    Quản lý luồng nền kiểm tra và thực thi các công việc hẹn giờ.
    """

    def __init__(self, sender: Optional[EmailSender] = None):
        self.sender = sender or EmailSender(get_smtp_config())
        self.template_manager = EmailTemplateManager()
        self.is_running = False
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Khởi động luồng nền daemon nếu chưa chạy."""
        with _scheduler_lock:
            if not self.is_running:
                self.is_running = True
                self.thread = threading.Thread(target=self._run_loop, daemon=True, name="EmailSchedulerThread")
                self.thread.start()

    def stop(self) -> None:
        """Dừng luồng nền."""
        self.is_running = False

    def _run_loop(self) -> None:
        """Vòng lặp ngầm kiểm tra định kỳ mỗi 30 giây."""
        while self.is_running:
            try:
                self.check_and_run_due_jobs()
            except Exception:
                pass
            time.sleep(30)

    def check_and_run_due_jobs(self, now: Optional[datetime] = None) -> Dict[str, Any]:
        """
        Kiểm tra và thực thi tất cả các lịch hẹn đã đến hạn hoặc quá hạn (gửi bù).
        Tự động thu hồi các job bị kẹt ở trạng thái 'đang gửi' quá thời gian quy định (mặc định 30 phút).
        Trả về thống kê số job đã chạy.
        """
        # Thu hồi job kẹt trước khi quét job mới
        stuck_timeout_min = int(os.getenv("SCHEDULED_JOB_TIMEOUT_MINUTES", "30"))
        reclaim_stuck_scheduled_jobs(timeout_minutes=stuck_timeout_min)

        now_dt = now or now_local()
        now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")

        claimed_jobs = claim_due_scheduled_jobs(now_str)
        executed_count = 0

        for job in claimed_jobs:
            job_id = job["id"]
            existing_camp_id = job.get("campaign_id")
            is_monthly = (job.get("frequency") == "monthly")
            is_daily = (job.get("frequency") == "daily")
            try:
                file_path = Path(job["file_path"])
                if not file_path.exists():
                    raise FileNotFoundError(f"Không tìm thấy file danh sách người nhận: {file_path}")

                ext = file_path.suffix.lower().strip(".")
                df = read_data_file(file_path, ext)

                email_type_raw = job.get("email_type") or "grade"
                norm_type = normalize_email_type(email_type_raw)
                type_cfg = EMAIL_TYPE_CONFIGS[norm_type]

                # Nếu là quét sinh nhật hàng ngày: chỉ lọc ra những ai có sinh nhật đúng hôm nay
                if is_daily and norm_type == "birthday":
                    from modules.recipient_filter import filter_birthdays_today
                    dob_col = "dob"
                    if "dob" not in df.columns:
                        for c in df.columns:
                            c_norm = str(c).lower().replace(" ", "_").strip()
                            if c_norm in ["dob", "ngay_sinh", "ngày sinh", "birthdate", "birthday", "sinh_nhat"]:
                                dob_col = c
                                break
                    bday_df = filter_birthdays_today(df, dob_col=dob_col, target_dt=now_local())
                    recipients_raw = clean_recipients_data(bday_df) if not bday_df.empty else []
                else:
                    recipients_raw = clean_recipients_data(df)

                # Parse attachments
                attachments = []
                try:
                    attachments = json.loads(job.get("attachments_json") or "[]")
                except Exception:
                    attachments = []

                # Bổ sung additional_note đã escape cho bản HTML và không escape cho bản Plain Text
                raw_note = (job.get("additional_note") or "").strip()
                note_escaped = html.escape(raw_note)

                prepared_recipients = []
                prepared_recipients_text = []
                for r in recipients_raw:
                    row_html = dict(r)
                    row_html["additional_note"] = note_escaped
                    prepared_recipients.append(row_html)

                    row_txt = dict(r)
                    row_txt["additional_note"] = raw_note
                    prepared_recipients_text.append(row_txt)

                # Cập nhật sender mới nhất từ file cấu hình (reload động chống cache module)
                import importlib
                import modules.email_sender
                importlib.reload(modules.email_sender)
                active_sender = modules.email_sender.EmailSender(get_smtp_config())
                manager = CampaignManager(active_sender)

                camp_prefix = type_cfg["campaign_prefix"]
                c_name = job.get("campaign_name", "")
                if camp_prefix.endswith("-"):
                    if not c_name.startswith(camp_prefix):
                        c_name = f"{camp_prefix} {c_name}"
                else:
                    if not c_name.startswith(camp_prefix):
                        c_name = f"{camp_prefix} - {c_name}"
                camp_name = f"{c_name} ({now_local().strftime('%d/%m/%Y %H:%M')})"

                # Tạo campaign hoặc tái sử dụng campaign_id nếu job này từng chạy dở
                if not existing_camp_id:
                    from database.models import create_campaign
                    created_cid = create_campaign(
                        name=camp_name,
                        subject=job.get("subject") or type_cfg["default_subject"],
                        total_recipients=len(recipients_raw),
                        is_test=bool(job.get("is_test", 1)),
                        content="",
                        is_html=True,
                        smtp_mode=active_sender.mode,
                    )
                    set_scheduled_job_campaign(job_id, created_cid)
                    existing_camp_id = created_cid

                # Xử lý custom_content (có thể là chuỗi hoặc json payload gồm intro, body và sign_off)
                raw_custom = job.get("custom_content")
                intro_val = raw_custom
                body_val = None
                sign_off_val = None
                if raw_custom and str(raw_custom).strip().startswith("{"):
                    try:
                        parsed_custom = json.loads(raw_custom)
                        if isinstance(parsed_custom, dict):
                            intro_val = parsed_custom.get("intro")
                            body_val = parsed_custom.get("body")
                            sign_off_val = parsed_custom.get("sign_off")
                    except Exception:
                        pass

                res = {"success": 0, "total": 0}
                if recipients_raw:
                    res = manager.run_campaign(
                        campaign_name=camp_name,
                        subject_template=job.get("subject") or type_cfg["default_subject"],
                        content_template="",
                        recipients=recipients_raw,
                        email_col="email",
                        name_col="name",
                        is_html=True,
                        attachments=attachments,
                        is_test_mode=bool(job.get("is_test", 1)),
                        delay_seconds=1.0,
                        existing_campaign_id=existing_camp_id,
                        template_key=norm_type,
                        intro_text=intro_val,
                        additional_note=job.get("additional_note"),
                        message_body=body_val,
                        sign_off=sign_off_val,
                    )

                if is_monthly:
                    # Lịch định kỳ hàng tháng: tính mốc gửi của tháng tiếp theo và tự động tái lập lịch
                    try:
                        old_dt = datetime.strptime(job["scheduled_time"], "%Y-%m-%d %H:%M:%S")
                        target_t = old_dt.time()
                    except Exception:
                        target_t = now_local().time()
                    rep_day = job.get("repeat_day") or (old_dt.day if "old_dt" in locals() else 1)
                    next_run_dt = compute_next_monthly_run(rep_day, target_t, from_dt=now_local())
                    next_run_str = next_run_dt.strftime("%Y-%m-%d %H:%M:%S")
                    reschedule_monthly_job(job_id, next_run_str)
                elif is_daily:
                    # Lịch định kỳ hàng ngày: tái lập lịch cho cùng giờ ngày hôm sau
                    try:
                        old_dt = datetime.strptime(job["scheduled_time"], "%Y-%m-%d %H:%M:%S")
                        target_t = old_dt.time()
                    except Exception:
                        target_t = now_local().time()
                    next_day = (now_local() + timedelta(days=1)).date()
                    next_run_dt = datetime.combine(next_day, target_t)
                    next_run_str = next_run_dt.strftime("%Y-%m-%d %H:%M:%S")
                    reschedule_monthly_job(job_id, next_run_str)
                else:
                    if res.get("early_stopped_msg"):
                        finish_scheduled_job(job_id, status="lỗi", error_message=res.get("early_stopped_msg"))
                    else:
                        finish_scheduled_job(job_id, status="đã gửi")

                executed_count += 1

            except Exception as exc:
                finish_scheduled_job(job_id, status="lỗi", error_message=str(exc))
            finally:
                if not is_monthly and not is_daily:
                    cleanup_scheduled_csv_file(job.get("file_path"), exclude_job_id=job_id)

        return {"jobs_executed": executed_count}


def get_global_scheduler() -> BackgroundScheduler:
    """Lấy thể hiện duy nhất của bộ lập lịch nền (Singleton)."""
    global _scheduler_instance
    with _scheduler_lock:
        if _scheduler_instance is None:
            init_db()
            _scheduler_instance = BackgroundScheduler()
            _scheduler_instance.start()
    return _scheduler_instance
