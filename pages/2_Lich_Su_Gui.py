"""
Trang Lịch Sử Gửi Thư & Quản Lý Nhật Ký
- Quản lý lịch sử các chiến dịch gửi thông báo điểm.
- Tra cứu chi tiết từng email, xem chi tiết kỹ thuật cho email lỗi.
- Hỗ trợ gửi lại (retry) các email gửi thất bại.
"""

import streamlit as st
import pandas as pd
from typing import List, Dict, Any

from database.models import (
    get_all_campaigns,
    get_email_logs,
    delete_campaign,
    get_campaign,
    record_email_log,
)
from modules.email_sender import EmailSender
from modules.email_template import EmailTemplateManager
from config.settings import get_smtp_config

def simplify_error_reason(err_raw: str) -> str:
    """Chuyển thông báo lỗi kỹ thuật sang câu tiếng Việt ngắn gọn, dễ hiểu cho người dùng."""
    if not err_raw:
        return "Không rõ nguyên nhân"
    e = str(err_raw).lower()
    if "recipientsrefused" in e or "550" in e or "mailbox unavailable" in e:
        return "Địa chỉ email không tồn tại hoặc bị từ chối"
    if "authenticationerror" in e or "535" in e:
        return "Lỗi xác thực tài khoản gửi thư (sai mật khẩu)"
    if "timeout" in e:
        return "Máy chủ phản hồi quá lâu (hết thời gian chờ)"
    if "serverdisconnected" in e or "connection" in e or "brokenpipe" in e:
        return "Mất kết nối mạng tới máy chủ email"
    if "501" in e or "syntax" in e:
        return "Địa chỉ email sai định dạng"
    if "senderconfigerror" in e:
        return "Cấu hình gửi thư chưa hoàn tất"
    # Nếu trong lỗi đã có câu thân thiện
    for phrase in [
        "Địa chỉ email không nhận được thư",
        "Máy chủ phản hồi quá lâu",
        "Không kết nối được máy chủ",
        "Sai email hoặc Mật khẩu ứng dụng",
    ]:
        if phrase.lower() in e:
            return phrase
    return "Gửi không thành công (lỗi mạng hoặc máy chủ từ chối)"


st.set_page_config(page_title="Lịch Sử Gửi - Email Pipeline", page_icon="📜", layout="wide")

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

with st.sidebar:
    st.title("Email Pipeline")
    try:
        st.page_link("app.py", label="Tổng quan", icon="🏠")
        st.page_link("pages/1_Gui_Mail.py", label="Gửi thư", icon="✉️")
        st.page_link("pages/2_Lich_Su_Gui.py", label="Lịch sử gửi", icon="📜")
    except Exception:
        pass

st.title("📜 Lịch Sử Gửi Thư & Quản Lý Nhật Ký")

campaigns = get_all_campaigns()

if not campaigns:
    st.info("ℹ️ Hiện tại chưa có lịch sử chiến dịch nào được lưu trữ.")
