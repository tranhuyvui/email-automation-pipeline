"""
Module email_template.py: Quản lý và render email cá nhân hóa bằng Jinja2.
Kiểm tra biến thiếu, biến không tồn tại trong tập dữ liệu và cung cấp mẫu sẵn.
"""

import re
import html
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional
import pandas as pd
from jinja2 import Environment, BaseLoader, StrictUndefined, UndefinedError
from config.settings import TEMPLATES_DIR


EMAIL_TYPE_CONFIGS = {
    "grade": {
        "key": "grade",
        "title": "Gửi điểm",
        "campaign_prefix": "Thông báo điểm",
        "html_file": "academic_result.html",
        "txt_file": "academic_result.txt",
        "default_subject": "Thông báo kết quả học tập",
        "subject_caption": "Thư tự điền tên, môn, điểm của từng người.",
        "default_intro": "Xin chào [Tên],\n\nBộ môn thông báo kết quả đánh giá quá trình học tập của bạn cho học phần môn học như sau:",
        "has_intro": True,
        "recipient_role": "sinh viên",
        "display_columns": ["name", "email", "class", "subject", "score"],
        "missing_fields": [("score", "điểm"), ("subject", "môn học"), ("class", "lớp"), ("student_id", "mã sinh viên")],
        "initial_caption": "Chọn file Excel (.xlsx, .xls) hoặc CSV để nạp danh sách gửi điểm.",
        "uploader_label": "Tải file Excel hoặc CSV danh sách sinh viên:",
        "recipient_singular": "sinh viên",
    },
    "ny": {
        "key": "ny",
        "title": "Gửi chúc mừng năm mới",
        "campaign_prefix": "Chúc mừng năm mới -",
        "html_file": "new_year.html",
        "txt_file": "new_year.txt",
        "default_subject": "Chúc mừng năm mới, [Tên]",
        "subject_caption": "Thư tự điền tên người nhận (nếu có, không có tên sẽ chào chung 'bạn').",
        "default_intro": "Nhân dịp năm mới, xin gửi đến [Tên] cùng gia đình những lời chúc tốt đẹp và chân thành nhất!\n\n✨ Sức khỏe dồi dào, an khang thịnh vượng.\n🌟 Vạn sự như ý, công việc hanh thông, gặt hái nhiều thành công mới.\n🎉 Mỗi ngày đều tràn ngập niềm vui, tiếng cười và hạnh phúc.\n\nCảm ơn bạn đã luôn đồng hành và gắn bó trong suốt thời gian qua.",
        "has_intro": True,
        "recipient_role": "người nhận",
        "display_columns": ["name", "email"],
        "missing_fields": [],
        "initial_caption": "Chọn file Excel (.xlsx, .xls) hoặc CSV để nạp danh sách gửi chúc mừng năm mới.",
        "uploader_label": "Tải file Excel hoặc CSV danh sách người nhận:",
        "recipient_singular": "người nhận",
    },
    "schedule": {
        "key": "schedule",
        "title": "Thông báo lịch học",
        "campaign_prefix": "Thông báo lịch học",
        "html_file": "schedule_notice.html",
        "txt_file": "schedule_notice.txt",
        "default_subject": "Thông báo lịch học",
        "subject_caption": "Thư tự điền tên sinh viên, môn học, thời gian, phòng học và giảng viên.",
        "default_intro": "Kính gửi: [Tên],\n\nNhà trường xin gửi tới bạn thông tin chi tiết về lịch học của học phần/môn học như sau:",
        "has_intro": True,
        "recipient_role": "sinh viên",
        "display_columns": ["name", "email", "class", "subject", "schedule_time", "room", "teacher"],
        "missing_fields": [("subject", "môn học"), ("schedule_time", "thời gian học"), ("room", "phòng học"), ("class", "lớp")],
        "initial_caption": "Chọn file Excel (.xlsx, .xls) hoặc CSV để nạp danh sách gửi thông báo lịch học.",
        "uploader_label": "Tải file Excel hoặc CSV danh sách sinh viên & lịch học:",
        "recipient_singular": "sinh viên",
    },
    "report": {
        "key": "report",
        "title": "Gửi báo cáo định kỳ",
        "campaign_prefix": "Báo cáo định kỳ",
        "html_file": "periodic_report.html",
        "txt_file": "periodic_report.txt",
        "default_subject": "Báo cáo công việc định kỳ",
        "subject_caption": "Thư tự điền tên người nhận, kỳ báo cáo, phòng ban và tiến độ KPI.",
        "default_intro": "Kính gửi: [Tên],\n\nHệ thống xin gửi tới Anh/Chị thông tin tổng hợp tình hình hoạt động và báo cáo định kỳ chi tiết như sau:",
        "has_intro": True,
        "recipient_role": "người nhận",
        "display_columns": ["name", "email", "department", "report_period", "kpi_progress", "metrics", "status"],
        "missing_fields": [("report_period", "kỳ báo cáo"), ("kpi_progress", "tiến độ KPI")],
        "initial_caption": "Chọn file Excel (.xlsx, .xls) hoặc CSV để nạp danh sách gửi báo cáo định kỳ.",
        "uploader_label": "Tải file Excel hoặc CSV danh sách nhân sự / phòng ban & số liệu báo cáo:",
        "recipient_singular": "người nhận",
    },
    "payment": {
        "key": "payment",
        "title": "Nhắc hạn thanh toán",
        "campaign_prefix": "Nhắc hạn thanh toán",
        "html_file": "payment_reminder.html",
        "txt_file": "payment_reminder.txt",
        "default_subject": "Thông báo hạn thanh toán",
        "subject_caption": "Thư tự điền tên khách hàng, số tiền, hạn chót và thông tin thanh toán.",
        "default_intro": "",
        "has_intro": False,
        "recipient_role": "khách hàng",
        "display_columns": ["name", "email", "invoice_id", "service_name", "amount", "due_date", "account_info", "status"],
        "missing_fields": [("amount", "số tiền"), ("due_date", "hạn thanh toán")],
        "initial_caption": "Chọn file Excel (.xlsx, .xls) hoặc CSV để nạp danh sách nhắc hạn thanh toán.",
        "uploader_label": "Tải file Excel hoặc CSV danh sách khách hàng & khoản thanh toán:",
        "recipient_singular": "khách hàng",
    },
    "birthday": {
        "key": "birthday",
        "title": "Gửi chúc mừng sinh nhật",
        "campaign_prefix": "Chúc mừng sinh nhật -",
        "html_file": "birthday.html",
        "txt_file": "birthday.txt",
        "default_subject": "Chúc mừng sinh nhật, [Tên]! 🎂🎉",
        "subject_caption": "Thư tự điền tên người nhận (hỗ trợ [Tên]).",
        "default_intro": "Nhân ngày sinh nhật của [Tên], chúc bạn thêm một tuổi mới thật nhiều niềm vui, sức khỏe dồi dào, hạnh phúc và gặt hái được nhiều thành công mới trong cuộc sống và công việc!",
        "has_intro": True,
        "recipient_role": "người nhận",
        "display_columns": ["name", "email", "dob", "department", "status"],
        "missing_fields": [("dob", "ngày sinh")],
        "initial_caption": "Chọn file Excel (.xlsx, .xls) hoặc CSV để nạp danh sách chúc mừng sinh nhật.",
        "uploader_label": "Tải file Excel hoặc CSV danh sách người nhận & ngày sinh:",
        "recipient_singular": "người nhận",
    },
    "notice": {
        "key": "notice",
        "title": "Gửi thông báo chung",
        "campaign_prefix": "Thông báo -",
        "html_file": "general_notice.html",
        "txt_file": "general_notice.txt",
        "default_subject": "Thông báo quan trọng gửi [Tên]",
        "subject_caption": "Thư tự điền tên người nhận (nếu có) hoặc để chung chung.",
        "default_intro": "Kính gửi [Tên],\n\nBan Quản trị xin thông báo tới bạn thông tin như sau:",
        "has_intro": True,
        "has_message_body": True,
        "default_message_body": "Nội dung thông báo (ví dụ: thông báo lịch nghỉ Tết, lịch nghỉ lễ, kế hoạch làm việc, bảo trì hệ thống...).",
        "has_sign_off": True,
        "default_sign_off": "Trân trọng thông báo,\nBan Quản Trị",
        "recipient_role": "người nhận",
        "display_columns": ["name", "email"],
        "missing_fields": [],
        "initial_caption": "Chọn file Excel (.xlsx, .xls) hoặc CSV để nạp danh sách người nhận thông báo.",
        "uploader_label": "Tải file Excel hoặc CSV danh sách email người nhận:",
        "recipient_singular": "người nhận",
    },
}


