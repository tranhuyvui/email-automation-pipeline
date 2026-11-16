"""
Module email_sender.py: Quản lý kết nối SMTP Gmail, kiểm tra xác thực, gửi email cá nhân hóa.
Xử lý nghiêm ngặt chế độ Test Mode và Live Mode, đính kèm file và bắt lỗi chi tiết.
"""

import smtplib
import socket
import re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.header import Header
from typing import Tuple, Optional, List, Dict, Any
from pathlib import Path

from config.settings import get_smtp_config
from modules.attachment import create_mime_attachment


def _friendly_send_error(exc: Exception, recipient_email: str = "", is_mailhog: bool = False) -> Tuple[str, str]:
    """
    Chuyển exception kỹ thuật thành (thông báo thân thiện, chi tiết kỹ thuật).
    Thông báo thân thiện dùng cho UI; chi tiết kỹ thuật lưu vào DB.
    """
    tech_detail = f"{type(exc).__name__}: {exc}"
    if is_mailhog:
        if isinstance(exc, (smtplib.SMTPConnectError, ConnectionRefusedError, OSError, socket.timeout, smtplib.SMTPServerDisconnected)):
            return "Không kết nối được MailHog. Hãy chạy MailHog trước, sửa xong hãy thử lại.", tech_detail
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "Sai email hoặc Mật khẩu ứng dụng. Kiểm tra lại SMTP_EMAIL và SMTP_PASSWORD trong file .env. Sửa xong hãy khởi động lại ứng dụng.", tech_detail
    if isinstance(exc, (smtplib.SMTPConnectError, ConnectionRefusedError, OSError)):
        return "Không kết nối được máy chủ Gmail. Kiểm tra mạng hoặc cấu hình trong file .env. Sửa xong hãy khởi động lại ứng dụng.", tech_detail
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        email_hint = f" ({recipient_email})" if recipient_email else ""
        return f"Địa chỉ email{email_hint} không nhận được thư.", tech_detail
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "Không kết nối được máy chủ Gmail. Kiểm tra mạng hoặc cấu hình trong file .env. Sửa xong hãy khởi động lại ứng dụng.", tech_detail
    if isinstance(exc, socket.timeout):
        return "Máy chủ phản hồi quá lâu. Thử lại sau.", tech_detail
    if isinstance(exc, socket.gaierror):
        return "Không kết nối được máy chủ Gmail. Kiểm tra mạng hoặc cấu hình trong file .env. Sửa xong hãy khởi động lại ứng dụng.", tech_detail
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return "Không kết nối được máy chủ Gmail. Kiểm tra mạng hoặc cấu hình trong file .env. Sửa xong hãy khởi động lại ứng dụng.", tech_detail
    return "Gửi không thành công. Thử lại sau.", tech_detail


