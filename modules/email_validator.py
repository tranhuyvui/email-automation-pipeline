"""
Module email_validator.py: Kiểm tra tính hợp lệ và phân loại dữ liệu email bằng Regex.
Áp dụng OOP (Class EmailValidator), xử lý ngoại lệ và xuất báo cáo lỗi chi tiết.
"""

import re
from typing import Dict, List, Any, Optional
import pandas as pd


class EmailValidator:
    """
    Lớp chuyên trách kiểm tra định dạng email và phát hiện trùng lặp.
    """

    # Biểu thức chính quy Regex kiểm tra cấu trúc email chuẩn:
    # - Phần tên: chữ cái, chữ số, dấu chấm, gạch dưới, dấu cộng, gạch nối
    # - Ký tự @
    # - Phần domain: chữ cái, chữ số, dấu gạch nối
    # - Dấu chấm và tên miền cấp cao nhất (tối thiểu 2 ký tự)
    EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")

    def __init__(self, email_regex: Optional[str] = None):
        if email_regex:
            self.regex = re.compile(email_regex)
        else:
            self.regex = self.EMAIL_REGEX

    def is_valid_syntax(self, email: Any) -> bool:
        """
        Kiểm tra cú pháp của một địa chỉ email đơn lẻ.
        Trả về True nếu đúng định dạng regex, ngược lại False.
        """
        if email is None or pd.isna(email):
            return False
        if not isinstance(email, str):
            email = str(email)
        clean = email.strip()
        if not clean:
            return False
        return bool(self.regex.match(clean))

    def validate_dataset(self, df: pd.DataFrame, email_col: str) -> Dict[str, Any]:
        """
        Phân tích toàn bộ cột email trong DataFrame và phân loại thành:
        1. Email hợp lệ (Valid)
        2. Email lỗi cú pháp/trống (Invalid)
        3. Email bị trùng lặp (Duplicate)

        Trả về từ điển chứa:
        - 'valid_df': DataFrame các dòng hợp lệ duy nhất
        - 'invalid_df': DataFrame các dòng bị lỗi cú pháp/rỗng
        - 'duplicate_df': DataFrame các dòng bị trùng lặp
        - 'error_report_df': DataFrame báo cáo chi tiết các lỗi kèm nguyên nhân
        - 'stats': Tổng hợp số liệu thống kê
        """
        if email_col not in df.columns:
            raise KeyError(f"Không tìm thấy cột '{email_col}' trong dữ liệu.")

        total_rows = len(df)
        seen_emails = set()
        
        valid_indices = []
        invalid_records = []
        duplicate_records = []

        for idx, row in df.iterrows():
            raw_val = row[email_col]
            
            # Trường hợp 1: Giá trị rỗng hoặc NaN
            if pd.isna(raw_val) or raw_val is None:
                invalid_records.append({
                    "Dòng số": idx + 1,
                    "Giá trị email": "[TRỐNG]",
                    "Lý do lỗi": "Địa chỉ email bị bỏ trống hoặc không có giá trị",
                    "Dữ liệu gốc": row.to_dict()
                })
                continue

            # Chuẩn hóa về chuỗi và cắt khoảng trắng thừa
            val_str = str(raw_val).strip()

            # Trường hợp 2: Chuỗi rỗng sau khi trim
            if not val_str:
                invalid_records.append({
                    "Dòng số": idx + 1,
                    "Giá trị email": "[KHOẢNG TRẮNG]",
                    "Lý do lỗi": "Địa chỉ email chỉ chứa khoảng trắng",
                    "Dữ liệu gốc": row.to_dict()
                })
                continue

            # Trường hợp 3: Sai định dạng Regex
            if not self.regex.match(val_str):
                # Chuẩn đoán thêm lý do cụ thể
                if "@" not in val_str:
                    reason = "Thiếu ký tự '@'"
                elif "." not in val_str.split("@")[-1]:
                    reason = "Phần tên miền thiếu dấu chấm '.' hoặc sai cấu trúc tên miền"
                else:
                    reason = "Định dạng email không hợp lệ theo chuẩn RFC"

                invalid_records.append({
                    "Dòng số": idx + 1,
                    "Giá trị email": val_str,
                    "Lý do lỗi": reason,
                    "Dữ liệu gốc": row.to_dict()
                })
                continue

            # Trường hợp 4: Email hợp lệ nhưng bị TRÙNG LẶP với người trước
            email_lower = val_str.lower()
            if email_lower in seen_emails:
                duplicate_records.append({
                    "Dòng số": idx + 1,
                    "Giá trị email": val_str,
                    "Lý do lỗi": "Email trùng lặp với bản ghi đã xuất hiện trước đó",
                    "Dữ liệu gốc": row.to_dict()
                })
                continue

            # Thỏa mãn tất cả điều kiện: HỢP LỆ VÀ DUY NHẤT
            seen_emails.add(email_lower)
            valid_indices.append(idx)

        # Trích xuất các DataFrame con
        valid_df = df.loc[valid_indices].copy()
        
        # Đưa các bản ghi lỗi thành DataFrame
        all_errors = invalid_records + duplicate_records
        if all_errors:
            error_report_df = pd.DataFrame([{
                "Dòng": e["Dòng số"],
                "Email": e["Giá trị email"],
                "Lý do": e["Lý do lỗi"]
            } for e in all_errors])
        else:
            error_report_df = pd.DataFrame(columns=["Dòng", "Email", "Lý do"])

        invalid_df = pd.DataFrame([e["Dữ liệu gốc"] for e in invalid_records]) if invalid_records else pd.DataFrame(columns=df.columns)
        duplicate_df = pd.DataFrame([e["Dữ liệu gốc"] for e in duplicate_records]) if duplicate_records else pd.DataFrame(columns=df.columns)

        stats = {
            "total": total_rows,
            "valid_count": len(valid_df),
            "invalid_count": len(invalid_records),
            "duplicate_count": len(duplicate_records),
            "valid_rate": round(len(valid_df) / total_rows * 100, 1) if total_rows > 0 else 0.0
        }

        return {
            "valid_df": valid_df,
            "invalid_df": invalid_df,
            "duplicate_df": duplicate_df,
            "error_report_df": error_report_df,
            "stats": stats
        }
