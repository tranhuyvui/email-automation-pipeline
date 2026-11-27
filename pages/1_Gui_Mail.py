"""
Trang Gửi thư: Giao diện tinh gọn, hỗ trợ chọn loại thư, gửi ngay và hẹn giờ gửi nền.
"""

import streamlit as st
import pandas as pd
from pathlib import Path
import time
import html
import json
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Callable, Tuple

from config.settings import get_smtp_config, UPLOADS_DIR, now_local
from database.db import init_db
from database.models import (
    create_scheduled_job,
    get_pending_scheduled_jobs,
    cancel_scheduled_job,
    is_file_in_pending_scheduled_jobs,
    compute_next_monthly_run,
)
import importlib
import modules.data_handler
import modules.email_template
import modules.recipient_filter
import modules.email_sender
import modules.campaign_manager
importlib.reload(modules.data_handler)
importlib.reload(modules.email_template)
importlib.reload(modules.recipient_filter)
importlib.reload(modules.email_sender)
importlib.reload(modules.campaign_manager)

from modules.data_handler import (
    read_data_file,
    detect_email_column,
    guess_column_mapping,
    apply_column_mapping,
    export_dataframe_to_bytes,
)
from modules.recipient_filter import apply_single_condition
from modules.email_validator import EmailValidator
from modules.email_template import (
    EmailTemplateManager,
    EMAIL_TYPE_CONFIGS,
    normalize_email_type,
    render_final_email,
    clean_recipients_data,
)
from modules.email_sender import EmailSender
from modules.campaign_manager import CampaignManager
from modules.attachment import save_uploaded_attachment, MAX_TOTAL_SIZE_MB
from modules.scheduler import get_global_scheduler

st.set_page_config(page_title="Gửi thư - Email Pipeline", page_icon="✉️", layout="wide")

# Khởi động bộ lập lịch nền (chạy đúng 1 lần duy nhất, nằm ngoài phần rẽ nhánh)
@st.cache_resource
def start_scheduler():
    init_db()
    return get_global_scheduler()

start_scheduler()

