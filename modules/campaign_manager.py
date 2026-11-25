"""
Module campaign_manager.py: Quản lý toàn diện vòng đời chiến dịch gửi email.
Điều phối chống gửi trùng bằng SQLite, hiển thị tiến trình và xử lý lỗi độc lập cho từng người nhận.
"""

import time
import smtplib
import re
from typing import List, Dict, Any, Optional, Callable
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

from database.models import (
    create_campaign,
    update_campaign_status,
    is_email_already_sent,
    record_email_log,
    get_email_logs,
)
from modules.email_sender import EmailSender
from modules.email_template import EmailTemplateManager, render_final_email

# Các loại lỗi được tính là lỗi kết nối/xác thực (kích hoạt dừng sớm)
_CONN_AUTH_FRIENDLY = {
    "Không kết nối được máy chủ Gmail. Kiểm tra mạng hoặc cấu hình trong file .env. Sửa xong hãy khởi động lại ứng dụng.",
    "Sai email hoặc Mật khẩu ứng dụng. Kiểm tra lại SMTP_EMAIL và SMTP_PASSWORD trong file .env. Sửa xong hãy khởi động lại ứng dụng.",
    "Không kết nối được MailHog. Hãy chạy MailHog trước, sửa xong hãy thử lại.",
    "Máy chủ phản hồi quá lâu. Thử lại sau.",
}
# Số lỗi liên tiếp trước khi dừng chiến dịch
_MAX_CONSEC_CONN_ERRORS = 3

# Cấu hình retry cho lỗi tạm thời
DEFAULT_RETRY_BACKOFF = [2.0, 5.0, 15.0]


def is_transient_error(tech_detail: str) -> bool:
    """
    Xác định xem lỗi có phải lỗi tạm thời hay không:
    - Timeout, mất kết nối (SMTPServerDisconnected, BrokenPipeError, ConnectionResetError, ConnectionRefusedError).
    - Mã phản hồi SMTP 4xx (lỗi tạm thời của server mail).
    KHÔNG retry với lỗi vĩnh viễn:
    - 5xx (550 User not found, 535 Auth failed, 501 Syntax error, v.v.).
    - SenderConfigError, SMTPAuthenticationError.
    """
    if not tech_detail:
        return False
    td = tech_detail.lower()

    # Các lỗi vĩnh viễn loại trừ trước
    if "authenticationerror" in td or "senderconfigerror" in td:
        return False
    if re.search(r"\b5\d{2}\b", td):
        return False

    # Các lỗi tạm thời được chấp nhận
    if any(k in td for k in [
        "timeout",
        "serverdisconnected",
        "connectionrefused",
        "connectionreset",
        "brokenpipe",
        "gaierror",
        "connecterror",
        "oserror",
    ]):
        return True

    # Mã SMTP 4xx
    if re.search(r"\b4\d{2}\b", td):
        return True

    return False