def normalize_email_type(key: str) -> str:
    """Chuẩn hóa key loại email về một trong các key chuẩn: grade, ny, schedule, report, payment, birthday, notice."""
    k = (key or "").strip().lower()
    if any(sub in k for sub in ["notice", "thong_bao", "thông báo", "announcement"]):
        return "notice"
    if any(sub in k for sub in ["sinh_nhat", "sinh nhật", "birthday"]):
        return "birthday"
    if any(sub in k for sub in ["grade", "diem", "điểm", "học tập", "academic_result"]):
        return "grade"
    if any(sub in k for sub in ["ny", "nam_moi", "năm mới", "new_year"]):
        return "ny"
    if any(sub in k for sub in ["schedule", "lich_hoc", "lịch học", "schedule_notice"]):
        return "schedule"
    if any(sub in k for sub in ["report", "bao_cao", "báo cáo", "periodic_report"]):
        return "report"
    if any(sub in k for sub in ["payment", "thanh_toan", "thanh toán", "payment_reminder"]):
        return "payment"
    return "notice" if "thong" in k else "grade"


def replace_name_placeholders(text: str, name_val: str, fallback_val: str = "bạn") -> str:
    """Thay thế các placeholder [Tên], [tên], {tên}, {name} bằng tên người nhận an toàn."""
    if not text:
        return ""
    eff_name = name_val.strip() if name_val and str(name_val).strip() else fallback_val
    res = text
    for ph in ["[Tên]", "[tên]", "[TEN]", "[name]", "[Name]", "{tên}", "{name}"]:
        res = res.replace(ph, eff_name)
    return res


