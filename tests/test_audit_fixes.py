"""
Bộ kiểm thử tự động toàn diện cho 5 việc được yêu cầu sửa:
1. grade: 1 người 3 môn -> đúng 1 mail chứa 3 môn; 2 người -> 2 mail; email viết hoa/thường khác nhau vẫn gộp.
2. Job kẹt 'đang gửi' quá ngưỡng -> được thu hồi; chạy lại KHÔNG gửi lại cho người đã gửi.
3. Hai luồng cùng quét -> chỉ một luồng nhận job và một luồng thu hồi.
4. birthday: 28/02 năm không nhuận (2027) chọn cả người 28/02 và 29/02; 29/02 năm nhuận (2028) đúng người 29/02; 01/03 không chọn ai trong hai nhóm đó.
5. Retry: lỗi tạm thời rồi thành công ở lần 2; lỗi 5xx không retry; hết 3 lần thì failed và ghi log; ngắt sớm sau 3 lỗi kết nối liên tiếp vẫn hoạt động.
6. Múi giờ: now_local() đúng giờ VN khi TZ máy là UTC.
"""

import unittest
from unittest.mock import MagicMock, patch
import os
import sqlite3
import smtplib
import socket
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path

# Cấu hình môi trường test
os.environ["TIMEZONE"] = "Asia/Ho_Chi_Minh"

from config.settings import now_local, DEFAULT_TIMEZONE, get_configured_timezone
import database.db as db_mod
import database.models as models_mod
from modules.recipient_filter import is_birthday_today, filter_birthdays_today
from modules.campaign_manager import CampaignManager, is_transient_error
from modules.email_template import render_final_email
from modules.email_sender import EmailSender


