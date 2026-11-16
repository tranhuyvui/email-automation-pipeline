"""
Module attachment.py: Quản lý file đính kèm email và tạo đối tượng MIME an toàn.
Hỗ trợ kiểm tra kích thước, định dạng và đọc nhiều file đính kèm.
"""

from pathlib import Path
from email.mime.base import MIMEBase
from email import encoders
import mimetypes
from typing import List, Dict, Any, Optional, Tuple
from config.settings import ATTACHMENTS_DIR

# Danh sách phần mở rộng được phép đính kèm
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".xls", ".csv", ".png", ".jpg", ".jpeg", ".txt"}
# Giới hạn kích thước tối đa cho mỗi file: 15MB, tổng file: 25MB (chuẩn an toàn của Gmail)
MAX_FILE_SIZE_MB = 15
MAX_TOTAL_SIZE_MB = 25


def format_file_size(size_bytes: int) -> str:
    """
    Chuyển đổi kích thước byte thành chuỗi hiển thị dễ đọc (B, KB, MB).
    """
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.2f} MB"


def validate_attachment(file_name: str, file_size: int) -> Tuple[bool, str]:
    """
    Kiểm tra tính hợp lệ của file đính kèm về phần mở rộng và kích thước.
    """
    ext = Path(file_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"Định dạng file '{ext}' không được hỗ trợ. Chỉ chấp nhận: {', '.join(ALLOWED_EXTENSIONS)}"

    if file_size <= 0:
        return False, f"File '{file_name}' bị rỗng (0 bytes). Vui lòng chọn tệp có nội dung."

    if file_size > MAX_FILE_SIZE_MB * 1024 * 1024:
        return False, f"Dung lượng file '{file_name}' vượt quá giới hạn cho phép ({MAX_FILE_SIZE_MB}MB)."

    return True, "Hợp lệ"


def save_uploaded_attachment(uploaded_file) -> Optional[Dict[str, Any]]:
    """
    Lưu file upload từ Streamlit vào thư mục attachments/ và trả về thông tin metadata.
    """
    ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
    file_name = uploaded_file.name
    file_bytes = uploaded_file.getvalue()
    file_size = len(file_bytes)

    is_valid, msg = validate_attachment(file_name, file_size)
    if not is_valid:
        raise ValueError(msg)

    dest_path = ATTACHMENTS_DIR / file_name
    with open(dest_path, "wb") as f:
        f.write(file_bytes)

    return {
        "name": file_name,
        "path": str(dest_path),
        "size": file_size,
        "formatted_size": format_file_size(file_size),
    }


def create_mime_attachment(file_path: str) -> MIMEBase:
    """
    Đọc file từ đường dẫn và đóng gói thành MIMEBase part với Base64 encoding.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy file đính kèm: {file_path}")

    # Đoán MIME type
    ctype, encoding = mimetypes.guess_type(str(path))
    if ctype is None or encoding is not None:
        ctype = "application/octet-stream"

    maintype, subtype = ctype.split("/", 1)

    with open(path, "rb") as f:
        part = MIMEBase(maintype, subtype)
        part.set_payload(f.read())

    # Mã hóa nội dung bằng base64
    encoders.encode_base64(part)

    # Đặt tên file vào cả Content-Type (name=) và Content-Disposition (filename=)
    # để hiển thị rõ tên file trên cả giao diện MailHog lẫn các email client chuẩn (Gmail, Outlook)
    filename = path.name
    part.set_param("name", filename)
    part.add_header(
        "Content-Disposition",
        "attachment",
        filename=filename
    )

    return part