def render_final_email(
    template_key: str,
    row_data: Dict[str, Any],
    subject_input: Optional[str] = None,
    intro_text: Optional[str] = None,
    additional_note: Optional[str] = None,
    message_body: Optional[str] = None,
    sign_off: Optional[str] = None,
) -> Tuple[str, str, str]:
    """
    Hàm render dùng chung duy nhất cho Preview, Gửi thử, Gửi thật và Scheduler.
    - Dùng đúng file templates/<loại>.html và .txt.
    - Escape an toàn văn bản người dùng gõ, chuyển xuống dòng thành <br>.
    - Dữ liệu người dùng được truyền vào như biến context, không bị biên dịch thành template.
    - Hỗ trợ placeholder [Tên] và giữ logic tiêu đề hiện tại.
    Trả về: (subject: str, html_body: str, text_body: str)
    """
    norm_key = normalize_email_type(template_key)
    cfg = EMAIL_TYPE_CONFIGS[norm_key]
    env = Environment(loader=BaseLoader(), autoescape=False)

    # 1. Chuẩn hóa row_data
    clean_row = {}
    for k, v in row_data.items():
        if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).lower() in ["nan", "none"]:
            clean_row[k] = ""
        else:
            clean_row[k] = str(v).strip()

    raw_name = clean_row.get("name", "")
    rec_name = str(raw_name).strip() if (raw_name and raw_name.lower() != "nan") else ""
    fallback_name = rec_name if rec_name else "bạn"
    clean_row["name"] = rec_name

    # 2. Xử lý intro_text
    intro_html = ""
    intro_plain = ""
    if intro_text and intro_text.strip():
        # Thay thế placeholder [Tên] trước, sau đó escape HTML
        intro_processed = replace_name_placeholders(intro_text, rec_name, fallback_name)
        intro_plain = intro_processed.strip()
        intro_html = html.escape(intro_plain).replace("\n", "<br>")

    # 2.1 Xử lý message_body (đặc thù cho notice / thông báo chung)
    msg_html = ""
    msg_plain = ""
    eff_msg_body = message_body or row_data.get("message_body") or cfg.get("default_message_body", "")
    if eff_msg_body and str(eff_msg_body).strip():
        msg_processed = replace_name_placeholders(str(eff_msg_body), rec_name, fallback_name)
        msg_plain = msg_processed.strip()
        msg_html = html.escape(msg_plain).replace("\n", "<br>")

    # 3. Xử lý additional_note
    note_html = ""
    note_plain = ""
    if additional_note and additional_note.strip():
        note_processed = replace_name_placeholders(additional_note, rec_name, fallback_name)
        note_plain = note_processed.strip()
        note_html = html.escape(note_plain).replace("\n", "<br>")

    # 3.1 Xử lý sign_off (chữ ký / lời chào kết thư)
    sign_off_html = ""
    sign_off_plain = ""
    eff_sign_off = sign_off or row_data.get("sign_off") or cfg.get("default_sign_off", "")
    if eff_sign_off and str(eff_sign_off).strip():
        so_processed = replace_name_placeholders(str(eff_sign_off), rec_name, fallback_name)
        sign_off_plain = so_processed.strip()
        sign_off_html = html.escape(sign_off_plain).replace("\n", "<br>")

    # 4. Xử lý tiêu đề thư (subject)
    subj_raw = (subject_input or cfg["default_subject"]).strip()
    if norm_key == "ny":
        subj_tmpl = subj_raw.replace("[Tên]", "{tên}").replace("[tên]", "{tên}").replace("[name]", "{name}")
        jinja_subj = get_ny_jinja_subject_template(subj_tmpl)
        try:
            rendered_subj = env.from_string(jinja_subj).render(**clean_row)
        except Exception:
            rendered_subj = replace_name_placeholders(subj_raw, rec_name, fallback_name)
    else:
        # Nếu có [Tên], {tên}, {name} thì thay thế
        subj_replaced = replace_name_placeholders(subj_raw, rec_name, fallback_name)
        has_name_in_raw = (
            "[tên]" in subj_raw.lower()
            or "{tên}" in subj_raw.lower()
            or "{name}" in subj_raw.lower()
            or "{{ name }}" in subj_raw.lower()
        )
        if "{{ name }}" in subj_raw:
            try:
                rendered_subj = env.from_string(subj_raw).render(**clean_row)
            except Exception:
                rendered_subj = subj_replaced
        elif has_name_in_raw:
            rendered_subj = subj_replaced
        elif rec_name and not subj_replaced.endswith(rec_name):
            # Tự động ghép " - {{ name }}" nếu người dùng chưa chèn tên
            rendered_subj = f"{subj_replaced} - {rec_name}"
        else:
            rendered_subj = subj_replaced

        # Render thêm các biến nếu có trong tiêu đề (ví dụ {{ subject }})
        if "{{" in rendered_subj:
            try:
                rendered_subj = env.from_string(rendered_subj).render(**clean_row)
            except Exception:
                pass

    # 5. Xây dựng context riêng biệt cho template HTML và template Text
    # Đảm bảo bản HTML luôn được escape an toàn tuyệt đối (kể cả các trường từ Excel)
    context_html = {k: html.escape(str(v)) for k, v in clean_row.items() if k != "courses"}
    context_html["name"] = html.escape(rec_name)
    context_html["intro_text"] = intro_html
    context_html["intro_text_plain"] = intro_plain
    context_html["message_body"] = msg_html
    context_html["message_body_plain"] = msg_plain
    context_html["additional_note"] = note_html
    context_html["additional_note_plain"] = note_plain
    context_html["sign_off"] = sign_off_html
    context_html["sign_off_plain"] = sign_off_plain

    # Xử lý danh sách courses nếu có (dành cho grade khi gộp nhiều môn)
    raw_courses = row_data.get("courses")
    if isinstance(raw_courses, list):
        escaped_courses = []
        plain_courses = []
        for c in raw_courses:
            if isinstance(c, dict):
                escaped_courses.append({ck: html.escape(str(cv or "").strip()) for ck, cv in c.items()})
                plain_courses.append({ck: str(cv or "").strip() for ck, cv in c.items()})
        context_html["courses"] = escaped_courses
    else:
        context_html["courses"] = []

    # Bản Text nhận văn bản thuần nguyên bản, không chứa các ký tự mã hóa &lt; &gt; &amp;
    context_text = {k: v for k, v in clean_row.items() if k != "courses"}
    context_text["name"] = rec_name
    context_text["intro_text"] = intro_plain
    context_text["intro_text_plain"] = intro_plain
    context_text["message_body"] = msg_plain
    context_text["message_body_plain"] = msg_plain
    context_text["additional_note"] = note_plain
    context_text["additional_note_plain"] = note_plain
    context_text["sign_off"] = sign_off_plain
    context_text["sign_off_plain"] = sign_off_plain
    if isinstance(raw_courses, list):
        context_text["courses"] = plain_courses
    else:
        context_text["courses"] = []

    # 6. Đọc và render template HTML & Text
    html_template_str = EmailTemplateManager.get_template_content(cfg["html_file"])
    txt_template_str = EmailTemplateManager.get_template_content(cfg["txt_file"])

    try:
        rendered_html = env.from_string(html_template_str).render(**context_html)
    except Exception as exc:
        rendered_html = f"<pre>Lỗi render HTML: {exc}</pre>"

    try:
        rendered_text = env.from_string(txt_template_str).render(**context_text)
    except Exception as exc:
        rendered_text = f"Lỗi render Text: {exc}"

    return rendered_subj, rendered_html, rendered_text