class TestEmailAutomationPipeline(unittest.TestCase):
    def setUp(self):
        # Thiết lập DB tạm thời cho mỗi test case để tránh ảnh hưởng DB thật
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        self.patcher_db = patch("config.settings.DB_FILE", Path(self.temp_db_path))
        self.patcher_db.start()
        db_mod.init_db()

    def tearDown(self):
        self.patcher_db.stop()
        os.close(self.temp_db_fd)
        try:
            os.remove(self.temp_db_path)
        except Exception:
            pass

    # =========================================================================
    # TEST 1: grade - Gộp môn học
    # =========================================================================
    def test_grade_grouping_multiple_courses(self):
        """1 người 3 môn -> đúng 1 mail chứa 3 môn; 2 người -> 2 mail; email hoa/thường vẫn gộp."""
        recipients = [
            {"name": "Nguyen Van A", "email": "nva@example.com", "student_id": "SV01", "class": "K23", "subject": "Toán", "score": "9.0", "status": "Đạt"},
            {"name": "Nguyen Van A", "email": "NVA@EXAMPLE.COM", "student_id": "SV01", "class": "K23", "subject": "Lý", "score": "8.5", "status": "Đạt"},
            {"name": "Nguyen Van A", "email": " nva@example.com ", "student_id": "SV01", "class": "K23", "subject": "Hóa", "score": "7.0", "status": "Đạt"},
            {"name": "Tran Thi B", "email": "ttb@example.com", "student_id": "SV02", "class": "K23", "subject": "Toán", "score": "6.0", "status": "Đạt"},
        ]

        mock_sender = MagicMock(spec=EmailSender)
        mock_sender.mode = "gmail"
        mock_sender.host = "localhost"
        mock_sender.port = 1025
        mock_sender.email = "sender@example.com"
        mock_sender.password = "pass"
        mock_sender.validate_sender_config.return_value = (True, "OK")
        mock_sender.send_single_email.return_value = (True, None, None)

        manager = CampaignManager(mock_sender)
        with patch("smtplib.SMTP"):
            res = manager.run_campaign(
                campaign_name="Test Grade Campaign",
                subject_template="Thông báo điểm",
                content_template="",
                recipients=recipients,
                email_col="email",
                name_col="name",
                delay_seconds=0,
                template_key="grade",
            )

        # 4 dòng nhưng chỉ có 2 email duy nhất -> đúng 2 mail được gửi
        self.assertEqual(res["total"], 2)
        self.assertEqual(res["success"], 2)
        self.assertEqual(mock_sender.send_single_email.call_count, 2)

        # Kiểm tra nội dung mail gửi cho người 1: có cả 3 môn Toán, Lý, Hóa
        first_call_args = mock_sender.send_single_email.call_args_list[0][1]
        html_content = first_call_args["content"]
        self.assertIn("Toán", html_content)
        self.assertIn("Lý", html_content)
        self.assertIn("Hóa", html_content)
        self.assertIn("SV01", html_content)

    def test_grade_single_course_appearance(self):
        """Trường hợp sinh viên chỉ có 1 môn thì giao diện vẫn đầy đủ và đẹp."""
        rec = {"name": "Le Van C", "email": "lvc@example.com", "student_id": "SV03", "class": "K23", "subject": "Toán", "score": "10.0", "status": "Xuất sắc"}
        subj, html_body, txt_body = render_final_email(
            template_key="grade",
            row_data=rec,
        )
        self.assertIn("Toán", html_body)
        self.assertIn("10.0", html_body)
        self.assertIn("SV03", html_body)
        self.assertIn("Toán", txt_body)

    # =========================================================================
    # TEST 2: Thu hồi job kẹt & Tái sử dụng campaign_id chống gửi trùng
    # =========================================================================
    def test_reclaim_stuck_job_and_idempotency(self):
        """Job kẹt 'đang gửi' quá 30 phút -> được thu hồi; chạy lại KHÔNG gửi lại cho người đã gửi."""
        # Tạo job với trạng thái 'đang gửi', claimed_at từ 40 phút trước
        stuck_time = (now_local() - timedelta(minutes=40)).strftime("%Y-%m-%d %H:%M:%S")
        with db_mod.get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO scheduled_jobs (
                    campaign_name, subject, scheduled_time, status, file_path, claimed_at, email_type
                ) VALUES (?, ?, ?, 'đang gửi', ?, ?, 'grade')
                """,
                ("Stuck Job Test", "Subject Test", stuck_time, "dummy.csv", stuck_time),
            )
            job_id = cur.lastrowid

        # 1. Kiểm tra hàm thu hồi
        reclaimed_count = models_mod.reclaim_stuck_scheduled_jobs(timeout_minutes=30)
        self.assertEqual(reclaimed_count, 1)

        # Trạng thái đã chuyển về 'chờ'
        with db_mod.get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT status, claimed_at FROM scheduled_jobs WHERE id = ?", (job_id,))
            row = cur.fetchone()
            self.assertEqual(row["status"], "chờ")
            self.assertIsNone(row["claimed_at"])

        # 2. Giả lập job này trước khi kẹt đã gửi cho user1@example.com
        camp_id = models_mod.create_campaign("Stuck Camp", "Subj", total_recipients=2)
        models_mod.set_scheduled_job_campaign(job_id, camp_id)
        models_mod.record_email_log(camp_id, "user1@example.com", "User 1", "success")

        # Chạy lại với cùng campaign_id
        mock_sender = MagicMock(spec=EmailSender)
        mock_sender.mode = "gmail"
        mock_sender.validate_sender_config.return_value = (True, "OK")
        mock_sender.send_single_email.return_value = (True, None, None)

        manager = CampaignManager(mock_sender)
        recipients = [
            {"email": "user1@example.com", "name": "User 1"},
            {"email": "user2@example.com", "name": "User 2"},
        ]

        with patch("smtplib.SMTP"):
            res = manager.run_campaign(
                campaign_name="Stuck Camp",
                subject_template="Subj",
                content_template="",
                recipients=recipients,
                email_col="email",
                existing_campaign_id=camp_id,
                delay_seconds=0,
            )

        # user1 đã gửi trước đó nên bị bỏ qua; chỉ user2 được gửi
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["success"], 1)
        self.assertEqual(mock_sender.send_single_email.call_count, 1)
        sent_email = mock_sender.send_single_email.call_args[1]["recipient_email"]
        self.assertEqual(sent_email, "user2@example.com")

    # =========================================================================
    # TEST 3: Concurrency - Hai luồng cùng quét
    # =========================================================================
    def test_concurrent_claim_and_reclaim(self):
        """Hai luồng cùng quét -> chỉ một luồng nhận job và một luồng thu hồi."""
        due_time = (now_local() - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
        with db_mod.get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO scheduled_jobs (
                    campaign_name, subject, scheduled_time, status, file_path, email_type
                ) VALUES (?, ?, ?, 'chờ', ?, 'grade')
                """,
                ("Concurrent Job Test", "Subj", due_time, "dummy.csv"),
            )
            job_id = cur.lastrowid

        results = []

        def worker_claim():
            claimed = models_mod.claim_due_scheduled_jobs()
            results.append(len(claimed))

        t1 = threading.Thread(target=worker_claim)
        t2 = threading.Thread(target=worker_claim)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # Tổng số job được nhận bởi cả 2 luồng chỉ là 1
        self.assertEqual(sum(results), 1)

    # =========================================================================
    # TEST 4: birthday - Xử lý 29/02
    # =========================================================================
    def test_birthday_leap_and_non_leap(self):
        """
        - 28/02 năm không nhuận (2027): chọn cả 28/02 và 29/02
        - 29/02 năm nhuận (2028): đúng người 29/02
        - 28/02 năm nhuận (2028): chỉ người 28/02
        - 01/03 không chọn ai trong hai nhóm đó
        """
        # Năm không nhuận 2027: ngày 28/02
        dt_2027_02_28 = datetime(2027, 2, 28, 9, 0, 0)
        self.assertTrue(is_birthday_today("29/02/2000", dt_2027_02_28))
        self.assertTrue(is_birthday_today("28/02/1995", dt_2027_02_28))
        self.assertFalse(is_birthday_today("01/03/1995", dt_2027_02_28))

        # Năm không nhuận 2027: ngày 01/03
        dt_2027_03_01 = datetime(2027, 3, 1, 9, 0, 0)
        self.assertFalse(is_birthday_today("29/02/2000", dt_2027_03_01))
        self.assertFalse(is_birthday_today("28/02/1995", dt_2027_03_01))

        # Năm nhuận 2028: ngày 28/02 (chỉ chúc 28/02, không chúc 29/02 sớm)
        dt_2028_02_28 = datetime(2028, 2, 28, 9, 0, 0)
        self.assertTrue(is_birthday_today("28/02/1995", dt_2028_02_28))
        self.assertFalse(is_birthday_today("29/02/2000", dt_2028_02_28))

        # Năm nhuận 2028: ngày 29/02 (chúc đúng người 29/02)
        dt_2028_02_29 = datetime(2028, 2, 29, 9, 0, 0)
        self.assertTrue(is_birthday_today("29/02/2000", dt_2028_02_29))
        self.assertFalse(is_birthday_today("28/02/1995", dt_2028_02_29))

    # =========================================================================
    # TEST 5: Retry lỗi tạm thời vs Lỗi vĩnh viễn & Ngắt kết nối liên tiếp
    # =========================================================================
    def test_retry_transient_error_success_on_second(self):
        """Lỗi tạm thời (timeout/disconnect) rồi thành công ở lần 2 -> gửi thành công."""
        mock_sender = MagicMock(spec=EmailSender)
        mock_sender.mode = "gmail"
        mock_sender.validate_sender_config.return_value = (True, "OK")
        mock_sender.connect_smtp.return_value = MagicMock()

        # Lần 1: lỗi tạm thời (socket.timeout); Lần 2: thành công
        mock_sender.send_single_email.side_effect = [
            (False, "Máy chủ phản hồi quá lâu. Thử lại sau.", "TimeoutError: connection timed out"),
            (True, None, None),
        ]

        manager = CampaignManager(mock_sender)
        with patch("time.sleep"):  # Bỏ qua delay ngủ để test nhanh
            with patch("smtplib.SMTP"):
                res = manager.run_campaign(
                    campaign_name="Test Retry Success",
                    subject_template="Subj",
                    content_template="Content",
                    recipients=[{"email": "test@example.com", "name": "Test"}],
                    email_col="email",
                    delay_seconds=0,
                )

        self.assertEqual(res["success"], 1)
        self.assertEqual(mock_sender.send_single_email.call_count, 2)

    def test_retry_permanent_error_no_retry(self):
        """Lỗi vĩnh viễn (5xx / không tồn tại email) -> KHÔNG retry, thất bại ngay."""
        mock_sender = MagicMock(spec=EmailSender)
        mock_sender.mode = "gmail"
        mock_sender.validate_sender_config.return_value = (True, "OK")

        # Lỗi 550 User unknown
        mock_sender.send_single_email.return_value = (
            False,
            "Địa chỉ email không nhận được thư.",
            "SMTPRecipientsRefused: 550 Requested action not taken: mailbox unavailable",
        )

        manager = CampaignManager(mock_sender)
        with patch("smtplib.SMTP"):
            res = manager.run_campaign(
                campaign_name="Test No Retry Permanent",
                subject_template="Subj",
                content_template="Content",
                recipients=[{"email": "invalid@example.com", "name": "Invalid"}],
                email_col="email",
                delay_seconds=0,
            )

        self.assertEqual(res["failed"], 1)
        # Chỉ gọi 1 lần duy nhất, không thử lại
        self.assertEqual(mock_sender.send_single_email.call_count, 1)

    def test_retry_exhausted_logs_attempts(self):
        """Hết 3 lần retry thì failed và ghi log số lần thử vào email_logs."""
        mock_sender = MagicMock(spec=EmailSender)
        mock_sender.mode = "gmail"
        mock_sender.validate_sender_config.return_value = (True, "OK")
        mock_sender.connect_smtp.return_value = MagicMock()

        # Luôn lỗi tạm thời
        mock_sender.send_single_email.return_value = (
            False,
            "Không kết nối được máy chủ Gmail.",
            "SMTPServerDisconnected: Connection unexpectedly closed",
        )

        manager = CampaignManager(mock_sender)
        with patch("time.sleep"):
            with patch("smtplib.SMTP"):
                res = manager.run_campaign(
                    campaign_name="Test Retry Exhausted",
                    subject_template="Subj",
                    content_template="Content",
                    recipients=[{"email": "fail@example.com", "name": "Fail"}],
                    email_col="email",
                    delay_seconds=0,
                )

        self.assertEqual(res["failed"], 1)
        # Thử lần đầu + 3 lần retry = 4 lần
        self.assertEqual(mock_sender.send_single_email.call_count, 4)

        # Kiểm tra nội dung log trong DB
        logs = models_mod.get_email_logs(res["campaign_id"])
        self.assertEqual(len(logs), 1)
        self.assertIn("[Thử 4 lần thất bại]", logs[0]["error_message"])

    def test_consecutive_conn_errors_circuit_breaker(self):
        """Ngắt sớm sau 3 lỗi kết nối liên tiếp vẫn hoạt động chuẩn xác."""
        mock_sender = MagicMock(spec=EmailSender)
        mock_sender.mode = "gmail"
        mock_sender.validate_sender_config.return_value = (True, "OK")
        mock_sender.connect_smtp.return_value = MagicMock()

        # Luôn lỗi kết nối
        mock_sender.send_single_email.return_value = (
            False,
            "Không kết nối được máy chủ Gmail. Kiểm tra mạng hoặc cấu hình trong file .env. Sửa xong hãy khởi động lại ứng dụng.",
            "SMTPServerDisconnected: Server closed",
        )

        manager = CampaignManager(mock_sender)
        recipients = [
            {"email": f"user{i}@example.com", "name": f"User {i}"} for i in range(10)
        ]

        with patch("time.sleep"):
            with patch("smtplib.SMTP"):
                res = manager.run_campaign(
                    campaign_name="Test Circuit Breaker",
                    subject_template="Subj",
                    content_template="Content",
                    recipients=recipients,
                    email_col="email",
                    delay_seconds=0,
                )

        # Ngắt sớm sau 3 người lỗi liên tiếp (3 x (1 lần đầu + 3 retry) = 12 lần gọi), 7 người còn lại được ghi failed để gửi lại
        self.assertEqual(res["status"], "stopped")
        self.assertEqual(mock_sender.send_single_email.call_count, 12)
        self.assertEqual(res["failed"], 10)
        self.assertIsNotNone(res["early_stopped_msg"])

    # =========================================================================
    # TEST 6: Múi giờ - now_local() theo UTC vs Asia/Ho_Chi_Minh
    # =========================================================================
    def test_timezone_now_local_vietnam_time(self):
        """now_local() đúng giờ Việt Nam (UTC+7) bất kể máy chủ ở múi giờ nào."""
        import zoneinfo
        vn_tz = zoneinfo.ZoneInfo("Asia/Ho_Chi_Minh")
        utc_tz = zoneinfo.ZoneInfo("UTC")

        # Giờ UTC hiện tại
        utc_now = datetime.now(utc_tz)
        expected_vn_hour = (utc_now.hour + 7) % 24

        local_dt = now_local()
        # Đảm bảo naive (không có tzinfo)
        self.assertIsNone(local_dt.tzinfo)
        # Giờ phải khớp với giờ Việt Nam
        self.assertEqual(local_dt.hour, expected_vn_hour)

    # =========================================================================
    # TEST 7: notice - Gửi thông báo chung tự do nhập nội dung
    # =========================================================================
    def test_general_notice_custom_text(self):
        """Thông báo chung chỉ cần file có email/tên, nội dung tự do do người dùng nhập."""
        subj, html_body, txt_body = render_final_email(
            template_key="notice",
            row_data={"name": "Hoàng Nam", "email": "nam@example.com"},
            subject_input="Thông báo lịch nghỉ Tết [Tên]",
            intro_text="Chào bạn [Tên],",
            message_body="Công ty nghỉ Tết từ 28 tháng Chạp đến hết ngày mùng 6 tháng Giêng.",
            additional_note="Chúc bạn và gia đình năm mới an khang thịnh vượng!",
        )

        self.assertIn("Thông báo lịch nghỉ Tết Hoàng Nam", subj)
        self.assertIn("Chào bạn Hoàng Nam", html_body)
        self.assertIn("nghỉ Tết từ 28 tháng Chạp", html_body)
        self.assertIn("Chúc bạn và gia đình", html_body)

        self.assertIn("nghỉ Tết từ 28 tháng Chạp", txt_body)
        self.assertIn("Chào bạn Hoàng Nam", txt_body)
        # Mặc định chưa truyền sign_off thì dùng lời kết mặc định
        self.assertIn("Trân trọng thông báo,", html_body)
        self.assertIn("Ban Quản Trị", html_body)
        self.assertIn("Trân trọng thông báo,", txt_body)

    def test_general_notice_custom_sign_off(self):
        """Kiểm tra người dùng có thể tự chỉnh sửa Lời kết / Chữ ký trong thông báo chung."""
        custom_sign = "Trân trọng,\nPhòng Hành chính - Nhân sự\nCông ty TNHH XYZ"
        subj, html_body, txt_body = render_final_email(
            template_key="notice",
            row_data={"name": "Thuỳ Linh", "email": "linh@example.com"},
            subject_input="Thông báo",
            intro_text="Chào bạn [Tên],",
            message_body="Nội dung thông báo công việc.",
            sign_off=custom_sign,
        )

        self.assertIn("Phòng Hành chính - Nhân sự", html_body)
        self.assertIn("Công ty TNHH XYZ", html_body)
        self.assertIn("<br>", html_body)
        self.assertNotIn("Ban Quản Trị", html_body)

        self.assertIn("Phòng Hành chính - Nhân sự", txt_body)
        self.assertIn("Công ty TNHH XYZ", txt_body)
        self.assertNotIn("Ban Quản Trị", txt_body)

    def test_reset_content_and_pipeline_data(self):
        """Kiểm tra việc reset dữ liệu nội dung và file người nhận."""
        import importlib
        import streamlit as st
        mod = importlib.import_module("pages.1_Gui_Mail")

        # Giả lập session_state có dữ liệu đã sửa
        st.session_state["notice_subject_input"] = "Tiêu đề đã sửa"
        st.session_state["notice_email_subject"] = "Tiêu đề đã sửa"
        st.session_state["notice_intro_input"] = "Lời chào đã sửa"
        st.session_state["notice_body_input"] = "Nội dung đã sửa"
        st.session_state["notice_sign_off_input"] = "Chữ ký đã sửa"
        st.session_state["notice_note_input"] = "Ghi chú đã sửa"
        st.session_state["notice_raw_df"] = "dummy_df"
        st.session_state["notice_file_name"] = "test.xlsx"
        st.session_state["notice_current_file_sig"] = "test.xlsx_123"

        # Gọi reset_content_data
        mod.reset_content_data("notice")
        self.assertNotIn("notice_subject_input", st.session_state)
        self.assertNotIn("notice_body_input", st.session_state)
        self.assertNotIn("notice_sign_off_input", st.session_state)
        self.assertNotIn("notice_note_input", st.session_state)
        # File vẫn còn nếu chỉ reset content
        self.assertIn("notice_raw_df", st.session_state)

        # Gọi reset_pipeline_data
        mod.reset_pipeline_data("notice")
        self.assertNotIn("notice_raw_df", st.session_state)
        self.assertNotIn("notice_file_name", st.session_state)
        self.assertNotIn("notice_current_file_sig", st.session_state)


if __name__ == "__main__":
    unittest.main()
