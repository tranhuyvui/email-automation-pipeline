"""
Module recipient_filter.py: Bộ lọc người nhận linh hoạt đa điều kiện.
Áp dụng cho mọi cấu trúc dữ liệu Excel/CSV mà không bị cố định cột.
"""

import re
import calendar
from datetime import datetime, date
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd
from config.settings import now_local
from modules.email_validator import EmailValidator


def check_required_columns(df: pd.DataFrame, required_columns: List[str]) -> Tuple[bool, List[str]]:
    """
    Kiểm tra xem DataFrame có chứa đầy đủ các cột bắt buộc không.
    So khớp không phân biệt hoa thường và loại bỏ khoảng trắng.
    Trả về: (is_valid, missing_columns)
    """
    if df is None or df.empty:
        return False, list(required_columns)

    df_cols_lower = {str(c).strip().lower(): str(c).strip() for c in df.columns}
    missing = []
    for req in required_columns:
        if req.strip().lower() not in df_cols_lower:
            missing.append(req.strip())

    return len(missing) == 0, missing



def apply_single_condition(df: pd.DataFrame, column: str, operator: str, value: Any) -> pd.DataFrame:
    """
    Áp dụng một điều kiện lọc cụ thể lên DataFrame.
    Hỗ trợ xử lý số thực, số nguyên và chuỗi văn bản an toàn, kể cả khi cột có giá trị NaN.
    """
    if column not in df.columns:
        return df

    val_str = str(value).strip() if value is not None else ""

    # Kiểm tra xem giá trị lọc có thể chuyển đổi thành số không
    val_is_num = False
    target_num = 0.0
    try:
        target_num = float(val_str)
        val_is_num = True
    except (ValueError, TypeError):
        val_is_num = False

    if operator == "bằng (==)":
        if val_is_num:
            series_num = pd.to_numeric(df[column], errors="coerce")
            return df[series_num == target_num]
        return df[df[column].astype(str).str.strip().str.lower() == val_str.lower()]

    elif operator == "khác (!=)":
        if val_is_num:
            series_num = pd.to_numeric(df[column], errors="coerce")
            return df[series_num != target_num]
        return df[df[column].astype(str).str.strip().str.lower() != val_str.lower()]

    elif operator in [">", ">=", "<", "<="]:
        if val_is_num:
            series_num = pd.to_numeric(df[column], errors="coerce")
            if operator == ">":
                return df[series_num > target_num]
            elif operator == ">=":
                return df[series_num >= target_num]
            elif operator == "<":
                return df[series_num < target_num]
            elif operator == "<=":
                return df[series_num <= target_num]
        return df.iloc[0:0]

    elif operator == "chứa (contains)":
        return df[df[column].astype(str).str.contains(val_str, case=False, na=False)]

    elif operator == "không chứa (not contains)":
        return df[~df[column].astype(str).str.contains(val_str, case=False, na=False)]

    return df


def filter_recipients(
    df: pd.DataFrame,
    email_col: str,
    conditions: Optional[List[Dict[str, Any]]] = None,
    only_valid_emails: bool = True,
    remove_duplicates: bool = True,
) -> pd.DataFrame:
    """
    Lọc danh sách người nhận dựa trên nhiều tiêu chí:
    - Danh sách điều kiện lọc tuỳ biến (cột, toán tử, giá trị)
    - Lựa chọn chỉ lấy email hợp lệ
    - Lựa chọn loại bỏ email trùng lặp

    Trả về DataFrame kết quả sau khi lọc.
    """
    filtered_df = df.copy()

    # 1. Áp dụng các điều kiện lọc cột tùy chọn của người dùng (kết hợp logic AND)
    if conditions:
        for cond in conditions:
            col = cond.get("column")
            op = cond.get("operator")
            val = cond.get("value")
            if col and op and val is not None and str(val).strip() != "":
                filtered_df = apply_single_condition(filtered_df, col, op, val)

    # 2. Lọc theo định dạng email hợp lệ nếu được bật
    if only_valid_emails and email_col in filtered_df.columns:
        validator = EmailValidator()
        valid_mask = filtered_df[email_col].apply(lambda e: validator.is_valid_syntax(e))
        filtered_df = filtered_df[valid_mask]

    # 3. Loại bỏ email trùng lặp nếu được bật
    if remove_duplicates and email_col in filtered_df.columns:
        # Chuẩn hóa về chữ thường để loại trùng chính xác
        email_clean_series = filtered_df[email_col].astype(str).str.strip().str.lower()
        filtered_df = filtered_df.loc[~email_clean_series.duplicated(keep="first")]

    return filtered_df


