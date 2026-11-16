"""
Module data_handler.py: Đọc, làm sạch, xử lý và xuất dữ liệu Excel/CSV.
Sử dụng Pandas và OpenPyXL.
"""

from io import BytesIO
from pathlib import Path
from typing import Tuple, Optional, List
import pandas as pd


def read_data_file(file_source, file_type: str) -> pd.DataFrame:
    """
    Đọc dữ liệu từ file Excel (.xlsx, .xls) hoặc file CSV.
    Hỗ trợ xử lý nhiều encoding và kiểm tra file rỗng.
    """
    clean_type = file_type.lower().strip(".")
    try:
        if clean_type in ["xlsx", "xls"]:
            # Đọc file Excel: dùng openpyxl cho .xlsx, xlrd cho .xls
            if clean_type == "xlsx":
                df = pd.read_excel(file_source, engine="openpyxl")
            else:
                try:
                    df = pd.read_excel(file_source, engine="xlrd")
                except ImportError:
                    raise ValueError("Để đọc file định dạng .xls cũ, vui lòng cài đặt thư viện 'xlrd' hoặc lưu file dưới định dạng .xlsx / .csv")
        elif clean_type == "csv":
            # Đọc file CSV, thử lần lượt utf-8-sig (hỗ trợ tiếng Việt có BOM), utf-8, và latin-1
            try:
                df = pd.read_csv(file_source, encoding="utf-8-sig")
            except UnicodeDecodeError:
                try:
                    df = pd.read_csv(file_source, encoding="utf-8")
                except UnicodeDecodeError:
                    df = pd.read_csv(file_source, encoding="latin-1")
        else:
            raise ValueError(f"Định dạng file '.{clean_type}' không được hỗ trợ. Vui lòng chọn .xlsx, .xls hoặc .csv")

        # Loại bỏ các dòng hoàn toàn rỗng ở cuối file nếu có
        df = df.dropna(how="all")

        # Kiểm tra file rỗng (không có dữ liệu hoặc không có dòng nào)
        if df.empty or len(df.columns) == 0:
            raise ValueError("File tải lên không có dữ liệu hoặc danh sách cột bị rỗng.")

        # Chuẩn hóa tên cột: loại bỏ khoảng trắng thừa ở đầu/cuối tên cột
        df.columns = [str(col).strip() for col in df.columns]

        return df

    except pd.errors.EmptyDataError:
        raise ValueError("File tải lên bị rỗng hoặc không có dữ liệu.")
    except Exception as exc:
        raise ValueError(f"Không thể đọc file: {str(exc)}")


ACADEMIC_COLUMN_KEYWORDS = {
    "email": ["email", "e-mail", "mail", "thu_dien_tu", "thư điện tử", "dia_chi_email"],
    "name": ["name", "hoten", "ho_ten", "ho_va_ten", "họ tên", "họ và tên", "tên", "fullname", "sinh_vien"],
    "student_id": ["student_id", "mssv", "ma_sv", "mã sv", "mã sinh viên", "masv", "id"],
    "class": ["class", "lop", "lớp", "ma_lop", "mã lớp"],
    "subject": ["subject", "mon", "mon_hoc", "môn", "môn học", "ten_mon", "tên môn", "học phần"],
    "score": ["score", "diem", "điểm", "diem_so", "điểm số", "diem_tk", "điểm tổng kết"],
    "status": ["status", "trang_thai", "trạng thái", "xep_loai", "xếp loại", "ket_qua", "kết quả"],
    "room": ["room", "phong", "phòng", "phong_hoc", "phòng học", "dia_diem", "địa điểm"],
    "schedule_time": ["schedule_time", "lich_hoc", "lịch học", "thoi_gian", "thời gian", "ca_hoc", "ca học", "thời gian học", "time", "date"],
    "teacher": ["teacher", "giang_vien", "giảng viên", "gv", "gvhd", "giao_vien", "giáo viên"],
    "department": ["department", "phong_ban", "phòng ban", "bo_phan", "bộ phận", "don_vi", "đơn vị"],
    "report_period": ["report_period", "ky_bao_cao", "kỳ báo cáo", "period", "ky", "kỳ", "thang", "tuần", "quý"],
    "kpi_progress": ["kpi_progress", "kpi", "tien_do", "tiến độ", "progress", "ti_le", "tỉ lệ hoàn thành", "hoàn thành"],
    "metrics": ["metrics", "chi_so", "chỉ số", "ket_qua", "kết quả", "so_lieu", "số liệu"],
    "invoice_id": ["invoice_id", "ma_hoa_don", "mã hóa đơn", "ma_hd", "so_hoa_don", "invoice", "ma_don_hang"],
    "service_name": ["service_name", "dich_vu", "dịch vụ", "khoan_phi", "khoản phí", "noi_dung", "nội dung", "service"],
    "amount": ["amount", "so_tien", "số tiền", "tong_tien", "tổng tiền", "phi", "học phí", "hoc_phi", "gia_tien"],
    "due_date": ["due_date", "han_thanh_toan", "hạn thanh toán", "deadline", "ngay_het_han", "ngày hết hạn", "han_chot"],
    "account_info": ["account_info", "stk", "so_tai_khoan", "số tài khoản", "ngan_hang", "ngân hàng", "phuong_thuc"],
    "dob": ["dob", "ngay_sinh", "ngày sinh", "birthdate", "birthday", "sinh_nhat", "ngaysinh", "ngày_sinh"],
}