EMAIL_CATEGORIES = {
    "Thông báo điểm": {
        "required_columns": ["name", "email", "student_id", "class", "subject", "score", "status"],
        "default_subject": "Thông báo kết quả học tập môn {{ subject }} - {{ name }}",
        "html_file": "academic_result.html",
        "txt_file": "academic_result.txt",
        "description": "Gửi kết quả học tập, điểm thi cá nhân hóa đến từng sinh viên.",
    },
    "Chúc mừng năm mới": {
        "required_columns": ["email"],
        "default_subject": "Chúc mừng năm mới, {{ name }}",
        "html_file": "new_year.html",
        "txt_file": "new_year.txt",
        "description": "Gửi thư chúc mừng năm mới đến người nhận.",
    },
    "Thông báo lịch học": {
        "required_columns": ["name", "email", "class", "subject", "schedule_time", "room"],
        "default_subject": "Thông báo lịch học môn {{ subject }} - {{ name }}",
        "html_file": "schedule_notice.html",
        "txt_file": "schedule_notice.txt",
        "description": "Gửi thông báo thời gian, phòng học và giảng viên đến từng sinh viên.",
    },
    "Báo cáo định kỳ": {
        "required_columns": ["name", "email", "report_period", "kpi_progress"],
        "default_subject": "Báo cáo công việc định kỳ ({{ report_period }}) - {{ name }}",
        "html_file": "periodic_report.html",
        "txt_file": "periodic_report.txt",
        "description": "Gửi báo cáo tiến độ, chỉ số KPI định kỳ theo tuần/tháng/quý tới nhân sự hoặc phòng ban.",
    },
    "Nhắc hạn thanh toán": {
        "required_columns": ["name", "email", "amount", "due_date"],
        "default_subject": "Thông báo hạn thanh toán{% if invoice_id %} hóa đơn {{ invoice_id }}{% endif %} - {{ name }}",
        "html_file": "payment_reminder.html",
        "txt_file": "payment_reminder.txt",
        "description": "Gửi email nhắc nhở thời hạn và thông tin thanh toán công nợ/hóa đơn.",
    },
    "Chúc mừng sinh nhật": {
        "required_columns": ["email"],
        "default_subject": "Chúc mừng sinh nhật, {{ name }}! 🎂🎉",
        "html_file": "birthday.html",
        "txt_file": "birthday.txt",
        "description": "Gửi thư chúc mừng sinh nhật ấm áp, rực rỡ đến người nhận.",
    },
}