st.markdown(
    """
    <style>
    .stSkillsNudge, [data-testid="stSkillsNudge"], div[class*="stSkillsNudge"] {
        display: none !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Sidebar điều hướng
with st.sidebar:
    st.title("Email Pipeline")
    try:
        st.page_link("app.py", label="Tổng quan", icon="🏠")
        st.page_link("pages/1_Gui_Mail.py", label="Gửi thư", icon="✉️")
        st.page_link("pages/2_Lich_Su_Gui.py", label="Lịch sử gửi", icon="📜")
    except Exception:
        pass

st.title("Gửi thư")

# Khởi tạo trạng thái phiên làm việc dùng chung cho tất cả các loại thư
ALL_TYPE_PREFIXES = ["grade", "ny", "schedule", "report", "payment", "birthday", "notice"]
for prefix in ALL_TYPE_PREFIXES:
    if f"{prefix}_attachments_list" not in st.session_state:
        st.session_state[f"{prefix}_attachments_list"] = []
    if f"{prefix}_uploader_key" not in st.session_state:
        st.session_state[f"{prefix}_uploader_key"] = 0

if "stop_sending_flag" not in st.session_state:
    st.session_state["stop_sending_flag"] = False
if "is_sending_active" not in st.session_state:
    st.session_state["is_sending_active"] = False

smtp_cfg = get_smtp_config()
sender = EmailSender(smtp_cfg)
tm = EmailTemplateManager()

# Tên cột thân thiện
FRIENDLY_NAMES = {
    "name": "Họ và tên",
    "email": "Email",
    "student_id": "Mã sinh viên",
    "class": "Lớp",
    "subject": "Môn học",
    "score": "Điểm",
    "status": "Trạng thái",
    "room": "Phòng học",
    "schedule_time": "Thời gian học",
    "teacher": "Giảng viên",
    "department": "Phòng ban",
    "report_period": "Kỳ báo cáo",
    "kpi_progress": "Tiến độ KPI",
    "metrics": "Chỉ số đạt được",
    "invoice_id": "Mã hóa đơn / HĐ",
    "service_name": "Dịch vụ / Khoản phí",
    "amount": "Số tiền",
    "due_date": "Hạn thanh toán",
    "account_info": "Thông tin nhận",
    "dob": "Ngày sinh",
}


# =============================================================================
# CÁC HÀM TIỆN ÍCH DÙNG CHUNG
# =============================================================================

def get_effective_recipient_list(recipients_df: pd.DataFrame, storage_prefix: str) -> List[Dict[str, Any]]:
    """
    Trả về danh sách người nhận thực tế sau khi xử lý gộp (với grade) hoặc chuẩn hóa thông thường.
    Đảm bảo số người nhận và danh sách xem trước chính xác tuyệt đối theo email duy nhất.
    """
    raw_list = clean_recipients_data(recipients_df)
    if storage_prefix == "grade":
        grouped: Dict[str, Dict[str, Any]] = {}
        for row in raw_list:
            em = str(row.get("email", "")).strip().lower()
            if not em:
                continue
            if em not in grouped:
                rec_copy = dict(row)
                rec_copy["courses"] = [{
                    "subject": str(row.get("subject", "")).strip(),
                    "score": str(row.get("score", "")).strip(),
                    "status": str(row.get("status", "")).strip(),
                }]
                grouped[em] = rec_copy
            else:
                grouped[em]["courses"].append({
                    "subject": str(row.get("subject", "")).strip(),
                    "score": str(row.get("score", "")).strip(),
                    "status": str(row.get("status", "")).strip(),
                })
        return list(grouped.values())
    return raw_list


def format_recipient_preview(rec: Dict[str, Any], fallback_label: str) -> str:
    """Định dạng chuỗi hiển thị trong ô chọn người nhận xem trước thư."""
    name_val = str(rec.get("name", "")).strip() if (pd.notna(rec.get("name")) and rec.get("name") is not None and str(rec.get("name")).lower() != "nan") else ""
    email_val = str(rec.get("email", "")).strip()
    courses_cnt = len(rec.get("courses", []))
    course_hint = f" [{courses_cnt} môn]" if courses_cnt > 1 else ""
    if name_val:
        return f"{name_val} ({email_val}){course_hint}"
    return f"{email_val}{course_hint}" if email_val else fallback_label


# =============================================================================
# HÀM XÓA TRẠNG THÁI / LÀM SẠCH FORM SAU KHI GỬI HOẶC ĐẶT LỊCH
# =============================================================================

def reset_content_data(storage_prefix: str):
    """Reset các trường nội dung thư (tiêu đề, lời chào, nội dung, ghi chú, chữ ký, tệp đính kèm) về mặc định."""
    content_keys_to_clear = [
        f"{storage_prefix}_subject_input",
        f"{storage_prefix}_intro_input",
        f"{storage_prefix}_body_input",
        f"{storage_prefix}_sign_off_input",
        f"{storage_prefix}_note_input",
        f"{storage_prefix}_email_subject",
        f"{storage_prefix}_email_intro",
        f"{storage_prefix}_email_body",
        f"{storage_prefix}_email_sign_off",
        f"{storage_prefix}_additional_note",
        f"{storage_prefix}_preview_select",
        f"{storage_prefix}_confirm_live",
        f"{storage_prefix}_att_warning",
        f"{storage_prefix}_send_time_option",
        f"{storage_prefix}_timing_radio",
        f"{storage_prefix}_schedule_freq",
        f"{storage_prefix}_daily_time_input",
        f"{storage_prefix}_monthly_time_input",
        f"{storage_prefix}_monthly_day_input",
        f"{storage_prefix}_schedule_datetime_input",
        f"{storage_prefix}_btn_send_active",
        f"{storage_prefix}_btn_schedule_active",
    ]
    for k in content_keys_to_clear:
        if k in st.session_state:
            del st.session_state[k]

    # Xóa danh sách tệp đính kèm và làm sạch file tạm
    att_list_key = f"{storage_prefix}_attachments_list"
    if att_list_key in st.session_state:
        for att in st.session_state[att_list_key]:
            p = att.get("path")
            if p and not is_file_in_pending_scheduled_jobs(p):
                try:
                    Path(p).unlink(missing_ok=True)
                except Exception:
                    pass
    st.session_state[att_list_key] = []
    att_uploader_key_name = f"{storage_prefix}_uploader_key"
    st.session_state[att_uploader_key_name] = st.session_state.get(att_uploader_key_name, 0) + 1


def reset_pipeline_data(storage_prefix: str):
    """Xóa sạch toàn bộ dữ liệu đã nạp (danh sách người nhận, tệp đính kèm, nội dung thư, xác nhận gửi)."""
    # 1. Reset toàn bộ nội dung
    reset_content_data(storage_prefix)

    # 2. Reset file người nhận
    file_keys_to_clear = [
        f"{storage_prefix}_raw_df",
        f"{storage_prefix}_file_name",
        f"{storage_prefix}_file_path",
        f"{storage_prefix}_current_file_sig",
        f"{storage_prefix}_email_col_select",
    ]
    for k in file_keys_to_clear:
        if k in st.session_state:
            del st.session_state[k]

    # Đổi phiên file_uploader để khung upload file trở về trạng thái trống
    uploader_ver_key = f"{storage_prefix}_file_uploader_ver"
    st.session_state[uploader_ver_key] = st.session_state.get(uploader_ver_key, 0) + 1


# =============================================================================
# HÀM DÙNG CHUNG 1: TẢI FILE VÀ KIỂM TRA EMAIL
# =============================================================================

def render_recipient_upload_section(
    storage_prefix: str,
    display_columns: List[str],
    initial_caption: str,
    uploader_label: str,
    recipient_singular: str = "người nhận",
) -> Tuple[pd.DataFrame, Dict[str, Any], bool]:
    """Hiển thị phần tải file và kiểm tra email dùng chung cho mọi loại thư."""
    st.subheader("Danh sách người nhận")

    file_uploader_ver = st.session_state.get(f"{storage_prefix}_file_uploader_ver", 0)
    uploaded_file = st.file_uploader(
        uploader_label,
        type=["xlsx", "xls", "csv"],
        label_visibility="collapsed",
        key=f"{storage_prefix}_file_uploader_{file_uploader_ver}",
    )

    raw_df = None
    valid_df = pd.DataFrame()
    selected_df = pd.DataFrame()
    skipped_rows = []
    has_valid_data = False
    column_mapping = {}

    df_key = f"{storage_prefix}_raw_df"
    name_key = f"{storage_prefix}_file_name"
    path_key = f"{storage_prefix}_file_path"
    current_sig_key = f"{storage_prefix}_current_file_sig"
    last_sig = st.session_state.get(current_sig_key)

    if uploaded_file is not None:
        file_sig = f"{uploaded_file.name}_{getattr(uploaded_file, 'size', 0)}"
        if last_sig != file_sig or st.session_state.get(df_key) is None:
            # File mới được tải lên -> reset toàn bộ nội dung đã sửa về mặc định
            reset_content_data(storage_prefix)
            try:
                UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
                saved_path = UPLOADS_DIR / f"upload_{int(time.time())}_{uploaded_file.name}"
                with open(saved_path, "wb") as f:
                    f.write(uploaded_file.getbuffer())

                ext = Path(uploaded_file.name).suffix.lower().strip(".")
                raw_df = read_data_file(saved_path, ext)
                st.session_state[df_key] = raw_df
                st.session_state[name_key] = uploaded_file.name
                st.session_state[path_key] = str(saved_path)
                st.session_state[current_sig_key] = file_sig
            except Exception as exc:
                st.error(f"Không thể đọc file: {exc}")
        else:
            raw_df = st.session_state.get(df_key)
    elif st.session_state.get(df_key) is not None:
        raw_df = st.session_state[df_key]
        c_info, c_clear = st.columns([5, 1])
        with c_info:
            st.info(f"Đang sử dụng dữ liệu từ file: **{st.session_state.get(name_key, '')}**")
        with c_clear:
            if st.button("Xóa file", key=f"{storage_prefix}_clear_uploaded_file"):
                reset_pipeline_data(storage_prefix)
                st.rerun()
    else:
        st.caption(initial_caption)

    if raw_df is not None and not raw_df.empty:
        column_mapping = guess_column_mapping(list(raw_df.columns))

        email_col = column_mapping.get("email")
        if not email_col or email_col not in raw_df.columns:
            email_col = st.selectbox(
                "Cột nào chứa email?",
                options=list(raw_df.columns),
                key=f"{storage_prefix}_email_col_select",
            )
            column_mapping["email"] = email_col

        mapped_df = apply_column_mapping(raw_df, column_mapping)

        validator = EmailValidator()
        valid_indices = []
        seen_emails = set()
        is_grade_type = (storage_prefix == "grade")

        for idx, raw_val in enumerate(raw_df[email_col]):
            line_num = idx + 2
            name_val = mapped_df["name"].iloc[idx] if "name" in mapped_df.columns else ""
            student_val = str(name_val).strip() if (pd.notna(name_val) and name_val is not None and str(name_val).lower() != "nan") else ""

            if raw_val is None or pd.isna(raw_val) or str(raw_val).strip() == "":
                skipped_rows.append({"Dòng": line_num, "Họ và tên": student_val, "Email": "(Trống)", "Lý do": "Để trống email"})
                continue

            clean_em = str(raw_val).strip()
            if not validator.is_valid_syntax(clean_em):
                skipped_rows.append({"Dòng": line_num, "Họ và tên": student_val, "Email": clean_em, "Lý do": "Email sai định dạng"})
                continue

            em_lower = clean_em.lower()
            # Với loại grade: cho phép nhiều dòng cùng email (để gộp môn học)
            # Với các loại khác: giữ nguyên bỏ qua các dòng trùng email
            if not is_grade_type and em_lower in seen_emails:
                skipped_rows.append({"Dòng": line_num, "Họ và tên": student_val, "Email": clean_em, "Lý do": "Trùng email"})
                continue

            seen_emails.add(em_lower)
            valid_indices.append(idx)

        valid_df = mapped_df.iloc[valid_indices].copy()
        valid_count = len(valid_df)
        skipped_count = len(skipped_rows)
        total_count = len(raw_df)

        if valid_count > 0:
            if is_grade_type:
                unique_emails_count = len(seen_emails)
                st.write(
                    f"Đã đọc **{total_count}** dòng: **{valid_count}** lượt điểm hợp lệ của **{unique_emails_count}** sinh viên "
                    f"(các môn cùng email sẽ được tự động gộp vào 1 thư), **{skipped_count}** dòng sẽ bị bỏ qua."
                )
            else:
                st.write(f"Đã đọc **{total_count}** dòng: **{valid_count}** email hợp lệ, **{skipped_count}** dòng sẽ bị bỏ qua.")

            if skipped_count > 0:
                with st.expander(f"Xem {skipped_count} dòng bị bỏ qua", expanded=False):
                    skipped_df = pd.DataFrame(skipped_rows)
                    st.dataframe(skipped_df, hide_index=True, use_container_width=True)
                    st.download_button(
                        "📥 Tải báo cáo dòng lỗi (.xlsx)",
                        data=export_dataframe_to_bytes(skipped_df, "xlsx"),
                        file_name="bao_cao_loi_email.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"{storage_prefix}_dl_skipped_valid",
                    )

            active_cols = [c for c in display_columns if c in valid_df.columns]
            rename_dict = {c: FRIENDLY_NAMES.get(c, c) for c in active_cols}

            selected_df = valid_df.copy()

            with st.expander("🔍 Bộ lọc đối tượng (tùy chọn)", expanded=False):
                filter_count = st.number_input(
                    "Số điều kiện lọc (AND)",
                    min_value=0,
                    max_value=5,
                    value=0,
                    step=1,
                    key=f"{storage_prefix}_filter_count",
                )
                filter_ops = [
                    "bằng (==)",
                    "khác (!=)",
                    ">",
                    ">=",
                    "<",
                    "<=",
                    "chứa (contains)",
                    "không chứa (not contains)",
                ]
                filter_cols = list(selected_df.columns)
                applied_filters = 0
                for f_idx in range(int(filter_count)):
                    fc1, fc2, fc3 = st.columns([2, 2, 2])
                    with fc1:
                        f_col = st.selectbox(
                            f"Cột #{f_idx + 1}",
                            options=filter_cols,
                            format_func=lambda c: FRIENDLY_NAMES.get(c, c),
                            key=f"{storage_prefix}_fcol_{f_idx}",
                        )
                    with fc2:
                        f_op = st.selectbox(
                            f"Toán tử #{f_idx + 1}",
                            options=filter_ops,
                            key=f"{storage_prefix}_fop_{f_idx}",
                        )
                    with fc3:
                        f_val = st.text_input(
                            f"Giá trị #{f_idx + 1}",
                            key=f"{storage_prefix}_fval_{f_idx}",
                            placeholder="Nhập giá trị cần lọc...",
                        )
                    if f_val.strip() != "":
                        selected_df = apply_single_condition(selected_df, f_col, f_op, f_val)
                        applied_filters += 1
                if applied_filters > 0:
                    st.caption(f"Sau khi lọc ({applied_filters} điều kiện): còn **{len(selected_df)}/{valid_count}** dòng.")

            if storage_prefix == "birthday":
                if "dob" in valid_df.columns:
                    from modules.recipient_filter import filter_birthdays_today
                    today_bday_df = filter_birthdays_today(valid_df, "dob")
                    today_count = len(today_bday_df)
                    cb_label = f"🎂 Chỉ lọc người có sinh nhật hôm nay ({today_count}/{valid_count} người)"
                    filter_today = st.checkbox(
                        cb_label,
                        value=False,
                        help="Bật tùy chọn này nếu muốn gửi ngay hoặc xem trước cho những người sinh nhật hôm nay. Nếu muốn đặt lịch hẹn giờ quét tự động hàng ngày, hãy để trống tùy chọn này để hệ thống lưu toàn bộ danh sách.",
                        key=f"{storage_prefix}_filter_today_cb",
                    )
                    if filter_today:
                        if today_count == 0:
                            st.info("Hôm nay không có người nào trong danh sách có ngày sinh nhật.")
                            selected_df = today_bday_df
                            has_valid_data = False
                        else:
                            selected_df = today_bday_df
                else:
                    st.warning("⚠️ File tải lên không có cột ngày sinh ('dob' hoặc 'ngay_sinh'). Bạn cần bổ sung cột ngày sinh vào file để hệ thống có thể nhận diện và tự động gửi chúc mừng sinh nhật.")

            display_df = selected_df[active_cols].rename(columns=rename_dict)

            with st.expander("Danh sách người nhận", expanded=True):
                st.dataframe(
                    display_df,
                    hide_index=True,
                    use_container_width=True,
                    height=300,
                )
                if not display_df.empty:
                    st.download_button(
                        "📥 Tải danh sách đã làm sạch (.xlsx)",
                        data=export_dataframe_to_bytes(display_df, "xlsx"),
                        file_name="danh_sach_nguoi_nhan_sach.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"{storage_prefix}_dl_clean_data",
                    )

            if len(selected_df) > 0:
                has_valid_data = True
        else:
            selected_df = pd.DataFrame()
            st.error(f"Không có email hợp lệ nào trong file (đã đọc {total_count} dòng, tất cả đều bị bỏ qua).")
            if skipped_count > 0:
                with st.expander(f"Xem {skipped_count} dòng bị bỏ qua", expanded=True):
                    skipped_df = pd.DataFrame(skipped_rows)
                    st.dataframe(skipped_df, hide_index=True, use_container_width=True)
                    st.download_button(
                        "📥 Tải báo cáo dòng lỗi (.xlsx)",
                        data=export_dataframe_to_bytes(skipped_df, "xlsx"),
                        file_name="bao_cao_loi_email.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"{storage_prefix}_dl_skipped_all",
                    )
            has_valid_data = False

    return selected_df, column_mapping, has_valid_data


# =============================================================================
# HÀM DÙNG CHUNG 2: NỘI DUNG THƯ, ĐÍNH KÈM TỆP VÀ XEM TRƯỚC
# =============================================================================

def render_email_content_section(
    recipients_df: pd.DataFrame,
    type_cfg: Dict[str, Any],
    storage_prefix: str,
    column_mapping: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str, str, List[str]]:
    """Hiển thị phần soạn thư 2 cột: trái soạn thảo/đính kèm, phải xem trước."""
    st.divider()
    st.subheader("Nội dung thư")

    recipients_list = get_effective_recipient_list(recipients_df, storage_prefix)

    if type_cfg.get("missing_fields") and column_mapping:
        missing_notices = []
        for f_key, f_label in type_cfg["missing_fields"]:
            if f_key not in recipients_df.columns or column_mapping.get(f_key) is None:
                missing_notices.append(f"File chưa có thông tin {f_label}, thư sẽ để trống phần này.")

        if missing_notices:
            for notice in missing_notices:
                st.info(notice)

    col_left, col_right = st.columns([1, 1], gap="large")

    subject_state_key = f"{storage_prefix}_email_subject"
    intro_state_key = f"{storage_prefix}_email_intro"
    body_state_key = f"{storage_prefix}_email_body"
    sign_off_state_key = f"{storage_prefix}_email_sign_off"
    note_state_key = f"{storage_prefix}_additional_note"
    att_list_key = f"{storage_prefix}_attachments_list"
    uploader_key_name = f"{storage_prefix}_uploader_key"
    att_warning_key = f"{storage_prefix}_att_warning"

    # Phòng vệ tự động khởi tạo nếu chưa có trong session_state
    if att_list_key not in st.session_state:
        st.session_state[att_list_key] = []
    if uploader_key_name not in st.session_state:
        st.session_state[uploader_key_name] = 0

    with col_left:
        email_subject = st.text_input(
            "Tiêu đề:",
            value=st.session_state.get(subject_state_key, type_cfg["default_subject"]),
            key=f"{storage_prefix}_subject_input",
        )
        st.session_state[subject_state_key] = email_subject
        st.caption(type_cfg["subject_caption"])

        # Ô Lời chào / Đoạn mở đầu (không hiển thị với loại nhắc hạn thanh toán)
        if type_cfg.get("has_intro", True):
            email_intro = st.text_area(
                "Lời chào / Đoạn mở đầu:",
                value=st.session_state.get(intro_state_key, type_cfg.get("default_intro", "")),
                height=110,
                key=f"{storage_prefix}_intro_input",
            )
            st.session_state[intro_state_key] = email_intro
            st.caption("💡 Gõ [Tên] để tự thay bằng tên người nhận")
        else:
            email_intro = ""

        # Ô Nội dung chính (dành riêng cho Thông báo chung để người dùng tự do nhập)
        if type_cfg.get("has_message_body", False):
            email_body = st.text_area(
                "Nội dung thông báo:",
                value=st.session_state.get(body_state_key, type_cfg.get("default_message_body", "")),
                height=160,
                key=f"{storage_prefix}_body_input",
                help="Nhập toàn bộ nội dung thông báo. Hỗ trợ [Tên] để tự động thay bằng tên người nhận.",
            )
            st.session_state[body_state_key] = email_body
        else:
            email_body = ""

        additional_note = st.text_area(
            "Lời nhắn thêm:",
            value=st.session_state.get(note_state_key, ""),
            placeholder="Nhập lời nhắn gửi kèm ở cuối thư (nếu có)...",
            height=80,
            key=f"{storage_prefix}_note_input",
        )
        st.session_state[note_state_key] = additional_note

        # Ô Chữ ký / Lời kết (nếu cấu hình cho phép chỉnh sửa)
        if type_cfg.get("has_sign_off", False):
            email_sign_off = st.text_area(
                "Chữ ký / Lời kết thư:",
                value=st.session_state.get(sign_off_state_key, type_cfg.get("default_sign_off", "Trân trọng thông báo,\nBan Quản Trị")),
                height=90,
                key=f"{storage_prefix}_sign_off_input",
                help="Nhập chữ ký hoặc tên đơn vị gửi thông báo ở cuối thư.",
            )
            st.session_state[sign_off_state_key] = email_sign_off
        else:
            email_sign_off = ""

        st.write("Đính kèm tệp:")
        if st.session_state.get(att_warning_key):
            st.warning(st.session_state.pop(att_warning_key))

        uploader_k = st.session_state.get(uploader_key_name, 0)
        new_att_files = st.file_uploader(
            "Chọn tệp đính kèm:",
            accept_multiple_files=True,
            key=f"{storage_prefix}_att_uploader_{uploader_k}",
            label_visibility="collapsed",
        )
        if new_att_files:
            current_total_bytes = sum(a.get("size", 0) for a in st.session_state[att_list_key])
            limit_bytes = MAX_TOTAL_SIZE_MB * 1024 * 1024
            for nf in new_att_files:
                if not any(a["name"] == nf.name for a in st.session_state[att_list_key]):
                    nf_size = getattr(nf, "size", len(nf.getbuffer()))
                    if current_total_bytes + nf_size > limit_bytes:
                        st.session_state[att_warning_key] = "Tổng dung lượng tệp đính kèm không được vượt quá 25MB."
                        continue
                    try:
                        att_info = save_uploaded_attachment(nf)
                        if att_info:
                            st.session_state[att_list_key].append(att_info)
                            current_total_bytes += att_info.get("size", 0)
                    except Exception as err:
                        st.session_state[att_warning_key] = f"Không thể đính kèm file {nf.name}: {err}"
            st.session_state[uploader_key_name] = uploader_k + 1
            st.rerun()

        if st.session_state[att_list_key]:
            total_size_bytes = sum(a.get("size", 0) for a in st.session_state[att_list_key])
            total_mb = total_size_bytes / (1024 * 1024)
            for a_idx, att in enumerate(st.session_state[att_list_key]):
                ca1, ca2 = st.columns([4, 1])
                with ca1:
                    st.write(f"📄 {att['name']} ({att['formatted_size']})")
                with ca2:
                    if st.button("Xóa", key=f"{storage_prefix}_del_att_{a_idx}"):
                        removed = st.session_state[att_list_key].pop(a_idx)
                        rem_path = removed.get("path")
                        if rem_path and not is_file_in_pending_scheduled_jobs(rem_path):
                            try:
                                p = Path(rem_path)
                                if p.exists():
                                    p.unlink()
                            except Exception:
                                pass
                        st.session_state[uploader_key_name] = uploader_k + 1
                        st.rerun()
            st.caption(f"Tổng dung lượng: {total_mb:.1f} MB / 25 MB")

    with col_right:
        preview_idx = st.selectbox(
            "Xem thử thư gửi cho:",
            options=range(len(recipients_list)),
            format_func=lambda i: format_recipient_preview(recipients_list[i], type_cfg.get("recipient_singular", "Người nhận")),
            key=f"{storage_prefix}_preview_select",
        )

        preview_row = dict(recipients_list[preview_idx])

        try:
            rendered_subj, rendered_html, rendered_text = render_final_email(
                template_key=type_cfg["key"],
                row_data=preview_row,
                subject_input=email_subject,
                intro_text=email_intro,
                additional_note=additional_note,
                message_body=email_body,
                sign_off=email_sign_off,
            )
            st.write(f"**Gửi tới:** {preview_row.get('email', '')} | **Tiêu đề:** {rendered_subj}")
            st.components.v1.html(rendered_html, height=460, scrolling=True)
        except Exception as exc:
            st.error(f"Lỗi hiển thị bản xem trước: {exc}")

    attached_paths = [att["path"] for att in st.session_state[att_list_key]]
    return email_subject, email_intro, additional_note, attached_paths, email_body, email_sign_off


# =============================================================================
# HÀM DÙNG CHUNG 3: GỬI THƯ, TIẾN ĐỘ VÀ NHẬT KÝ
# =============================================================================

def render_send_section(
    recipients_df: pd.DataFrame,
    type_cfg: Dict[str, Any],
    email_subject: str,
    intro_text: str,
    additional_note: str,
    attached_paths: List[str],
    storage_prefix: str,
    allow_schedule: bool = True,
    email_body: Optional[str] = None,
    email_sign_off: Optional[str] = None,
):
    """Hiển thị phần gửi thư (Gửi ngay hoặc Hẹn giờ) cùng nhật ký và thanh tiến độ."""
    st.divider()
    st.subheader("Gửi thư")

    smtp_cfg = get_smtp_config()
    sender = EmailSender(smtp_cfg)

    recipients_list = get_effective_recipient_list(recipients_df, storage_prefix)
    recipient_role_label = type_cfg.get("recipient_role", "người nhận")

    mode_state_key = f"{storage_prefix}_saved_mode_option"
    mode_option = st.radio(
        "Hình thức gửi:",
        options=["Gửi thử cho tôi", f"Gửi thật cho {recipient_role_label}"],
        index=0 if st.session_state.get(mode_state_key) != f"Gửi thật cho {recipient_role_label}" else 1,
        horizontal=True,
        key=f"{storage_prefix}_mode_radio",
    )
    st.session_state[mode_state_key] = mode_option

    is_test_mode = (mode_option == "Gửi thử cho tôi")
    can_send_base = False

    if is_test_mode:
        target_test = smtp_cfg.get("test_email") or "tuquytest@yopmail.com"
        st.info(f"Đang ở chế độ gửi thử: Thư sẽ chuyển về hộp thư thử nghiệm **{target_test}**, không gửi ra ngoài.")
        can_send_base = True
    else:
        st.warning(f"Sẽ gửi thư trực tiếp đến hộp thư của **{len(recipients_list)}** {recipient_role_label}!")
        confirm_live = st.checkbox(
            f"Tôi xác nhận muốn gửi thật cho {len(recipients_list)} {recipient_role_label}",
            value=False,
            key=f"{storage_prefix}_confirm_live",
        )
        can_send_base = confirm_live

    is_scheduled = False
    scheduled_valid = True
    target_dt = now_local()

    if allow_schedule:
        timing_state_key = f"{storage_prefix}_saved_timing_option"
        timing_option = st.radio(
            "Thời điểm gửi:",
            options=["Gửi ngay", "Hẹn giờ"],
            index=0 if st.session_state.get(timing_state_key) != "Hẹn giờ" else 1,
            horizontal=True,
            key=f"{storage_prefix}_timing_radio",
        )
        st.session_state[timing_state_key] = timing_option

        is_scheduled = (timing_option == "Hẹn giờ")

        if is_scheduled:
            if storage_prefix in ["grade", "ny", "schedule"]:
                freq_options = ["Chỉ gửi một lần"]
            elif storage_prefix in ["report", "payment"]:
                freq_options = ["Định kỳ hàng tháng", "Chỉ gửi một lần"]
            elif storage_prefix == "birthday":
                freq_options = ["Hàng ngày (tự động quét)"]
            else:
                freq_options = ["Chỉ gửi một lần"]

            if len(freq_options) > 1:
                schedule_freq = st.radio(
                    "Tần suất gửi:",
                    options=freq_options,
                    index=0,
                    horizontal=True,
                    key=f"{storage_prefix}_schedule_freq",
                )
            elif storage_prefix == "birthday":
                schedule_freq = "Hàng ngày (tự động quét)"
                st.info("🎂 **Tần suất gửi:** Tự động quét danh sách mỗi ngày và gửi chúc mừng đúng ngày sinh nhật của từng người.")
            else:
                schedule_freq = "Chỉ gửi một lần"
                st.info("📌 **Tần suất gửi:** Chỉ gửi một lần vào thời điểm chỉ định.")

            now_dt = now_local()
            default_dt = (now_dt + timedelta(minutes=2)).replace(second=0, microsecond=0)

            if schedule_freq == "Hàng ngày (tự động quét)":
                from datetime import time as dt_time
                col_daily_t, _ = st.columns([1, 1])
                with col_daily_t:
                    daily_time = st.time_input(
                        "Giờ quét & gửi mỗi ngày:",
                        value=dt_time(9, 0),
                        key=f"{storage_prefix}_daily_time_input",
                    )

                if "dob" not in recipients_df.columns:
                    st.error("⚠️ Không thể đặt lịch quét sinh nhật hàng ngày vì file tải lên thiếu cột ngày sinh ('dob' hoặc 'ngay_sinh'). Vui lòng bổ sung cột ngày sinh vào file.")
                    scheduled_valid = False
                else:
                    target_dt = datetime.combine(now_dt.date(), daily_time)
                    if target_dt <= now_dt:
                        target_dt += timedelta(days=1)

                    st.info(
                        f"🎂 **Lịch tự động hàng ngày:** Cứ đúng **{daily_time.strftime('%H:%M')}** sáng mỗi ngày, "
                        f"hệ thống sẽ tự động quét danh sách và gửi chúc mừng cho những ai có sinh nhật vào ngày đó "
                        f"(đợt quét đầu tiên lúc **{target_dt.strftime('%H:%M')} ngày {target_dt.strftime('%d/%m/%Y')}**)."
                    )
                frequency_val = "daily"
                repeat_day_val = None
            elif schedule_freq == "Chỉ gửi một lần":
                sch_date_key = f"{storage_prefix}_sch_date"
                sch_time_key = f"{storage_prefix}_sch_time"
                if sch_date_key not in st.session_state:
                    st.session_state[sch_date_key] = default_dt.date()
                if sch_time_key not in st.session_state:
                    st.session_state[sch_time_key] = default_dt.time()

                col_d, col_t = st.columns(2)
                with col_d:
                    sch_date = st.date_input("Ngày gửi:", min_value=now_dt.date(), key=sch_date_key)
                with col_t:
                    sch_time = st.time_input("Giờ gửi:", step=timedelta(minutes=1), key=sch_time_key)

                target_dt = datetime.combine(sch_date, sch_time)
                if target_dt <= now_dt:
                    st.error("Thời điểm hẹn giờ phải ở tương lai!")
                    scheduled_valid = False
                else:
                    st.info(f"Dự kiến gửi lúc **{target_dt.strftime('%H:%M')} ngày {target_dt.strftime('%d/%m/%Y')}**.")
                frequency_val = "once"
                repeat_day_val = None
            else:
                col_day, col_time = st.columns(2)
                with col_day:
                    repeat_day_val = st.selectbox(
                        "Ngày trong tháng:",
                        options=list(range(1, 32)),
                        index=min(now_dt.day - 1, 30),
                        format_func=lambda d: f"Ngày {d:02d} hàng tháng",
                        key=f"{storage_prefix}_repeat_day_select",
                    )
                with col_time:
                    monthly_time = st.time_input(
                        "Giờ gửi:",
                        value=default_dt.time(),
                        key=f"{storage_prefix}_monthly_time_input",
                    )

                target_dt = compute_next_monthly_run(repeat_day_val, monthly_time, from_dt=now_dt)
                st.info(
                    f"🔄 **Lịch định kỳ:** Sẽ gửi đợt đầu tiên lúc **{target_dt.strftime('%H:%M')} ngày {target_dt.strftime('%d/%m/%Y')}** "
                    f"và tự động lặp lại vào **ngày {repeat_day_val:02d}** mỗi tháng."
                )
                frequency_val = "monthly"

    if is_scheduled:
        schedule_btn_ph = st.empty()
        btn_schedule = schedule_btn_ph.button(
            "Đặt lịch gửi",
            type="primary",
            disabled=not (can_send_base and scheduled_valid),
            use_container_width=True,
            key=f"{storage_prefix}_btn_schedule",
        )
        if btn_schedule:
            schedule_btn_ph.button(
                "⏳ Đang lưu lịch hẹn...",
                disabled=True,
                use_container_width=True,
                key=f"{storage_prefix}_btn_schedule_active",
            )
            with st.spinner("⏳ Đang kiểm tra cấu hình và lưu lịch hẹn gửi email..."):
                valid_cfg, cfg_err = sender.validate_sender_config(is_test_mode=is_test_mode)
                if not valid_cfg:
                    st.error(cfg_err)
                else:
                    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
                    scheduled_csv_path = UPLOADS_DIR / f"scheduled_{storage_prefix}_{int(time.time())}.csv"
                    recipients_df.to_csv(scheduled_csv_path, index=False, encoding="utf-8-sig")
                    file_path = str(scheduled_csv_path)

                    campaign_prefix = type_cfg["campaign_prefix"]
                    if frequency_val == "monthly":
                        camp_title = f"{campaign_prefix} (Định kỳ ngày {repeat_day_val:02d} hàng tháng)"
                    elif frequency_val == "daily":
                        camp_title = f"{campaign_prefix} (Hàng ngày lúc {target_dt.strftime('%H:%M')})"
                    else:
                        camp_title = f"{campaign_prefix} (hẹn lúc {target_dt.strftime('%H:%M %d/%m')})"

                    custom_content_payload = json.dumps({"intro": intro_text, "body": email_body, "sign_off": email_sign_off}) if (email_body or email_sign_off) else intro_text

                    job_id = create_scheduled_job(
                        campaign_name=camp_title,
                        scheduled_time=target_dt.strftime("%Y-%m-%d %H:%M:%S"),
                        subject=email_subject,
                        additional_note=additional_note,
                        is_test=1 if is_test_mode else 0,
                        file_path=file_path,
                        attachments_json=json.dumps(attached_paths),
                        total_recipients=len(recipients_list),
                        email_type=type_cfg["key"],
                        frequency=frequency_val,
                        repeat_day=repeat_day_val,
                        custom_content=custom_content_payload,
                    )
                    if job_id:
                        if frequency_val == "monthly":
                            st.success(
                                f"Đã đặt lịch gửi định kỳ {len(recipients_list)} thư vào ngày {repeat_day_val:02d} hàng tháng "
                                f"(đợt đầu tiên lúc {target_dt.strftime('%H:%M')} ngày {target_dt.strftime('%d/%m/%Y')}). "
                                "Cần giữ ứng dụng đang chạy đến giờ gửi."
                            )
                        elif frequency_val == "daily":
                            st.success(
                                f"Đã đặt lịch tự động quét sinh nhật lúc {target_dt.strftime('%H:%M')} hàng ngày "
                                f"(đợt đầu tiên lúc {target_dt.strftime('%H:%M')} ngày {target_dt.strftime('%d/%m/%Y')}). "
                                "Cần giữ ứng dụng đang chạy đến giờ gửi."
                            )
                        else:
                            st.success(
                                f"Đã đặt lịch gửi {len(recipients_list)} thư lúc "
                                f"{target_dt.strftime('%H:%M')} ngày {target_dt.strftime('%d/%m/%Y')}. "
                                "Cần giữ ứng dụng đang chạy đến giờ gửi."
                            )
                        reset_pipeline_data(storage_prefix)
                        time.sleep(1.5)
                        st.rerun()
                    else:
                        st.error("Không thể lưu lịch hẹn giờ. Vui lòng thử lại!")
    else:
        cd_active_key = f"{storage_prefix}_countdown_active"
        cd_deadline_key = f"{storage_prefix}_countdown_deadline"
        cd_cancelled_key = f"{storage_prefix}_just_cancelled"
        exec_now_key = f"{storage_prefix}_execute_now"

        # Reset cờ đang gửi ở đầu mỗi lần render để tránh kẹt nút nếu phiên trước bị ngắt
        st.session_state["is_sending_active"] = False

        should_execute_send = st.session_state.pop(exec_now_key, False)
        is_counting_down = st.session_state.get(cd_active_key, False) and (not should_execute_send)
        remaining = (st.session_state.get(cd_deadline_key, 0.0) - time.time()) if is_counting_down else 0.0
        stop_label = f"Dừng ({max(1, int(remaining) + 1)}s)" if (is_counting_down and remaining > 0) else "Dừng"

        col_send, col_stop = st.columns([4, 1])
        with col_send:
            send_btn_ph = st.empty()
            btn_send = send_btn_ph.button(
                "⏳ Đang xử lý gửi thư..." if should_execute_send else f"Gửi {len(recipients_list)} thư ngay",
                type="primary" if not is_counting_down else "secondary",
                disabled=(not can_send_base) or is_counting_down or should_execute_send,
                use_container_width=True,
                key=f"{storage_prefix}_btn_send",
            )
        with col_stop:
            btn_stop = st.button(
                stop_label,
                type="primary" if is_counting_down else "secondary",
                disabled=not is_counting_down,
                use_container_width=True,
                key=f"{storage_prefix}_btn_stop",
            )

        if st.session_state.pop(cd_cancelled_key, False):
            st.warning("🛑 Đã hủy gửi chiến dịch! Chưa có email nào được gửi đi. Bạn có thể bấm Gửi lại bất cứ lúc nào.")

        if btn_stop and is_counting_down:
            st.session_state[cd_active_key] = False
            st.session_state.pop(cd_deadline_key, None)
            st.session_state[cd_cancelled_key] = True
            st.rerun()

        if btn_send:
            send_btn_ph.button(
                "⏳ Đang kiểm tra kết nối...",
                disabled=True,
                use_container_width=True,
                key=f"{storage_prefix}_btn_send_active",
            )
            with st.spinner("⏳ Đang kết nối máy chủ email và kiểm tra tài khoản..."):
                conn_ok, conn_err = sender.test_connection()
            if not conn_ok:
                st.error(conn_err)
            else:
                st.session_state[cd_active_key] = True
                st.session_state[cd_deadline_key] = time.time() + 5.0
                st.rerun()

        if is_counting_down:
            if remaining > 0:
                time.sleep(0.5)
                st.rerun()
            else:
                st.session_state[cd_active_key] = False
                st.session_state.pop(cd_deadline_key, None)
                st.session_state[exec_now_key] = True
                st.rerun()

        if should_execute_send:
            st.session_state["stop_sending_flag"] = False
            st.session_state["is_sending_active"] = True

            progress_bar = st.progress(0.0)
            status_label = st.empty()
            status_label.info(f"🚀 Bắt đầu gửi {len(recipients_list)} thư...")
            live_log = st.empty()
            logs_accum = []

            def progress_callback(cur, tot, target, status_str):
                if tot > 0:
                    progress_bar.progress(cur / tot)

                if "Thành công" in status_str:
                    short_status = "Đã gửi"
                elif "Bỏ qua" in status_str:
                    short_status = "Bỏ qua"
                elif "Thất bại" in status_str or "Lỗi" in status_str:
                    short_status = "Lỗi"
                else:
                    short_status = "Đã gửi"

                status_label.write(f"Tiến độ: **{cur}/{tot}** | {target}: {short_status}")
                logs_accum.append(f"[{time.strftime('%H:%M:%S')}] {target}: {short_status}")
                live_log.text_area("Nhật ký gửi:", value="\n".join(logs_accum[-8:]), height=140)

            def stop_check_callback():
                return st.session_state.get("stop_sending_flag", False)

            manager = CampaignManager(sender)
            campaign_prefix = type_cfg["campaign_prefix"]
            if campaign_prefix.endswith("-"):
                campaign_name = f"{campaign_prefix} {time.strftime('%d/%m/%Y %H:%M')}"
            else:
                campaign_name = f"{campaign_prefix} ({time.strftime('%d/%m/%Y %H:%M')})"

            try:
                res = manager.run_campaign(
                    campaign_name=campaign_name,
                    subject_template=email_subject,
                    content_template="",
                    recipients=recipients_list,
                    email_col="email",
                    name_col="name",
                    is_html=True,
                    attachments=attached_paths,
                    is_test_mode=is_test_mode,
                    delay_seconds=1.0,
                    progress_callback=progress_callback,
                    stop_check_callback=stop_check_callback,
                    template_key=type_cfg["key"],
                    intro_text=intro_text,
                    additional_note=additional_note,
                    message_body=email_body,
                    sign_off=email_sign_off,
                )

                progress_bar.progress(1.0)

                if res.get("early_stopped_msg"):
                    st.warning(
                        f"Đã dừng gửi do lỗi kết nối: {res.get('early_stopped_msg')}. "
                        f"Đã gửi {res['success']}/{len(recipients_list)} thư thành công."
                    )
                else:
                    st.success(f"Đã gửi {res['success']}/{len(recipients_list)} thư thành công.")

                # Làm sạch dữ liệu form sau khi gửi xong
                reset_pipeline_data(storage_prefix)
                time.sleep(2)
                st.rerun()

            except Exception as exc:
                st.error(f"Lỗi: {exc}")
            finally:
                st.session_state["is_sending_active"] = False


# =============================================================================
# HÀM DÙNG CHUNG 4: LỊCH ĐÃ ĐẶT (ĐANG CHỜ)
# =============================================================================

def render_scheduled_jobs_section():
    """Hiển thị danh sách lịch hẹn giờ đang chờ dưới dạng danh sách/bảng gọn gàng."""
    pending_jobs = get_pending_scheduled_jobs()
    if not pending_jobs:
        st.info("Chưa có lịch gửi email nào")
        return

    st.write(f"Đang có **{len(pending_jobs)}** lịch hẹn chờ gửi:")

    for job in pending_jobs:
        with st.container(border=True):
            col_info, col_cancel = st.columns([5, 1])
            with col_info:
                try:
                    dt_obj = datetime.strptime(job["scheduled_time"], "%Y-%m-%d %H:%M:%S")
                    time_display = f"{dt_obj.strftime('%H:%M')} ngày {dt_obj.strftime('%d/%m/%Y')}"
                except Exception:
                    time_display = job["scheduled_time"]

                mode_label = "Thử nghiệm" if job.get("is_test") == 1 else "Gửi thật"
                etype = job.get("email_type") or "diem"
                if etype in EMAIL_TYPE_CONFIGS:
                    type_label = EMAIL_TYPE_CONFIGS[etype]["title"]
                elif etype == "nam_moi":
                    type_label = "Chúc mừng năm mới"
                elif etype == "lich_hoc":
                    type_label = "Thông báo lịch học"
                elif etype == "bao_cao":
                    type_label = "Báo cáo định kỳ"
                elif etype == "thanh_toan":
                    type_label = "Nhắc hạn thanh toán"
                else:
                    type_label = "Điểm"

                subj_display = job.get("subject") or "(Không có tiêu đề)"
                freq = job.get("frequency") or "once"
                rep_day = job.get("repeat_day")
                if freq == "monthly":
                    rep_day_str = f"ngày {rep_day:02d}" if rep_day else "hàng tháng"
                    freq_badge = f"🔄 Định kỳ ({rep_day_str})"
                    time_title = f"🕒 **Đợt gửi tới:** {time_display}"
                elif freq == "daily":
                    freq_badge = "🎂 Hàng ngày (tự động quét)"
                    time_title = f"🕒 **Đợt gửi tới:** {time_display}"
                else:
                    freq_badge = "Một lần"
                    time_title = f"🕒 **Thời gian gửi:** {time_display}"

                st.write(time_title)
                st.write(
                    f"Tần suất: **{freq_badge}** | "
                    f"Loại thư: **{type_label}** | "
                    f"Số lượng: **{job.get('total_recipients', 0)}** người nhận | "
                    f"Chế độ: **{mode_label}** | "
                    f"Trạng thái: **Đang chờ gửi**"
                )
                st.caption(f"Tiêu đề: {subj_display}")
            with col_cancel:
                if st.button("Hủy lịch", key=f"cancel_job_{job['id']}", use_container_width=True):
                    cancel_scheduled_job(job["id"])
                    st.rerun()


# =============================================================================
# HÀM ĐIỀU PHỐI CHUNG CHO MỌI LOẠI THƯ (GỘP TỪ 5 HÀM CŨ)
# =============================================================================

def render_email_pipeline(type_key: str):
    """
    Hàm điều phối chung duy nhất cho cả 5 loại email dựa trên cấu hình EMAIL_TYPE_CONFIGS.
    """
    norm_key = normalize_email_type(type_key)
    type_cfg = EMAIL_TYPE_CONFIGS[norm_key]
    storage_prefix = type_cfg["key"]

    valid_df, column_mapping, has_valid_data = render_recipient_upload_section(
        storage_prefix=storage_prefix,
        display_columns=type_cfg["display_columns"],
        initial_caption=type_cfg["initial_caption"],
        uploader_label=type_cfg["uploader_label"],
        recipient_singular=type_cfg["recipient_singular"],
    )

    if has_valid_data:
        email_subj, intro_val, add_note, att_paths, email_body, email_sign_off = render_email_content_section(
            recipients_df=valid_df,
            type_cfg=type_cfg,
            storage_prefix=storage_prefix,
            column_mapping=column_mapping,
        )

        render_send_section(
            recipients_df=valid_df,
            type_cfg=type_cfg,
            email_subject=email_subj,
            intro_text=intro_val,
            additional_note=add_note,
            attached_paths=att_paths,
            storage_prefix=storage_prefix,
            allow_schedule=True,
            email_body=email_body,
            email_sign_off=email_sign_off,
        )


# =============================================================================
# BỐ CỤC CHÍNH CỦA TRANG VỚI 2 TAB RIÊNG BIỆT
# =============================================================================

# Đếm số lịch đang chờ để hiển thị nhãn tab trực quan
pending_jobs_list = get_pending_scheduled_jobs()
pending_count = len(pending_jobs_list)
tab2_label = f"🕒 Lịch đã đặt ({pending_count})" if pending_count > 0 else "🕒 Lịch đã đặt"

tab_send, tab_scheduled = st.tabs(["✉️ Soạn & Gửi thư", tab2_label])

with tab_send:
    email_type = st.selectbox(
        "Bạn muốn gửi gì?",
        options=[
            "Gửi thông báo chung",
            "Gửi điểm",
            "Gửi chúc mừng năm mới",
            "Thông báo lịch học",
            "Gửi báo cáo định kỳ",
            "Nhắc hạn thanh toán",
            "Gửi chúc mừng sinh nhật",
        ],
        index=0,
        key="email_type",
    )
    render_email_pipeline(email_type)

with tab_scheduled:
    render_scheduled_jobs_section()