def guess_column_mapping(columns: List[str]) -> Dict[str, Optional[str]]:
    """
    Tự động đoán cột tương ứng với các trường trong thông báo kết quả học tập.
    """
    mapping: Dict[str, Optional[str]] = {}
    used_cols = set()
    for field, kws in ACADEMIC_COLUMN_KEYWORDS.items():
        found = None
        # Ưu tiên so khớp chính xác tên trường
        for col in columns:
            col_norm = str(col).lower().replace(" ", "_").strip()
            if col_norm == field:
                found = col
                break
        # Nếu chưa tìm thấy, so khớp với danh sách từ khóa
        if not found:
            for col in columns:
                if col in used_cols:
                    continue
                col_norm = str(col).lower().replace(" ", "_").strip()
                for kw in kws:
                    kw_norm = str(kw).lower().replace(" ", "_").strip()
                    if kw_norm == col_norm or kw_norm in col_norm or col_norm in kw_norm:
                        found = col
                        break
                if found:
                    break
        mapping[field] = found
        if found:
            used_cols.add(found)
    return mapping


def apply_column_mapping(df: pd.DataFrame, mapping: Dict[str, Optional[str]]) -> pd.DataFrame:
    """
    Tạo DataFrame mới với các cột chuẩn hóa theo mapping:
    Nếu mapping['name'] = 'Họ và tên', thì mapped_df['name'] = df['Họ và tên'].
    """
    mapped_df = df.copy()
    for std_field, original_col in mapping.items():
        if original_col and original_col in df.columns:
            mapped_df[std_field] = df[original_col]
    return mapped_df


def detect_email_column(df: pd.DataFrame) -> Optional[str]:
    """
    Tự động nhận diện cột có khả năng chứa địa chỉ email nhất.
    Tìm kiếm các từ khóa thông dụng: email, mail, e-mail, thư điện tử.
    """
    candidate_keywords = ["email", "e-mail", "mail", "thu_dien_tu", "thư điện tử", "dia_chi_email"]
    for col in df.columns:
        col_lower = str(col).lower().replace(" ", "_")
        for kw in candidate_keywords:
            if kw in col_lower:
                return col
    # Nếu không tìm thấy theo tên, kiểm tra thử mẫu dữ liệu của các cột
    for col in df.columns:
        sample_vals = df[col].dropna().astype(str).head(5)
        for val in sample_vals:
            if "@" in val and "." in val:
                return col
    return None


def detect_name_column(df: pd.DataFrame) -> Optional[str]:
    """
    Tự động nhận diện cột chứa họ và tên người nhận.
    Tìm kiếm các từ khóa: name, hoten, ho_va_ten, ho_ten, tên, họ tên.
    """
    candidate_keywords = ["name", "hoten", "ho_ten", "ho_va_ten", "tên", "họ tên", "họ và tên", "fullname"]
    for col in df.columns:
        col_lower = str(col).lower().replace(" ", "_")
        for kw in candidate_keywords:
            if kw in col_lower:
                return col
    return None


def clean_dataframe(df: pd.DataFrame, email_col: Optional[str] = None) -> pd.DataFrame:
    """
    Làm sạch dữ liệu mà không làm thay đổi DataFrame gốc:
    - Điền giá trị rỗng thay thế cho NaN/None
    - Chuẩn hóa khoảng trắng đầu cuối cho chuỗi
    - Cắt khoảng trắng cho cột email nếu được chỉ định
    """
    cleaned = df.copy()

    # Chuẩn hóa các giá trị chuỗi và thay thế NaN
    for col in cleaned.columns:
        cleaned[col] = cleaned[col].apply(lambda x: "" if pd.isna(x) else str(x).strip() if isinstance(x, str) else x)

    if email_col and email_col in cleaned.columns:
        cleaned[email_col] = cleaned[email_col].astype(str).str.strip()

    return cleaned