class EmailSender:
    """
    Lớp điều phối kết nối SMTP (Gmail hoặc MailHog) và phát thư điện tử.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        cfg = config or get_smtp_config()
        self.mode = cfg.get("mode", "gmail")
        self.host = cfg.get("host", "smtp.gmail.com")
        self.port = int(cfg.get("port", 587))
        self.email = cfg.get("email", "")
        self.password = cfg.get("password", "")
        self.test_email = cfg.get("test_email", "")

    def connect_smtp(self) -> smtplib.SMTP:
        """Tạo kết nối SMTP mới và thực hiện xác thực."""
        server = smtplib.SMTP(self.host, self.port, timeout=60)
        if self.is_mailhog:
            server.ehlo()
        else:
            server.ehlo()
            server.starttls()
            server.ehlo()
            clean_pwd = (self.password or "").replace(" ", "")
            if self.email and clean_pwd:
                server.login(self.email, clean_pwd)
        return server

    @property
    def is_mailhog(self) -> bool:
        return self.mode == "mailhog"

    def validate_sender_config(self, is_test_mode: bool = False) -> Tuple[bool, str]:
        """
        Kiểm tra tính sẵn sàng của cấu hình người gửi.
        """
        if self.is_mailhog:
            if not self.email:
                self.email = "test@localhost"
        else:
            if not self.email or "@" not in self.email or not self.password:
                return False, "Chưa cấu hình tài khoản Gmail. Mở file .env và điền SMTP_EMAIL, SMTP_PASSWORD. Sửa xong hãy khởi động lại ứng dụng."

        if is_test_mode and (not self.test_email or "@" not in self.test_email):
            return False, "Chưa có email nhận thử. Điền TEST_EMAIL trong file .env. Sửa xong hãy khởi động lại ứng dụng."

        return True, "Cấu hình hợp lệ"

    def test_connection(self) -> Tuple[bool, str]:
        """
        Kiểm tra kết nối tới máy chủ SMTP (Gmail hoặc MailHog).
        Không gửi bất kỳ email nào trong bước này.
        """
        is_ready, msg = self.validate_sender_config()
        if not is_ready:
            return False, msg

        server = None
        try:
            # 1. Kết nối tới server
            server = smtplib.SMTP(self.host, self.port, timeout=12)
            if self.is_mailhog:
                server.ehlo()
                server.noop()
                return True, f"Kết nối tới MailHog ({self.host}:{self.port}) thành công!"
            else:
                server.ehlo()
                server.starttls()
                server.ehlo()

                # Đăng nhập với Gmail App Password
                clean_pwd = (self.password or "").replace(" ", "")
                server.login(self.email, clean_pwd)
                return True, f"Kết nối tới máy chủ SMTP ({self.host}:{self.port}) thành công!"

        except smtplib.SMTPAuthenticationError:
            return False, "Sai email hoặc Mật khẩu ứng dụng. Kiểm tra lại SMTP_EMAIL và SMTP_PASSWORD trong file .env. Sửa xong hãy khởi động lại ứng dụng."
        except Exception as exc:
            if self.is_mailhog:
                return False, "Không kết nối được MailHog. Hãy chạy MailHog trước, sửa xong hãy thử lại."
            return False, "Không kết nối được máy chủ Gmail. Kiểm tra mạng hoặc cấu hình trong file .env. Sửa xong hãy khởi động lại ứng dụng."
        finally:
            if server:
                try:
                    server.quit()
                except Exception:
                    pass

    def build_message(
        self,
        recipient_email: str,
        recipient_name: str,
        subject: str,
        content: str,
        is_html: bool = True,
        attachments: Optional[List[str]] = None,
        is_test_mode: bool = False,
        content_text: Optional[str] = None,
    ) -> Tuple[MIMEMultipart, str]:
        """
        Đóng gói MIME email hoàn chỉnh.
        - Xử lý Test Mode: Nếu is_test_mode=True, đích đến thực tế là self.test_email,
          tiêu đề có tiền tố [TEST], nội dung được bổ sung banner giải thích.
        Trả về: (MIMEMultipart, actual_recipient_email)
        """
        # Xác định văn bản plain text cơ bản
        if content_text is not None:
            raw_text = content_text
        elif is_html:
            # Fallback: loại bỏ các thẻ HTML để tạo văn bản thuần sạch
            raw_text = re.sub(r"<[^>]+>", "", content)
        else:
            raw_text = content

        # Xác định địa chỉ nhận thực tế và tiêu đề
        if is_test_mode:
            actual_recipient = self.test_email.strip()
            final_subject = f"[TEST] {subject}"
        else:
            actual_recipient = recipient_email.strip()
            final_subject = subject

        html_body = content if is_html else f"<pre>{content}</pre>"
        text_body = raw_text

        # Tạo MIME container 'mixed' (hỗ trợ cả nội dung phong phú và đính kèm)
        msg = MIMEMultipart("mixed")
        msg["From"] = f"Hệ thống Thông báo Học vụ <{self.email}>"
        msg["To"] = actual_recipient
        msg["Subject"] = final_subject

        # Tạo container 'alternative' chứa cả bản text và bản html
        alt_container = MIMEMultipart("alternative")
        alt_container.attach(MIMEText(text_body, "plain", "utf-8"))
        alt_container.attach(MIMEText(html_body, "html", "utf-8"))
        msg.attach(alt_container)

        # Đính kèm file nếu có
        if attachments:
            for file_path in attachments:
                if file_path and Path(file_path).exists():
                    mime_part = create_mime_attachment(file_path)
                    msg.attach(mime_part)

        return msg, actual_recipient

    def send_single_email(
        self,
        recipient_email: str,
        recipient_name: str,
        subject: str,
        content: str,
        is_html: bool = True,
        attachments: Optional[List[str]] = None,
        is_test_mode: bool = False,
        active_server: Optional[smtplib.SMTP] = None,
        content_text: Optional[str] = None,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Gửi một email đơn lẻ.
        Nếu truyền active_server thì tái sử dụng kết nối SMTP để tối ưu tốc độ.
        Nếu không thì tự tạo kết nối và đóng sau khi gửi.
        Trả về: (Thành công: bool, Thông báo thân thiện: Optional[str], Chi tiết kỹ thuật: Optional[str])
        Khi thành công: (True, None, None)
        Khi thất bại:  (False, "Câu thân thiện", "Chi tiết kỹ thuật cho DB")
        """
        try:
            is_ready, err_msg = self.validate_sender_config(is_test_mode=is_test_mode)
            if not is_ready:
                return False, err_msg, f"SenderConfigError: {err_msg}"

            msg, actual_to = self.build_message(
                recipient_email=recipient_email,
                recipient_name=recipient_name,
                subject=subject,
                content=content,
                is_html=is_html,
                attachments=attachments,
                is_test_mode=is_test_mode,
                content_text=content_text,
            )

            local_server = None
            server = active_server

            if server is None:
                server = self.connect_smtp()
                local_server = server

            # Thực hiện gửi
            server.send_message(msg)

            if local_server:
                local_server.quit()

            return True, None, None

        except smtplib.SMTPAuthenticationError as exc:
            friendly, tech = _friendly_send_error(exc, recipient_email, is_mailhog=self.is_mailhog)
            return False, friendly, tech
        except smtplib.SMTPRecipientsRefused as exc:
            friendly, tech = _friendly_send_error(exc, recipient_email, is_mailhog=self.is_mailhog)
            return False, friendly, tech
        except smtplib.SMTPSenderRefused as exc:
            friendly, tech = _friendly_send_error(exc, is_mailhog=self.is_mailhog)
            return False, friendly, tech
        except smtplib.SMTPDataError as exc:
            friendly, tech = _friendly_send_error(exc, is_mailhog=self.is_mailhog)
            return False, friendly, tech
        except socket.timeout as exc:
            friendly, tech = _friendly_send_error(exc, is_mailhog=self.is_mailhog)
            return False, friendly, tech
        except Exception as exc:
            friendly, tech = _friendly_send_error(exc, recipient_email, is_mailhog=self.is_mailhog)
            return False, friendly, tech