class EmailTemplateManager:
    """
    Quản lý template Jinja2, trích xuất biến và render nội dung cá nhân hóa.
    """

    def __init__(self):
        # Thiết lập môi trường Jinja2
        self.env = Environment(loader=BaseLoader(), autoescape=False)

    @staticmethod
    def get_template_content(file_name: str) -> str:
        """Đọc nội dung file template từ thư mục templates."""
        file_path = TEMPLATES_DIR / file_name
        if file_path.exists():
            with open(file_path, "r", encoding="utf-8") as f:
                return f.read()
        return ""


    @staticmethod
    def extract_variables(text: str) -> List[str]:
        """
        Trích xuất danh sách tên biến có trong chuỗi template (dạng {{ ten_bien }}).
        Sử dụng biểu thức chính quy Regex để tìm tất cả các biến.
        """
        if not text:
            return []
        pattern = r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}"
        matches = re.findall(pattern, text)
        # Giữ thứ tự xuất hiện nhưng loại bỏ trùng lặp
        seen = set()
        variables = []
        for var in matches:
            if var not in seen:
                seen.add(var)
                variables.append(var)
        return variables

    @staticmethod
    def validate_variables(text: str, available_columns: List[str]) -> Tuple[bool, List[str]]:
        """
        Kiểm tra xem tất cả các biến trong template có tồn tại trong các cột dữ liệu không.
        Trả về:
        - is_valid: True nếu mọi biến đều có cột tương ứng
        - missing_vars: Danh sách các biến bị thiếu trong dữ liệu
        """
        used_vars = EmailTemplateManager.extract_variables(text)
        avail_set = set(str(col).strip() for col in available_columns)
        missing = [v for v in used_vars if v not in avail_set]
        return (len(missing) == 0, missing)

    def render(self, template_str: str, context: Dict[str, Any], strict: bool = False) -> str:
        """
        Render chuỗi template với dữ liệu context của một người nhận cụ thể.
        - context: Dictionary chứa cặp {tên cột: giá trị}
        - strict: Nếu True, bắn lỗi UndefinedError khi thiếu biến; nếu False, điền chuỗi rỗng
        """
        if not template_str:
            return ""

        # Chuẩn hóa context: chuyển NaN/None thành chuỗi rỗng
        clean_context = {}
        for k, v in context.items():
            if v is None or str(v).lower() in ["nan", "none"]:
                clean_context[k] = ""
            else:
                clean_context[k] = str(v)

        try:
            if strict:
                strict_env = Environment(loader=BaseLoader(), undefined=StrictUndefined, autoescape=False)
                tmpl = strict_env.from_string(template_str)
                return tmpl.render(**clean_context)
            else:
                tmpl = self.env.from_string(template_str)
                return tmpl.render(**clean_context)
        except UndefinedError as ue:
            raise ValueError(f"Template chứa biến chưa được cung cấp: {ue}")
        except Exception as exc:
            raise ValueError(f"Lỗi khi render template: {exc}")

    @staticmethod
    def get_preset_templates() -> Dict[str, Dict[str, str]]:
        """
        Đọc và trả về mẫu thông báo kết quả học tập (HTML và Text).
        """
        presets = {
            "Thông báo kết quả học tập (HTML)": {
                "subject": "Thông báo kết quả học tập môn {{ subject }} - {{ name }}",
                "content_file": "academic_result.html",
                "is_html": True,
            },
            "Thông báo kết quả học tập (Text)": {
                "subject": "Thông báo kết quả học phần - {{ name }}",
                "content_file": "academic_result.txt",
                "is_html": False,
            },
        }

        result = {}
        for title, info in presets.items():
            file_path = TEMPLATES_DIR / info["content_file"]
            if file_path.exists():
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()
            else:
                content = "Xin chào {{ name }},\nThông báo học vụ môn {{ subject }}."

            result[title] = {
                "subject": info["subject"],
                "content": content,
                "is_html": info["is_html"],
            }

        return result