def export_dataframe_to_bytes(df: pd.DataFrame, file_format: str = "xlsx") -> bytes:
    """
    Xuất DataFrame ra định dạng bytes (.xlsx hoặc .csv) để người dùng tải về qua Streamlit.
    """
    output = BytesIO()
    fmt = file_format.lower().strip(".")
    if fmt == "xlsx":
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Data")
    elif fmt == "csv":
        # Sử dụng encoding utf-8-sig để Excel mở ra không bị lỗi tiếng Việt
        csv_data = df.to_csv(index=False, encoding="utf-8-sig")
        output.write(csv_data.encode("utf-8-sig"))
    else:
        raise ValueError("Chỉ hỗ trợ xuất định dạng 'xlsx' hoặc 'csv'")

    output.seek(0)
    return output.getvalue()


def create_sample_datasets() -> Tuple[Path, Path]:
    """
    Tạo sẵn file dữ liệu mẫu sample_data.xlsx và sample_data.csv.
    Tình huống: Thông báo kết quả học tập cho sinh viên.
    Bao gồm 19 dòng:
    - 14 email hợp lệ (đuôi @yopmail.com)
    - 3 email lỗi (thiếu @, thiếu .com, để trống)
    - 2 email trùng
    - 1 dòng thiếu điểm và trạng thái (score và status để trống)
    """
    SAMPLE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    xlsx_path = SAMPLE_DATA_DIR / "sample_data.xlsx"
    csv_path = SAMPLE_DATA_DIR / "sample_data.csv"

    records = [
        # 1. Hợp lệ
        {"student_id": "SV001", "name": "Nguyễn Văn An", "email": "nguyenvanan.k23@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 9.5, "status": "Xuất sắc"},
        # 2. Hợp lệ
        {"student_id": "SV002", "name": "Trần Thị Bích", "email": "tranbich.k23@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 7.5, "status": "Khá"},
        # 3. Hợp lệ
        {"student_id": "SV003", "name": "Lê Hoàng Cường", "email": "lehoangcuong@yopmail.com", "class": "K23B", "subject": "Lập trình Python", "score": 8.0, "status": "Giỏi"},
        # 4. Lỗi: thiếu @
        {"student_id": "SV004", "name": "Phạm Minh Đức", "email": "minhduc.k23_yopmail.com", "class": "K23B", "subject": "Lập trình Python", "score": 4.0, "status": "Không đạt"},
        # 5. Hợp lệ
        {"student_id": "SV005", "name": "Hoàng Thị Em", "email": "hoangem.k23@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 4.5, "status": "Không đạt"},
        # 6. Lỗi: để trống email
        {"student_id": "SV006", "name": "Vũ Văn Giang", "email": None, "class": "K23C", "subject": "Lập trình Python", "score": 6.0, "status": "Trung bình"},
        # 7. Hợp lệ
        {"student_id": "SV007", "name": "Đặng Thu Hương", "email": "thuhuong.k23@yopmail.com", "class": "K23C", "subject": "Lập trình Python", "score": 8.8, "status": "Giỏi"},
        # 8. Hợp lệ
        {"student_id": "SV008", "name": "Bùi Quốc Khánh", "email": "khanhbq.k23@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 3.5, "status": "Không đạt"},
        # 9. Lỗi: thiếu .com
        {"student_id": "SV009", "name": "Đỗ Mỹ Linh", "email": "mylinh.k23@yopmail", "class": "K23B", "subject": "Lập trình Python", "score": 9.0, "status": "Xuất sắc"},
        # 10. Hợp lệ
        {"student_id": "SV010", "name": "Ngô Gia Nam", "email": "ngogianam@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 7.0, "status": "Khá"},
        # 11. Trùng email với SV001
        {"student_id": "SV011", "name": "Nguyễn Văn An (Trùng)", "email": "nguyenvanan.k23@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 9.5, "status": "Xuất sắc"},
        # 12. Hợp lệ
        {"student_id": "SV012", "name": "Dương Bảo Oanh", "email": "bao_oanh.k23@yopmail.com", "class": "K23C", "subject": "Lập trình Python", "score": 8.2, "status": "Giỏi"},
        # 13. Hợp lệ - thiếu score và status
        {"student_id": "SV013", "name": "Phan Hữu Phúc", "email": "phuchuu.k23@yopmail.com", "class": "K23B", "subject": "Lập trình Python", "score": None, "status": None},
        # 14. Hợp lệ
        {"student_id": "SV014", "name": "Lý Thanh Quỳnh", "email": "thanhquynh@yopmail.com", "class": "K23B", "subject": "Lập trình Python", "score": 6.8, "status": "Trung bình khá"},
        # 15. Hợp lệ
        {"student_id": "SV015", "name": "Tạ Trọng Sang", "email": "sang.tatrong@yopmail.com", "class": "K23C", "subject": "Lập trình Python", "score": 5.5, "status": "Trung bình"},
        # 16. Trùng email với SV010
        {"student_id": "SV016", "name": "Ngô Gia Nam (Học lại)", "email": "ngogianam@yopmail.com", "class": "K23B", "subject": "Lập trình Python", "score": 7.0, "status": "Khá"},
        # 17. Hợp lệ
        {"student_id": "SV017", "name": "Đoàn Uyên Trang", "email": "uyentrang.doan@yopmail.com", "class": "K23A", "subject": "Lập trình Python", "score": 9.2, "status": "Xuất sắc"},
        # 18. Hợp lệ
        {"student_id": "SV018", "name": "Mai Xuân Vĩnh", "email": "xuanvinh.mai@yopmail.com", "class": "K23C", "subject": "Lập trình Python", "score": 8.5, "status": "Giỏi"},
        # 19. Hợp lệ
        {"student_id": "SV019", "name": "Hà Trúc Yên", "email": "truyen.ha@yopmail.com", "class": "K23B", "subject": "Lập trình Python", "score": 7.8, "status": "Khá"},
    ]

    sample_df = pd.DataFrame(records)

    # Ghi file Excel
    sample_df.to_excel(xlsx_path, index=False, engine="openpyxl")

    # Ghi file CSV có BOM tiếng Việt
    sample_df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    return xlsx_path, csv_path


def create_sample_birthday_dataset() -> Tuple[Path, Path]:
    """
    Tạo sẵn file dữ liệu mẫu sample_birthday.xlsx và sample_birthday.csv.
    Tình huống: Chúc mừng sinh nhật nhân viên / học viên.
    Bao gồm các ngày sinh nhật:
    - 2 người có sinh nhật đúng ngày hôm nay (để tiện test tính năng lọc/gửi)
    - Các người khác có sinh nhật rải rác các tháng khác
    """
    SAMPLE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    xlsx_path = SAMPLE_DATA_DIR / "sample_birthday.xlsx"
    csv_path = SAMPLE_DATA_DIR / "sample_birthday.csv"

    from config.settings import now_local
    today = now_local()
    today_dd_mm = today.strftime("%d/%m")

    records = [
        {"name": "Nguyễn Văn An", "email": "nguyenvanan.k23@yopmail.com", "dob": f"{today_dd_mm}/1998", "department": "Phòng Kỹ thuật", "status": "Chính thức"},
        {"name": "Trần Thị Bích", "email": "tranbich.k23@yopmail.com", "dob": f"{today_dd_mm}/2000", "department": "Phòng Marketing", "status": "Chính thức"},
        {"name": "Lê Hoàng Cường", "email": "lehoangcuong@yopmail.com", "dob": "25/12/1995", "department": "Phòng Kinh doanh", "status": "Chính thức"},
        {"name": "Phạm Minh Đức", "email": "minhduc.k23@yopmail.com", "dob": "01/01/1997", "department": "Phòng Nhân sự", "status": "Thử việc"},
        {"name": "Hoàng Thị Em", "email": "hoangem.k23@yopmail.com", "dob": "10/05/1999", "department": "Phòng Kế toán", "status": "Chính thức"},
        {"name": "Đặng Thu Hương", "email": "thuhuong.k23@yopmail.com", "dob": "18/08/2001", "department": "Phòng Kỹ thuật", "status": "Chính thức"},
        {"name": "Bùi Quốc Khánh", "email": "khanhbq.k23@yopmail.com", "dob": "30/04/1996", "department": "Phòng Thiết kế", "status": "Chính thức"},
        {"name": "Đỗ Mỹ Linh", "email": "mylinh.k23@yopmail.com", "dob": "12/09/2002", "department": "Phòng Đào tạo", "status": "Chính thức"},
    ]

    sample_df = pd.DataFrame(records)
    sample_df.to_excel(xlsx_path, index=False, engine="openpyxl")
    sample_df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    return xlsx_path, csv_path
