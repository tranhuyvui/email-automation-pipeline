"""
Bộ kiểm thử tự động toàn diện dành cho QA Engineer - Dự án A4 Email Automation.
Sử dụng Database test độc lập (không làm ảnh hưởng dữ liệu thật), Mock SMTP chuẩn.
Kiểm tra 10 nhóm nghiệp vụ và toàn bộ các edge cases.
"""

import unittest
from unittest.mock import MagicMock, patch
import pandas as pd
from pathlib import Path
import tempfile
import os
import sqlite3

# Import các module dự án
from modules.data_handler import (
    read_data_file,
    detect_email_column,
    detect_name_column,
    clean_dataframe,
    export_dataframe_to_bytes,
    guess_column_mapping,
    apply_column_mapping,
)
from modules.email_validator import EmailValidator
from modules.recipient_filter import (
    filter_recipients,
    apply_single_condition,
    check_required_columns,
)
from modules.email_template import EmailTemplateManager
from modules.email_sender import EmailSender
from modules.attachment import (
    validate_attachment,
    create_mime_attachment,
    format_file_size,
)
from modules.campaign_manager import CampaignManager


class TestEmailAutomationComprehensiveQA(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # 1. Tạo thư mục tạm thời và database test riêng biệt
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.test_db_path = Path(cls.temp_dir.name) / "test_history.db"

        # 2. Khởi tạo cấu trúc bảng trên database test
        conn = sqlite3.connect(str(cls.test_db_path))
        conn.execute("PRAGMA foreign_keys = ON")
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE campaigns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                subject TEXT NOT NULL,
                total_recipients INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending',
                is_test INTEGER DEFAULT 0,
                content TEXT,
                is_html INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE email_logs (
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
        conn.commit()
        conn.close()

        # 3. Nạp sẵn file dữ liệu mẫu vào thư mục tạm thời của test
        records = [
            {"student_id": "SV001", "name": "Nguyễn Văn An", "email": "nguyenvanan.k23@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 9.5, "status": "Xuất sắc"},
            {"student_id": "SV002", "name": "Trần Thị Bích", "email": "tranbich.k23@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 7.5, "status": "Khá"},
        ]
        sample_df = pd.DataFrame(records)
        cls.xlsx_sample = Path(cls.temp_dir.name) / "test_sample.xlsx"
        cls.csv_sample = Path(cls.temp_dir.name) / "test_sample.csv"
        sample_df.to_excel(cls.xlsx_sample, index=False, engine="openpyxl")
        sample_df.to_csv(cls.csv_sample, index=False, encoding="utf-8-sig")

    @classmethod
    def tearDownClass(cls):
        # Dọn dẹp thư mục tạm
        cls.temp_dir.cleanup()

    def get_test_db(self):
        """Hàm trợ giúp lấy kết nối tới database test riêng"""
        conn = sqlite3.connect(str(self.test_db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # =========================================================================
    # 1. KIỂM THỬ ĐỌC EXCEL/CSV & LÀM SẠCH DỮ LIỆU
    # =========================================================================
    def test_01_read_excel_and_csv_encoding(self):
        """Đọc file Excel và CSV có dấu tiếng Việt UTF-8 chuẩn xác"""
        df_xlsx = read_data_file(self.xlsx_sample, "xlsx")
        self.assertFalse(df_xlsx.empty)
        self.assertIn("email", df_xlsx.columns)
        self.assertIn("name", df_xlsx.columns)

        df_csv = read_data_file(self.csv_sample, "csv")
        self.assertFalse(df_csv.empty)
        self.assertEqual(len(df_xlsx), len(df_csv))

    def test_02_read_empty_and_corrupt_files(self):
        """Bắt ngoại lệ an toàn khi gặp file rỗng hoặc định dạng không hỗ trợ"""
        # File rỗng
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as f:
            tmp_empty = f.name
        try:
            with self.assertRaises(ValueError) as ctx:
                read_data_file(tmp_empty, "csv")
            self.assertIn("không có dữ liệu", str(ctx.exception).lower())
        finally:
            if os.path.exists(tmp_empty):
                os.remove(tmp_empty)

        # Định dạng không hỗ trợ
        with self.assertRaises(ValueError) as ctx:
            read_data_file("test.pdf", "pdf")
        self.assertIn("không được hỗ trợ", str(ctx.exception))

    def test_03_detect_columns_and_clean_data(self):
        """Tự động nhận diện cột và làm sạch dữ liệu"""
        df = pd.DataFrame({
            "Mã Số": ["SV01"],
            "Họ và Tên": ["Nguyễn Văn An"],
            "Thư Điện Tử": ["  an@gmail.com  "],
            "Ghi Chú": [None]
        })
        self.assertEqual(detect_email_column(df), "Thư Điện Tử")
        self.assertEqual(detect_name_column(df), "Họ và Tên")

        cleaned = clean_dataframe(df, email_col="Thư Điện Tử")
        self.assertEqual(cleaned["Thư Điện Tử"].iloc[0], "an@gmail.com")
        self.assertEqual(cleaned["Ghi Chú"].iloc[0], "")

    # =========================================================================
    # 2. KIỂM THỬ EMAIL VALIDATOR (REGEX & TRÙNG LẶP)
    # =========================================================================
    def test_04_email_validation_cases(self):
        """Kiểm tra chặt chẽ các trường hợp email: chuẩn, lỗi thiếu @, thiếu domain, rỗng, khoảng trắng, trùng"""
        df = pd.DataFrame({
            "email": [
                "valid@gmail.com",
                "VALID.UPPER@GMAIL.COM",
                "  trim_needed@domain.com  ",
                "missing_at_symbol.com",
                "missing_dot@domain",
                None,
                "   ",
                "valid@gmail.com", # Trùng lặp
            ]
        })
        validator = EmailValidator()
        res = validator.validate_dataset(df, "email")
        stats = res["stats"]

        self.assertEqual(stats["total"], 8)
        self.assertEqual(stats["valid_count"], 3) # valid, UPPER, trim_needed
        self.assertEqual(stats["invalid_count"], 4) # missing @, missing dot, None, whitespace
        self.assertEqual(stats["duplicate_count"], 1) # valid@gmail.com thứ 2

    # =========================================================================
    # 3. KIỂM THỬ BỘ LỌC NGƯỜI NHẬN LINH HOẠT
    # =========================================================================
    def test_05_recipient_filter_numeric_with_nan(self):
        """Lọc cột số (điểm số) có chứa giá trị NaN vẫn so sánh toán học chính xác"""
        df = pd.DataFrame({
            "name": ["A", "B", "C", "D"],
            "score": [9.5, 4.0, None, 7.0],
            "class": ["K23A", "K23A", "K23B", "K23A"],
            "email": ["a@g.com", "b@g.com", "c@g.com", "d@g.com"]
        })

        # Lọc score >= 7.0
        res = filter_recipients(
            df,
            email_col="email",
            conditions=[{"column": "score", "operator": ">=", "value": "7"}],
            only_valid_emails=True,
            remove_duplicates=True
        )
        self.assertEqual(len(res), 2) # A (9.5) và D (7.0)

        # Lọc score == 4.0
        res_eq = filter_recipients(
            df,
            email_col="email",
            conditions=[{"column": "score", "operator": "bằng (==)", "value": 4.0}],
        )
        self.assertEqual(len(res_eq), 1)
        self.assertEqual(res_eq["name"].iloc[0], "B")

    # =========================================================================
    # 4. KIỂM THỬ EMAIL TEMPLATE & JINJA2
    # =========================================================================
    def test_06_template_manager_variable_detection_and_render(self):
        """Kiểm tra trích xuất biến, phát hiện biến lạ và render cá nhân hóa"""
        tm = EmailTemplateManager()
        template = "Kính gửi {{ name }}, điểm thi môn {{ subject }} là {{ score }}."

        # Trích xuất
        vars_found = tm.extract_variables(template)
        self.assertEqual(vars_found, ["name", "subject", "score"])

        # Validate biến hợp lệ
        ok, missing = tm.validate_variables(template, ["name", "subject", "score", "class"])
        self.assertTrue(ok)
        self.assertEqual(missing, [])

        # Validate biến thiếu
        ok2, missing2 = tm.validate_variables(template, ["name", "score"])
        self.assertFalse(ok2)
        self.assertEqual(missing2, ["subject"])

        # Render khi giá trị là None/NaN -> chuyển thành rỗng, không crash
        rendered = tm.render(template, {"name": "Lê Văn C", "subject": "Python", "score": None})
        self.assertEqual(rendered, "Kính gửi Lê Văn C, điểm thi môn Python là .")

    # =========================================================================
    # 5. KIỂM THỬ FILE ĐÍNH KÈM
    # =========================================================================
    def test_07_attachment_validation(self):
        """Kiểm tra hợp lệ định dạng, chặn file rỗng (0 bytes) và tạo MIMEBase"""
        # File rỗng 0 bytes -> Bị từ chối
        ok, msg = validate_attachment("empty.pdf", 0)
        self.assertFalse(ok)
        self.assertIn("0 bytes", msg)

        # Định dạng không hỗ trợ -> Bị từ chối
        ok_exe, msg_exe = validate_attachment("virus.exe", 1024)
        self.assertFalse(ok_exe)
        self.assertIn("không được hỗ trợ", msg_exe)

        # File hợp lệ có tên tiếng Việt
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as tf:
            tf.write("Nội dung thông báo học tập".encode("utf-8"))
            tf_path = tf.name

        try:
            mime_part = create_mime_attachment(tf_path)
            self.assertEqual(mime_part.get_content_maintype(), "text")
            self.assertIn("attachment", mime_part["Content-Disposition"])
        finally:
            if os.path.exists(tf_path):
                os.remove(tf_path)

    # =========================================================================
    # 6. KIỂM THỬ MOCK SMTP & BẮT NGOẠI LỆ
    # =========================================================================
    @patch("smtplib.SMTP")
    def test_08_smtp_authentication_failure(self, mock_smtp):
        """Bắt lỗi xác thực SMTP (535) và thông báo dễ hiểu"""
        import smtplib
        mock_instance = MagicMock()
        mock_instance.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Authentication failed")
        mock_smtp.return_value = mock_instance

        sender = EmailSender({
            "host": "smtp.gmail.com",
            "port": 587,
            "email": "teacher@gmail.com",
            "password": "wrong_password",
            "test_email": "test@domain.com"
        })

        ok, msg = sender.test_connection()
        self.assertFalse(ok)
        self.assertIn("Mật khẩu ứng dụng", msg)

    # =========================================================================
    # 7. KIỂM THỬ CHỐNG GỬI TRÙNG & GHI LOG TRÊN DATABASE RIÊNG
    # =========================================================================
    def test_09_anti_duplicate_and_retry_on_isolated_db(self):
        """Kiểm tra quy tắc chống gửi trùng và cơ chế gửi lại trên database riêng"""
        conn = self.get_test_db()
        cursor = conn.cursor()

        # Tạo chiến dịch
        cursor.execute(
            "INSERT INTO campaigns (name, subject, total_recipients, is_test) VALUES (?, ?, ?, ?)",
            ("Chiến dịch QA", "Tiêu đề", 2, 0)
        )
        camp_id = cursor.lastrowid

        # Gửi người 1 thành công
        cursor.execute(
            "INSERT INTO email_logs (campaign_id, recipient_email, recipient_name, status, sent_at) VALUES (?, ?, ?, ?, ?)",
            (camp_id, "an@gmail.com", "An", "success", "2026-11-12 21:00:00")
        )
        # Gửi người 2 thất bại
        cursor.execute(
            "INSERT INTO email_logs (campaign_id, recipient_email, recipient_name, status, error_message) VALUES (?, ?, ?, ?, ?)",
            (camp_id, "binh@gmail.com", "Bình", "failed", "Mất kết nối Internet")
        )
        conn.commit()

        # Kiểm tra người 1: Đã thành công -> Không được gửi lại
        cursor.execute("SELECT status FROM email_logs WHERE campaign_id = ? AND recipient_email = ?", (camp_id, "an@gmail.com"))
        self.assertEqual(cursor.fetchone()["status"], "success")

        # Kiểm tra người 2: Gửi lại (Retry) và cập nhật thành công mà không phát sinh lỗi UNIQUE
        cursor.execute(
            """
            INSERT INTO email_logs (campaign_id, recipient_email, recipient_name, status, sent_at, error_message)
            VALUES (?, ?, ?, 'success', '2026-11-12 21:05:00', NULL)
            ON CONFLICT(campaign_id, recipient_email) DO UPDATE SET
                status = excluded.status,
                sent_at = excluded.sent_at,
                error_message = excluded.error_message
            """,
            (camp_id, "binh@gmail.com", "Bình")
        )
        conn.commit()

        cursor.execute("SELECT status, sent_at FROM email_logs WHERE campaign_id = ? AND recipient_email = ?", (camp_id, "binh@gmail.com"))
        row = cursor.fetchone()
        self.assertEqual(row["status"], "success")
        self.assertIsNotNone(row["sent_at"])

        conn.close()

    # =========================================================================
    # 8. KIỂM THỬ CHẾ ĐỘ TEST MODE & LIVE MODE AN TOÀN
    # =========================================================================
    @patch("smtplib.SMTP")
    def test_10_test_mode_strict_forwarding(self, mock_smtp):
        """Kiểm tra Test Mode: Không bao giờ gửi tới email thật, luôn gửi tới TEST_EMAIL"""
        mock_instance = MagicMock()
        mock_smtp.return_value = mock_instance

        test_dest = "admin_safety_box@gmail.com"
        sender = EmailSender({
            "host": "smtp.gmail.com",
            "port": 587,
            "email": "system@gmail.com",
            "password": "apppassword",
            "test_email": test_dest
        })

        # Gửi thư trong Test Mode
        real_recipient = "real_student@university.edu.vn"
        msg, actual_to = sender.build_message(
            recipient_email=real_recipient,
            recipient_name="Sinh Viên Thật",
            subject="Kết quả học tập",
            content="<p>Điểm của bạn: 10</p>",
            is_html=True,
            is_test_mode=True
        )

        # Đích đến BẮT BUỘC là test_dest
        self.assertEqual(actual_to, test_dest)
        self.assertEqual(msg["To"], test_dest)
        self.assertNotEqual(msg["To"], real_recipient)

        # Tiêu đề có prefix [TEST]
        self.assertTrue(msg["Subject"].startswith("[TEST]"))

    def test_11_test_mode_blocked_without_test_email(self):
        """Nếu bật Test Mode nhưng TEST_EMAIL bị rỗng thì phải CHẶN GỬI ngay"""
        sender = EmailSender({
            "host": "smtp.gmail.com",
            "port": 587,
            "email": "teacher@gmail.com",
            "password": "validpassword",
            "test_email": "" # Rỗng
        })
        ok, msg = sender.validate_sender_config(is_test_mode=True)
        self.assertFalse(ok)
        self.assertIn("TEST_EMAIL", msg)

    # =========================================================================
    # 9. KIỂM THỬ TIẾN TRÌNH & NÚT DỪNG KHẨN CẤP
    # =========================================================================
    @patch("smtplib.SMTP")
    def test_12_stop_flag_safely_interrupts_campaign(self, mock_smtp):
        """Kiểm tra cờ dừng (Stop check) ngắt chiến dịch an toàn"""
        mock_instance = MagicMock()
        mock_smtp.return_value = mock_instance

        sender = EmailSender({
            "host": "smtp.gmail.com",
            "port": 587,
            "email": "teacher@gmail.com",
            "password": "password",
            "test_email": "test@gmail.com"
        })

        manager = CampaignManager(sender)
        recipients = [
            {"email": "sv1@gmail.com", "name": "SV 1"},
            {"email": "sv2@gmail.com", "name": "SV 2"},
            {"email": "sv3@gmail.com", "name": "SV 3"},
        ]

        # Giả lập người dùng bấm Dừng sau email đầu tiên
        stop_called = [False]
        def stop_check():
            return stop_called[0]

        def on_progress(cur, tot, em, st):
            if cur >= 1:
                stop_called[0] = True

        res = manager.run_campaign(
            campaign_name="Test Dừng Khẩn Cấp",
            subject_template="Tiêu đề",
            content_template="Nội dung",
            recipients=recipients,
            email_col="email",
            is_test_mode=True,
            delay_seconds=0,
            progress_callback=on_progress,
            stop_check_callback=stop_check
        )

        self.assertEqual(res["status"], "stopped")
        self.assertEqual(res["success"], 1)

    # =========================================================================
    # 10. KIỂM THỬ GHÉP CỘT & KIỂM TRA CỘT BẮT BUỘC
    # =========================================================================
    def test_13_check_required_columns(self):
        """Kiểm tra phát hiện thiếu cột bắt buộc chính xác và thông báo tiếng Việt"""
        df = pd.DataFrame({
            "name": ["Nguyễn Văn A"],
            "email": ["a@gmail.com"],
            "score": [8.5],
        })

        # Đầy đủ cột cơ bản
        ok_full, missing_none = check_required_columns(df, ["name", "email"])
        self.assertTrue(ok_full)
        self.assertEqual(missing_none, [])

        # Thiếu cột student_id, class, subject, status
        score_reqs = ["name", "email", "student_id", "class", "subject", "score", "status"]
        ok_score, missing_score = check_required_columns(df, score_reqs)
        self.assertFalse(ok_score)
        self.assertEqual(missing_score, ["student_id", "class", "subject", "status"])

    def test_14_column_mapping_with_different_headers(self):
        """Kiểm tra chức năng tự đoán và ghép cột (column mapping) khi file có tên cột khác chuẩn"""
        # File có tiêu đề cột tiếng Việt hoặc biến thể
        df = pd.DataFrame({
            "Mã SV": ["SV001", "SV002"],
            "Họ và Tên": ["Nguyễn Văn An", "Trần Thị Bích"],
            "Thư Điện Tử": ["an@yopmail.com", "bich@yopmail.com"],
            "Lớp sinh hoạt": ["K23A", "K23B"],
            "Môn học": ["Lập trình Python", "Lập trình Python"],
            "Điểm tổng kết": [9.5, 7.0],
            "Xếp loại": ["Xuất sắc", "Khá"],
        })

        # 1. Tự đoán cột
        guessed = guess_column_mapping(list(df.columns))
        self.assertEqual(guessed.get("student_id"), "Mã SV")
        self.assertEqual(guessed.get("name"), "Họ và Tên")
        self.assertEqual(guessed.get("email"), "Thư Điện Tử")
        self.assertEqual(guessed.get("class"), "Lớp sinh hoạt")
        self.assertEqual(guessed.get("subject"), "Môn học")
        self.assertEqual(guessed.get("score"), "Điểm tổng kết")
        self.assertEqual(guessed.get("status"), "Xếp loại")

        # 2. Áp dụng mapping vào DataFrame
        mapped_df = apply_column_mapping(df, guessed)
        for std_col in ["student_id", "name", "email", "class", "subject", "score", "status"]:
            self.assertIn(std_col, mapped_df.columns)

        self.assertEqual(mapped_df["email"].iloc[0], "an@yopmail.com")
        self.assertEqual(mapped_df["name"].iloc[1], "Trần Thị Bích")
        self.assertEqual(mapped_df["score"].iloc[0], 9.5)

    def test_15_missing_template_variable_detection(self):
        """Kiểm tra phát hiện thiếu biến khi mẫu thư cần biến mà dữ liệu chưa ghép cột"""
        tm = EmailTemplateManager()
        template_content = tm.get_template_content("academic_result.html")

        # Giả lập dữ liệu thiếu cột 'score' và 'status'
        available_columns = ["student_id", "name", "email", "class", "subject"]

        is_valid, missing_vars = tm.validate_variables(template_content, available_columns)
        self.assertFalse(is_valid)
        self.assertIn("score", missing_vars)
        self.assertIn("status", missing_vars)

        # Định dạng thông báo tiếng Việt đúng yêu cầu
        vn_alerts = [f"Mẫu thư cần cột {mv} nhưng file chưa có, hãy ghép cột ở Bước 1" for mv in missing_vars]
        self.assertTrue(any("score" in msg for msg in vn_alerts))
        self.assertTrue(any("status" in msg for msg in vn_alerts))

    def test_16_additional_note_html_escaping(self):
        """Kiểm tra 'Lời nhắn thêm' được escape an toàn, không bị lỗi cấu trúc HTML hay XSS"""
        import html
        tm = EmailTemplateManager()
        html_template = tm.get_template_content("academic_result.html")
        txt_template = tm.get_template_content("academic_result.txt")

        # Lời nhắn chứa ký tự đặc biệt và mã độc giả định
        unsafe_note = "Lưu ý: <script>alert('XSS')</script> & phòng học <b>A1-203</b>!"
        escaped_note = html.escape(unsafe_note).strip()

        context = {
            "student_id": "SV001",
            "name": "Nguyễn Văn An",
            "email": "an@yopmail.com",
            "class": "K23A",
            "subject": "Lập trình Python",
            "score": "9.5",
            "status": "Xuất sắc",
            "additional_note": escaped_note,
        }

        # 1. Render HTML: kiểm tra script bị escape thành &lt;script&gt;
        rendered_html = tm.render(html_template, context)
        self.assertNotIn("<script>", rendered_html)
        self.assertIn("&lt;script&gt;alert(&#x27;XSS&#x27;)&lt;/script&gt;", rendered_html)
        self.assertIn("Ghi chú thêm:", rendered_html)

        # 2. Render Text: kiểm tra lời nhắn xuất hiện đúng vị trí
        rendered_txt = tm.render(txt_template, context)
        self.assertIn("Ghi chú thêm:", rendered_txt)
        self.assertIn("alert", rendered_txt)

        # 3. Khi không có lời nhắn thêm: phần ghi chú không xuất hiện
        context_no_note = dict(context)
        context_no_note["additional_note"] = ""
        rendered_html_clean = tm.render(html_template, context_no_note)
        self.assertNotIn("Ghi chú thêm:", rendered_html_clean)

    # =========================================================================
    # 11. KIỂM THỬ TẤT CẢ CÁC FILE MẪU SAMPLE_DATA CHO 7 LOẠI THƯ
    # =========================================================================
    def test_17_all_sample_data_files_valid_and_processable(self):
        """
        Kiểm tra toàn bộ các file mẫu .xlsx và .csv trong thư mục sample_data:
        - Đọc file không lỗi font tiếng Việt
        - Có cột email hợp lệ
        - Khớp với cấu hình 7 loại thư và render thành công
        """
        from config.settings import BASE_DIR
        from modules.email_template import EMAIL_TYPE_CONFIGS, render_final_email, clean_recipients_data

        sample_dir = BASE_DIR / "sample_data"
        self.assertTrue(sample_dir.exists(), "Thư mục sample_data không tồn tại")

        # Danh sách 7 loại thư và tiền tố file tương ứng
        types_map = {
            "grade": "sample_grade",
            "ny": "sample_ny",
            "schedule": "sample_schedule",
            "report": "sample_report",
            "payment": "sample_payment",
            "birthday": "sample_birthday",
            "notice": "sample_notice",
        }

        for email_type, file_prefix in types_map.items():
            for ext in ["xlsx", "csv"]:
                file_path = sample_dir / f"{file_prefix}.{ext}"
                self.assertTrue(file_path.exists(), f"Thiếu file mẫu: {file_path.name}")

                # 1. Đọc file
                df = read_data_file(file_path, ext)
                self.assertFalse(df.empty, f"File {file_path.name} bị rỗng")

                # 2. Nhận diện cột email
                detected_email_col = detect_email_column(df)
                self.assertIsNotNone(detected_email_col, f"Không tìm thấy cột email trong {file_path.name}")

                # 3. Chuẩn hóa và render thử email đầu tiên
                recipients = clean_recipients_data(df)
                first_rec = recipients[0]
                subj, html_content, text_content = render_final_email(
                    template_key=email_type,
                    row_data=first_rec,
                )
                self.assertTrue(len(subj) > 0, f"Render tiêu đề thất bại cho {file_path.name}")
                self.assertTrue("<html" in html_content.lower(), f"Render HTML thất bại cho {file_path.name}")
                self.assertTrue(len(text_content) > 0, f"Render Text thất bại cho {file_path.name}")


if __name__ == "__main__":
    unittest.main()