def parse_day_month(val: Any) -> Optional[Tuple[int, int]]:
    """
    Trích xuất (ngày, tháng) từ nhiều định dạng ngày sinh khác nhau:
    - datetime / Timestamp / date
    - Chuỗi: '15/11/1998', '15-11-1998', '1998-11-15', '15/11', '15-11'
    Trả về: (day, month) hoặc None nếu không hợp lệ.
    """
    if val is None or pd.isna(val):
        return None

    # Nếu đã là datetime/date
    if isinstance(val, (datetime, date)):
        return val.day, val.month

    # Nếu là chuỗi
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "nat"):
        return None

    # Thử parse các mẫu định dạng phổ biến
    date_patterns = [
        "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%Y/%m/%d",
        "%d/%m", "%d-%m", "%m/%d/%Y", "%d.%m.%Y"
    ]
    for fmt in date_patterns:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.day, dt.month
        except ValueError:
            pass

    # Fallback regex cho chuỗi có dạng ngày/tháng
    match = re.search(r"(\d{1,2})[/\-\.](\d{1,2})", s)
    if match:
        try:
            d = int(match.group(1))
            m = int(match.group(2))
            if 1 <= d <= 31 and 1 <= m <= 12:
                return d, m
        except Exception:
            pass

    return None


def is_birthday_today(val: Any, target_dt: Optional[datetime] = None) -> bool:
    """
    Kiểm tra xem giá trị ngày sinh có trùng (ngày, tháng) với ngày chỉ định (mặc định hôm nay).
    Xử lý đặc biệt cho ngày 29/02:
    - Ở năm không nhuận, người có dob 29/02 được chúc vào ngày 28/02.
    - Ở năm nhuận, chúc đúng ngày 29/02 (vào ngày 28/02 năm nhuận chỉ chúc người sinh 28/02).
    - Vào ngày 01/03, không chúc người sinh 28/02 hay 29/02.
    """
    now_dt = target_dt or now_local()
    dm = parse_day_month(val)
    if not dm:
        return False

    b_day, b_month = dm

    # Trường hợp thông thường: trùng cả ngày và tháng
    if b_day == now_dt.day and b_month == now_dt.month:
        return True

    # Xử lý người sinh 29/02 ở năm không nhuận
    if b_day == 29 and b_month == 2:
        is_leap = calendar.isleap(now_dt.year)
        if not is_leap and now_dt.month == 2 and now_dt.day == 28:
            return True

    return False


def filter_birthdays_today(
    df: pd.DataFrame,
    dob_col: str = "dob",
    target_dt: Optional[datetime] = None
) -> pd.DataFrame:
    """
    Lọc danh sách người nhận chỉ giữ lại những ai có ngày sinh nhật hôm nay (hoặc target_dt).
    Nếu file không có cột ngày sinh, trả về DataFrame rỗng.
    """
    if df is None or df.empty:
        return pd.DataFrame()
    if dob_col not in df.columns:
        return df.iloc[0:0]

    now_dt = target_dt or now_local()
    mask = df[dob_col].apply(lambda x: is_birthday_today(x, now_dt))
    return df[mask].copy()