else:
    # PHẦN 1: CHỌN CHIẾN DỊCH & BỘ LỌC
    col_sel, col_stat, col_srch = st.columns([2, 1, 1])

    with col_sel:
        campaign_options = {"0": "--- Tất cả các chiến dịch ---"}
        for c in campaigns:
            mode_tag = "[TEST]" if c["is_test"] == 1 else "[LIVE]"
            campaign_options[str(c["id"])] = f"#{c['id']} {mode_tag} {c['name']} ({c['created_at']})"

        selected_camp_str = st.selectbox(
            "Chọn chiến dịch để xem chi tiết:",
            options=list(campaign_options.keys()),
            format_func=lambda k: campaign_options[k],
            key="hist_camp_select",
        )
        selected_camp_id = int(selected_camp_str) if selected_camp_str != "0" else None

    with col_stat:
        status_filter = st.selectbox(
            "Lọc theo trạng thái:",
            options=["Tất cả", "success", "failed", "skipped"],
            format_func=lambda s: {
                "Tất cả": "Tất cả trạng thái",
                "success": "✅ Thành công",
                "failed": "❌ Thất bại",
                "skipped": "⏩ Bỏ qua",
            }.get(s, s),
            key="hist_status_select",
        )

    with col_srch:
        search_keyword = st.text_input("🔍 Tìm email hoặc tên:", placeholder="Nhập từ khóa...", key="hist_srch_kw")

    # Lấy dữ liệu logs từ SQLite
    logs = get_email_logs(
        campaign_id=selected_camp_id,
        status=status_filter if status_filter != "Tất cả" else None,
        search_keyword=search_keyword,
    )

    # Hiển thị thông tin chiến dịch đang chọn
    if selected_camp_id:
        camp_detail = get_campaign(selected_camp_id)
        if camp_detail:
            st.divider()
            st.subheader(f"📌 Chi tiết chiến dịch: {camp_detail['name']}")

            info_c1, info_c2, info_c3, info_c4 = st.columns(4)
            with info_c1:
                st.write(f"• **Chế độ:** `{'Gửi thử' if camp_detail['is_test'] else 'Gửi thật'}`")
                st.write(f"• **Trạng thái:** `{camp_detail['status']}`")
            with info_c2:
                st.write(f"• **Tiêu đề:** `{camp_detail['subject']}`")
                st.write(f"• **Người nhận:** `{camp_detail['total_recipients']}`")
            with info_c3:
                st.write(f"• **Thời gian tạo:** `{camp_detail['created_at']}`")
                st.write(f"• **Hoàn tất:** `{camp_detail['completed_at'] or 'Chưa hoàn tất'}`")
            with info_c4:
                if st.button("🗑️ Xóa chiến dịch này", help="Xóa hoàn toàn chiến dịch và nhật ký khỏi SQLite", key=f"del_camp_{selected_camp_id}"):
                    delete_campaign(selected_camp_id)
                    st.success("Đã xóa chiến dịch thành công!")
                    st.rerun()

    # PHẦN 2: CHỨC NĂNG GỬI LẠI EMAIL THẤT BẠI
    if selected_camp_id:
        failed_logs = get_email_logs(campaign_id=selected_camp_id, status="failed")

        if failed_logs:
            st.divider()
            st.warning(f"⚠️ Có **{len(failed_logs)}** email bị gửi thất bại trong chiến dịch này.")

            col_retry_btn, _ = st.columns([1, 2])
            with col_retry_btn:
                if st.button(f"🔄 Gửi lại {len(failed_logs)} email thất bại ngay", type="primary", key="btn_retry_failed"):
                    smtp_cfg = get_smtp_config()
                    sender = EmailSender(smtp_cfg)
                    template_manager = EmailTemplateManager()

                    camp = get_campaign(selected_camp_id)
                    subject_template = camp["subject"] if camp else "Thông báo kết quả học tập"
                    content_template = camp.get("content") or "<p>Kính gửi quý sinh viên, hệ thống xin gửi lại thông báo kết quả học tập.</p>"
                    is_html_mode = bool(camp.get("is_html", 1)) if camp else True
                    is_test = bool(camp["is_test"]) if camp else True

                    retry_success = 0
                    retry_failed = 0

                    progress_bar = st.progress(0.0)

                    for idx, item in enumerate(failed_logs):
                        rec_email = item["recipient_email"]
                        rec_name = item["recipient_name"] or rec_email
                        context = {"email": rec_email, "name": rec_name}

                        try:
                            rendered_subj = template_manager.render(subject_template, context)
                            rendered_content = template_manager.render(content_template, context)
                        except Exception:
                            rendered_subj = subject_template
                            rendered_content = content_template

                        res_send = sender.send_single_email(
                            recipient_email=rec_email,
                            recipient_name=rec_name,
                            subject=rendered_subj,
                            content=rendered_content,
                            is_html=is_html_mode,
                            is_test_mode=is_test,
                        )
                        sent_ok = res_send[0]
                        err_detail = res_send[2] if len(res_send) == 3 else res_send[1]

                        if sent_ok:
                            retry_success += 1
                            record_email_log(selected_camp_id, rec_email, rec_name, "success")
                        else:
                            retry_failed += 1
                            record_email_log(selected_camp_id, rec_email, rec_name, "failed", err_detail)

                        progress_bar.progress((idx + 1) / len(failed_logs))

                    st.success(f"Hoàn thành gửi lại! Thành công: {retry_success} | Thất bại: {retry_failed}")
                    st.rerun()

    # PHẦN 3: BẢNG NHẬT KÝ CHI TIẾT
    st.divider()
    st.subheader(f"📋 Bảng nhật ký ({len(logs)} bản ghi)")

    if not logs:
        st.info("Không có bản ghi nào phù hợp với bộ lọc tìm kiếm.")
    else:
        logs_df = pd.DataFrame(logs)

        display_cols_main = {
            "campaign_name": "Tên chiến dịch",
            "recipient_name": "Tên người nhận",
            "recipient_email": "Địa chỉ email",
            "status": "Trạng thái",
            "sent_at": "Thời gian gửi",
        }
        avail_cols_main = [c for c in display_cols_main.keys() if c in logs_df.columns]
        df_view = logs_df[avail_cols_main].rename(columns=display_cols_main)
        df_view["Trạng thái"] = df_view["Trạng thái"].apply(
            lambda s: "✅ Thành công" if s == "success" else "❌ Thất bại" if s == "failed" else "⏩ Bỏ qua"
        )
        st.dataframe(df_view, use_container_width=True, hide_index=True)

        failed_df = logs_df[logs_df["status"] == "failed"] if "status" in logs_df.columns else pd.DataFrame()
        if not failed_df.empty and "error_message" in failed_df.columns:
            with st.expander("⚠️ Danh sách email gửi thất bại & Lý do"):
                failed_view = failed_df.copy()
                failed_view["Lý do thất bại"] = failed_view["error_message"].apply(simplify_error_reason)
                col_rename = {
                    "recipient_name": "Tên người nhận",
                    "recipient_email": "Địa chỉ email",
                    "Lý do thất bại": "Lý do",
                    "sent_at": "Thời gian",
                }
                avail_show = [c for c in col_rename.keys() if c in failed_view.columns]
                st.dataframe(failed_view[avail_show].rename(columns=col_rename), use_container_width=True, hide_index=True)