def get_ny_jinja_subject_template(subj: str) -> str:
    """Tạo cú pháp Jinja2 cho tiêu đề thư chúc năm mới dựa trên {tên} hoặc {name}."""
    s = (subj or "").strip()
    if "{tên}" in s:
        s = s.replace(", {tên}", "{% if name and name|trim %}, {{ name }}{% endif %}")
        s = s.replace(" - {tên}", "{% if name and name|trim %} - {{ name }}{% endif %}")
        s = s.replace("{tên}", "{{ name if (name and name|trim) else 'bạn' }}")
    elif "{name}" in s:
        s = s.replace(", {name}", "{% if name and name|trim %}, {{ name }}{% endif %}")
        s = s.replace(" - {name}", "{% if name and name|trim %} - {{ name }}{% endif %}")
        s = s.replace("{name}", "{{ name if (name and name|trim) else 'bạn' }}")
    elif "{{ name }}" in s:
        return s
    else:
        s = f"{s}{{% if name and name|trim %}}, {{{{ name }}}}{{% endif %}}"
    return s


def clean_recipients_data(data_source: Any) -> List[Dict[str, Any]]:
    """Chuẩn hóa dữ liệu dòng người nhận, tránh giá trị float nan của Pandas."""
    import pandas as pd
    if hasattr(data_source, "to_dict"):
        raw_list = data_source.to_dict(orient="records")
    else:
        raw_list = list(data_source) if data_source else []

    result = []
    for r in raw_list:
        row_copy = dict(r)
        if "name" in row_copy:
            raw_name = row_copy["name"]
            row_copy["name"] = str(raw_name).strip() if (pd.notna(raw_name) and raw_name is not None and str(raw_name).lower() != "nan") else ""
        else:
            row_copy["name"] = ""
        result.append(row_copy)
    return result

