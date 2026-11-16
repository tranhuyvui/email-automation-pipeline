"""
Hệ thống Tự động Gửi Email Cá nhân hóa từ dữ liệu Excel/CSV
Trang chủ: Bảng điều khiển và Thống kê tổng quan
"""

import streamlit as st
import pandas as pd
from config.settings import get_smtp_config
from database.db import init_db
from database.models import get_dashboard_summary, get_all_campaigns

st.set_page_config(
    page_title="Trang Chủ - Email Automation",
    page_icon="🏠",
    layout="wide",
)

init_db()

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

# Sidebar
with st.sidebar:
    st.title("✉️ Email Pipeline")
    st.page_link("app.py", label="Tổng quan", icon="🏠")
    st.page_link("pages/1_Gui_Mail.py", label="Gửi thư", icon="✉️")
    st.page_link("pages/2_Lich_Su_Gui.py", label="Lịch sử gửi", icon="📜")

# Tiêu đề
st.title("🏠 Bảng Điều Khiển")

# Thống kê
summary = get_dashboard_summary()
campaigns = get_all_campaigns()

m1, m2, m3, m4, m5 = st.columns(5)
with m1: st.metric("Tổng chiến dịch", summary["total_campaigns"])
with m2: st.metric("Tổng email", summary["total_emails"])
with m3: st.metric("Thành công", summary["success_count"])
with m4: st.metric("Thất bại", summary["failed_count"])
with m5: st.metric("Bỏ qua", summary["skipped_count"])

if summary["total_campaigns"] > 0:
    st.divider()
    col_c1, col_c2 = st.columns([1, 1])

    with col_c1:
        st.subheader("Trạng thái gửi")
        c_data = pd.DataFrame({
            "Trạng thái": ["Thành công", "Thất bại", "Bỏ qua"],
            "Số lượng": [summary["success_count"], summary["failed_count"], summary["skipped_count"]],
        })
        c_data = c_data[c_data["Số lượng"] > 0]
        if not c_data.empty:
            st.bar_chart(c_data.set_index("Trạng thái"))

    with col_c2:
        st.subheader("Tỷ lệ thành công")
        total_delivered = summary["success_count"] + summary["failed_count"]
        if total_delivered > 0:
            rate = (summary["success_count"] / total_delivered) * 100
            st.progress(rate / 100)
            st.write(f"Đạt: **{rate:.1f}%** ({summary['success_count']}/{total_delivered})")

    st.divider()
    st.subheader("Chiến dịch gần đây")
    camp_df = pd.DataFrame(campaigns)
    view_df = pd.DataFrame({
        "Mã": camp_df["id"],
        "Tên": camp_df["name"],
        "Tiêu đề": camp_df["subject"],
        "Người nhận": camp_df["total_recipients"],
        "Chế độ": camp_df["is_test"].apply(lambda x: "Test" if x == 1 else "Live"),
        "Trạng thái": camp_df["status"],
        "Thành công": camp_df["success_count"],
        "Thất bại": camp_df["failed_count"],
        "Thời gian": camp_df["created_at"],
    })
    st.dataframe(view_df, use_container_width=True, hide_index=True)
