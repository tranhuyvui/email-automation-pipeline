"""
Module settings.py: Quản lý cấu hình toàn diện cho ứng dụng tự động gửi email.
Áp dụng pathlib, python-dotenv, hàm đọc ghi file an toàn.
"""

from pathlib import Path
import os
from datetime import datetime
import zoneinfo
from dotenv import load_dotenv

# Cấu hình múi giờ tường minh (mặc định Asia/Ho_Chi_Minh, có thể ghi đè bằng env TIMEZONE)
DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"


def get_configured_timezone() -> zoneinfo.ZoneInfo:
    """Lấy ZoneInfo theo múi giờ được cấu hình, fallback về Asia/Ho_Chi_Minh nếu không hợp lệ."""
    tz_name = os.getenv("TIMEZONE", DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    try:
        return zoneinfo.ZoneInfo(tz_name)
    except Exception:
        return zoneinfo.ZoneInfo(DEFAULT_TIMEZONE)


def now_local() -> datetime:
    """
    Trả về datetime hiện tại theo múi giờ được cấu hình, sau đó bỏ tzinfo (naive datetime)
    để đảm bảo tương thích tuyệt đối với chuỗi ngày giờ đang lưu trong SQLite.
    """
    tz = get_configured_timezone()
    return datetime.now(tz).replace(tzinfo=None)

# Đường dẫn gốc của dự án (email_automation_pipeline)
BASE_DIR = Path(__file__).resolve().parent.parent

# Các thư mục con quan trọng
CONFIG_DIR = BASE_DIR / "config"
MODULES_DIR = BASE_DIR / "modules"
DATABASE_DIR = BASE_DIR / "database"
TEMPLATES_DIR = BASE_DIR / "templates"
UPLOADS_DIR = BASE_DIR / "uploads"
ATTACHMENTS_DIR = BASE_DIR / "attachments"
LOGS_DIR = BASE_DIR / "logs"

# Đường dẫn file dữ liệu và cấu hình
ENV_FILE = BASE_DIR / ".env"
DB_FILE = DATABASE_DIR / "email_history.db"

# Tự động tạo các thư mục cần thiết nếu chưa tồn tại
for folder in [DATABASE_DIR, TEMPLATES_DIR, UPLOADS_DIR, ATTACHMENTS_DIR, LOGS_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

# Tải cấu hình từ file .env nếu có
load_dotenv(dotenv_path=ENV_FILE)


def get_smtp_config() -> dict:
    """
    Lấy thông tin cấu hình SMTP từ biến môi trường.
    Hỗ trợ 2 chế độ tường minh: 'gmail' (mặc định) và 'mailhog'.
    Tuyệt đối không đoán chế độ từ host hoặc cổng; chỉ bật MailHog khi SMTP_MODE=mailhog.
    """
    # Nạp lại biến môi trường đề phòng trường hợp file .env được cập nhật trong runtime
    load_dotenv(dotenv_path=ENV_FILE, override=True)
    raw_mode = os.getenv("SMTP_MODE", "gmail").strip().lower()
    mode = "mailhog" if raw_mode == "mailhog" else "gmail"

    if mode == "mailhog":
        host = os.getenv("SMTP_HOST", "").strip() or "localhost"
        raw_port = os.getenv("SMTP_PORT", "").strip() or "1025"
        try:
            port = int(raw_port)
        except ValueError:
            port = 1025
        email = os.getenv("SMTP_EMAIL", "").strip() or "test@localhost"
        password = os.getenv("SMTP_PASSWORD", "").strip()
        test_email = os.getenv("TEST_EMAIL", "").strip()
    else:
        host = os.getenv("SMTP_HOST", "").strip() or "smtp.gmail.com"
        raw_port = os.getenv("SMTP_PORT", "").strip() or "587"
        try:
            port = int(raw_port)
        except ValueError:
            port = 587
        email = os.getenv("SMTP_EMAIL", "").strip()
        password = os.getenv("SMTP_PASSWORD", "").strip()
        test_email = os.getenv("TEST_EMAIL", "").strip()

    return {
        "mode": mode,
        "host": host,
        "port": port,
        "email": email,
        "password": password,
        "test_email": test_email,
    }