class CampaignManager:
    """
    Điều phối thực thi chiến dịch gửi email, lưu vết và chống trùng lặp.
    """

    def __init__(self, sender: Optional[EmailSender] = None):
        self.sender = sender or EmailSender()
        self.template_manager = EmailTemplateManager()

    def run_campaign(
        self,
        campaign_name: str,
        subject_template: str,
        content_template: str,
        recipients: List[Dict[str, Any]],
        email_col: str,
        name_col: Optional[str] = None,
        is_html: bool = True,
        attachments: Optional[List[str]] = None,
        is_test_mode: bool = True,
        delay_seconds: float = 1.0,
        progress_callback: Optional[Callable[[int, int, str, str], None]] = None,
        stop_check_callback: Optional[Callable[[], bool]] = None,
        existing_campaign_id: Optional[int] = None,
        text_template: Optional[str] = None,
        recipients_text: Optional[List[Dict[str, Any]]] = None,
        template_key: Optional[str] = None,
        intro_text: Optional[str] = None,
        additional_note: Optional[str] = None,
        message_body: Optional[str] = None,
        sign_off: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Khởi chạy hoặc tiếp tục một chiến dịch gửi email.
        - Chống gửi trùng: Bỏ qua những email đã gửi thành công trước đó trong chiến dịch.
        - Một lỗi gửi không làm ngắt quãng toàn bộ quá trình (trừ lỗi kết nối/xác thực liên tiếp).
        - Cập nhật database tức thì sau mỗi email.
        """
        # Kiểm tra cấu hình người gửi trước khi bắt đầu
        is_ready, ready_msg = self.sender.validate_sender_config(is_test_mode=is_test_mode)
        if not is_ready:
            raise ValueError(f"Cấu hình chưa sẵn sàng: {ready_msg}")

        # Xử lý gộp dòng cho loại grade (gửi điểm): nhóm các môn theo email duy nhất
        from modules.email_template import normalize_email_type
        eff_recipients = recipients
        if template_key and normalize_email_type(template_key) == "grade":
            grouped_map: Dict[str, Dict[str, Any]] = {}
            for row in recipients:
                raw_em = row.get(email_col, "")
                clean_em = str(raw_em).strip().lower() if raw_em else ""
                if not clean_em:
                    continue

                if clean_em not in grouped_map:
                    base_rec = dict(row)
                    # Khởi tạo danh sách môn học
                    first_course = {
                        "subject": str(row.get("subject", "")).strip(),
                        "score": str(row.get("score", "")).strip(),
                        "status": str(row.get("status", "")).strip(),
                    }
                    base_rec["courses"] = [first_course]
                    grouped_map[clean_em] = base_rec
                else:
                    target_rec = grouped_map[clean_em]
                    # Cảnh báo nếu cùng email nhưng khác thông tin chung (name, student_id, class)
                    for common_f in ["name", "student_id", "class"]:
                        val_old = str(target_rec.get(common_f, "")).strip()
                        val_new = str(row.get(common_f, "")).strip()
                        if val_old and val_new and val_old.lower() != val_new.lower():
                            logger.warning(
                                f"Cảnh báo: Email {clean_em} có trường '{common_f}' khác nhau giữa các dòng: "
                                f"'{val_old}' vs '{val_new}'. Sẽ dùng giá trị từ dòng đầu tiên."
                            )
                    # Bổ sung môn học tiếp theo
                    new_course = {
                        "subject": str(row.get("subject", "")).strip(),
                        "score": str(row.get("score", "")).strip(),
                        "status": str(row.get("status", "")).strip(),
                    }
                    target_rec["courses"].append(new_course)

            eff_recipients = list(grouped_map.values())

        total_recipients = len(eff_recipients)
        
        # Tự động gán content_template từ HTML file của template_key nếu chưa có
        if template_key and (not content_template or not content_template.strip()):
            from modules.email_template import EMAIL_TYPE_CONFIGS, normalize_email_type
            norm_k = normalize_email_type(template_key)
            cfg = EMAIL_TYPE_CONFIGS.get(norm_k)
            if cfg:
                content_template = EmailTemplateManager.get_template_content(cfg["html_file"])

        # 1. Khởi tạo hoặc lấy ID chiến dịch trong SQLite
        if existing_campaign_id:
            campaign_id = existing_campaign_id
            update_campaign_status(campaign_id, "running")
        else:
            campaign_id = create_campaign(
                name=campaign_name,
                subject=subject_template,
                total_recipients=total_recipients,
                is_test=is_test_mode,
                content=content_template,
                is_html=is_html,
                smtp_mode=self.sender.mode,
            )
            update_campaign_status(campaign_id, "running")

        # 2. Khởi tạo kết nối SMTP dùng chung để gửi danh sách (tối ưu hóa tốc độ)
        smtp_server = None
        try:
            smtp_server = smtplib.SMTP(self.sender.host, self.sender.port, timeout=60)
            if self.sender.is_mailhog:
                smtp_server.ehlo()
            else:
                smtp_server.ehlo()
                smtp_server.starttls()
                smtp_server.ehlo()
                clean_pwd = (self.sender.password or "").replace(" ", "")
                if self.sender.email and clean_pwd:
                    smtp_server.login(self.sender.email, clean_pwd)
        except Exception:
            # Nếu mở kết nối dùng chung thất bại, ta vẫn có thể để send_single_email tự thử từng lượt
            smtp_server = None

        success_count = 0
        failed_count = 0
        skipped_count = 0
        was_stopped = False
        early_stopped_msg = None  # Thông báo khi dừng sớm do lỗi liên tiếp

        # Bộ đếm lỗi kết nối/xác thực liên tiếp
        consec_conn_errors = 0
        last_conn_error_msg = ""

        try:
            for idx, rec in enumerate(eff_recipients):
                # Kiểm tra yêu cầu dừng từ giao diện người dùng
                if stop_check_callback and stop_check_callback():
                    was_stopped = True
                    break

                raw_email = rec.get(email_col, "")
                clean_email = str(raw_email).strip() if raw_email else ""
                
                # Xác định tên người nhận
                recipient_name = ""
                if name_col and name_col in rec:
                    recipient_name = str(rec[name_col]).strip()
                elif "name" in rec:
                    recipient_name = str(rec["name"]).strip()
                else:
                    recipient_name = clean_email.split("@")[0] if "@" in clean_email else "Quý khách"

                # 3. Chống gửi trùng lặp: Kiểm tra database xem đã gửi thành công trong chiến dịch này chưa
                if is_email_already_sent(campaign_id, clean_email):
                    skipped_count += 1
                    if progress_callback:
                        progress_callback(idx + 1, total_recipients, clean_email, "Bỏ qua (Đã gửi trước đó)")
                    continue

                # 4. Render tiêu đề và nội dung cá nhân hóa (cả HTML và Plain Text)
                try:
                    if template_key:
                        personalized_subject, personalized_content, personalized_text = render_final_email(
                            template_key=template_key,
                            row_data=rec,
                            subject_input=subject_template,
                            intro_text=intro_text,
                            additional_note=additional_note,
                            message_body=message_body,
                            sign_off=sign_off,
                        )
                    else:
                        personalized_subject = self.template_manager.render(subject_template, rec)
                        personalized_content = self.template_manager.render(content_template, rec)

                        personalized_text = None
                        if text_template:
                            try:
                                rec_text = recipients_text[idx] if (recipients_text and idx < len(recipients_text)) else rec
                                personalized_text = self.template_manager.render(text_template, rec_text)
                            except Exception:
                                personalized_text = re.sub(r"<[^>]+>", "", personalized_content)
                        elif is_html:
                            personalized_text = re.sub(r"<[^>]+>", "", personalized_content)
                except Exception as t_err:
                    error_friendly = f"Lỗi render template: {t_err}"
                    failed_count += 1
                    record_email_log(campaign_id, clean_email, recipient_name, "failed", error_friendly)
                    if progress_callback:
                        progress_callback(idx + 1, total_recipients, clean_email, f"Thất bại: {error_friendly}")
                    continue

                # 5. Gửi email (kèm cơ chế Retry cho lỗi tạm thời)
                max_retries = 3
                retry_backoff = DEFAULT_RETRY_BACKOFF
                attempts = 0
                sent_ok = False
                friendly_msg = ""
                tech_detail = ""

                while attempts <= max_retries:
                    attempts += 1
                    result = self.sender.send_single_email(
                        recipient_email=clean_email,
                        recipient_name=recipient_name,
                        subject=personalized_subject,
                        content=personalized_content,
                        is_html=is_html,
                        attachments=attachments,
                        is_test_mode=is_test_mode,
                        active_server=smtp_server,
                        content_text=personalized_text,
                    )
                    if len(result) == 3:
                        sent_ok, friendly_msg, tech_detail = result
                    else:
                        sent_ok, friendly_msg = result
                        tech_detail = friendly_msg

                    if sent_ok:
                        break

                    # Nếu lỗi tạm thời và chưa hết số lần retry -> kết nối lại và chờ
                    if attempts <= max_retries and is_transient_error(tech_detail):
                        # Kết nối lại SMTP server nếu đang dùng kết nối chung
                        if smtp_server is not None:
                            try:
                                smtp_server.quit()
                            except Exception:
                                pass
                            try:
                                smtp_server = self.sender.connect_smtp()
                            except Exception:
                                smtp_server = None

                        backoff_delay = retry_backoff[attempts - 1] if (attempts - 1) < len(retry_backoff) else retry_backoff[-1]
                        time.sleep(backoff_delay)
                    else:
                        # Lỗi vĩnh viễn hoặc đã hết số lần retry
                        break

                # 6. Ghi log SQLite ngay sau từng lần gửi
                if sent_ok:
                    success_count += 1
                    consec_conn_errors = 0  # Reset bộ đếm khi gửi thành công
                    record_email_log(campaign_id, clean_email, recipient_name, "success")
                    status_display = "Đã gửi"
                else:
                    failed_count += 1
                    # Ghi log số lần thử và chi tiết lỗi cuối cùng vào error_message
                    log_error_msg = f"[Thử {attempts} lần thất bại] {tech_detail or friendly_msg}"
                    record_email_log(campaign_id, clean_email, recipient_name, "failed", log_error_msg)
                    status_display = f"Thất bại: {friendly_msg}"

                    # Chỉ tính một lỗi liên tiếp sau khi đã hết tất cả số lần retry
                    if friendly_msg in _CONN_AUTH_FRIENDLY:
                        consec_conn_errors += 1
                        last_conn_error_msg = friendly_msg
                    else:
                        consec_conn_errors = 0

                # 7. Thông báo tiến trình về Streamlit UI
                if progress_callback:
                    progress_callback(idx + 1, total_recipients, clean_email, status_display)

                # Dừng sớm nếu quá nhiều lỗi kết nối/xác thực liên tiếp
                if consec_conn_errors >= _MAX_CONSEC_CONN_ERRORS:
                    was_stopped = True
                    early_stopped_msg = last_conn_error_msg
                    # Ghi nhận các người còn lại là failed để người dùng có thể gửi lại từ Lịch sử gửi
                    for rem_row in recipients[idx + 1:]:
                        rem_email = str(rem_row.get(email_col, "")).strip().lower()
                        rem_name = str(rem_row.get(name_col, "")).strip() if name_col else ""
                        if rem_email:
                            record_email_log(
                                campaign_id,
                                rem_email,
                                rem_name,
                                "failed",
                                f"Chưa gửi do dừng sớm: {last_conn_error_msg}",
                            )
                            failed_count += 1
                    break

                # 8. Nghỉ giữa các lần gửi để tránh Gmail throttling (chỉ nghỉ nếu không phải người cuối)
                if idx < total_recipients - 1 and delay_seconds > 0:
                    time.sleep(delay_seconds)

        finally:
            if smtp_server:
                try:
                    smtp_server.quit()
                except Exception:
                    pass

        # 9. Cập nhật trạng thái kết thúc của chiến dịch
        final_status = "stopped" if was_stopped else "completed"
        update_campaign_status(campaign_id, final_status, completed=True)

        return {
            "campaign_id": campaign_id,
            "status": final_status,
            "total": total_recipients,
            "success": success_count,
            "failed": failed_count,
            "skipped": skipped_count,
            "early_stopped_msg": early_stopped_msg,  # None nếu không dừng sớm do lỗi
        }
