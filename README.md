# DỰ ÁN A4: HỆ THỐNG TỰ ĐỘNG GỬI EMAIL CÁ NHÂN HÓA TỪ DỮ LIỆU EXCEL/CSV

> **Học phần:** COMP1804 – Lập trình Python  
> **Tên đề tài:** Xây dựng ứng dụng tự động gửi email cá nhân hóa từ dữ liệu Excel/CSV bằng Python  
> **Ngôn ngữ & Nền tảng:** Python 3.10+, Streamlit, SQLite, Gmail SMTP  

---

## 1. GIỚI THIỆU VÀ MỤC TIÊU ĐỀ TÀI

Ứng dụng **Email Automation Pipeline** được xây dựng nhằm giải quyết bài toán gửi thông báo hàng loạt nhưng vẫn đảm bảo tính **cá nhân hóa cao độ**, độ tin cậy, an toàn bảo mật và khả năng quản lý nhật ký tập trung. 

Hệ thống được thiết kế theo mô hình kiến trúc mô-đun hóa (modular architecture) trong Python, tích hợp giao diện người dùng hiện đại bằng **Streamlit**, quản lý dữ liệu bảng tính bằng **Pandas/OpenPyXL**, tạo mẫu thư động qua **Jinja2**, kết nối gửi thư an toàn qua **Gmail SMTP (STARTTLS)** và lưu trữ toàn bộ lịch sử gửi vào **SQLite** với cơ chế chống gửi trùng lặp tuyệt đối.

### Mục tiêu đạt được:
- Xây dựng giải pháp hoàn chỉnh từ khâu nhập liệu, kiểm tra dữ liệu, lọc đối tượng, soạn thảo template, gửi thư và lưu vết.
- Đáp ứng đầy đủ **10 yêu cầu cốt lõi** trong đề bài học phần COMP1804.
- Đảm bảo người mới học Python có thể dễ dàng tiếp cận, đọc hiểu và giải thích được mã nguồn.

---

## 2. DANH SÁCH 10 CHỨC NĂNG CỐT LÕI

| STT | Chức năng | Mô tả chi tiết |
|:---:|:---|:---|
| **1** | **Đọc danh sách từ Excel/CSV** | Hỗ trợ file `.xlsx`, `.xls`, `.csv`. Tự động nhận diện cột email, họ tên; xử lý giá trị NaN; kiểm tra file rỗng; cung cấp file mẫu `sample_data.xlsx` và `sample_data.csv` (18 sinh viên) và cho phép tải dữ liệu đã làm sạch. |
| **2** | **Kiểm tra dữ liệu Email (Regex)** | Sử dụng biểu thức chính quy Regex RFC 5322 chuẩn kết hợp làm sạch khoảng trắng. Phân loại dữ liệu thành: Hợp lệ, Lỗi cú pháp/trống, Trùng lặp. Thống kê trực quan và cho phép xuất file báo cáo lỗi chi tiết. |
| **3** | **Xác định đúng đối tượng (Bộ lọc)** | Cho phép lọc theo nhiều điều kiện kết hợp (Lớp, Điểm số, Môn học, Trạng thái...) với các toán tử `==`, `!=`, `>`, `>=`, `<`, `<=`, `contains`, `not contains`. Tùy chọn chỉ lấy email hợp lệ và loại bỏ trùng lặp. |
| **4** | **Cá nhân hóa nội dung (Jinja2)** | Soạn tiêu đề và nội dung email bằng Jinja2 với các biến `{{ ten_cot }}`. Tự động kiểm tra và cảnh báo nếu có biến không tồn tại trong dữ liệu. Cung cấp sẵn các mẫu thư thông báo kết quả học tập, nhắc nhở học vụ (HTML & Plain text). Xem trước nội dung theo từng sinh viên cụ thể. |
| **5** | **Gửi email tự động (smtplib)** | Kết nối SMTP Gmail (Port 587, STARTTLS). Gửi thư riêng biệt cho từng người (không dùng CC/BCC chung). Hiển thị thanh tiến trình trực tiếp, hỗ trợ dừng khẩn cấp và có độ trễ an toàn (delay) giữa các lượt gửi. |
| **6** | **Đính kèm tệp tin** | Cho phép tải lên và gửi kèm nhiều tệp tin (`.pdf`, `.docx`, `.xlsx`, `.csv`, `.png`, `.jpg`, `.txt`). Hiển thị kích thước, kiểm tra giới hạn dung lượng và đóng gói chuẩn MIMEBase với Base64 encoding. |
| **7** | **Chống gửi email trùng lặp** | Cơ chế chống gửi lặp bằng cơ sở dữ liệu SQLite: Thiết lập ràng buộc `UNIQUE(campaign_id, recipient_email)`. Nếu email đã gửi thành công trong cùng chiến dịch thì tự động bỏ qua (`skipped`); nếu thất bại cho phép gửi lại; tạo chiến dịch mới cho phép gửi lại bình thường. |
| **8** | **Ghi nhật ký trạng thái (SQLite)** | Tự động khởi tạo database `email_history.db` với 2 bảng `campaigns` và `email_logs`. Sử dụng parameterized queries (`?`) chống SQL Injection. Cập nhật trạng thái từng email ngay sau khi gửi (không đợi gửi xong cả mẻ). |
| **9** | **Xử lý ngoại lệ & Gửi lại lỗi** | Xử lý biệt lập lỗi của từng người nhận: lỗi của một người không làm gián đoạn toàn bộ chiến dịch. Phân loại lỗi mạng, xác thực, cú pháp; cung cấp nút chức năng "Gửi lại các email thất bại" trực tiếp từ giao diện. |
| **10** | **Chế độ Thử nghiệm (Test Mode)** | **Test Mode là chế độ mặc định:** Chuyển hướng 100% email về địa chỉ `TEST_EMAIL` cấu hình trước, tiêu đề gắn tiền tố `[TEST]`, nội dung gắn banner giải thích rõ ràng, bảo vệ tuyệt đối không gửi nhầm tới email thật. **Live Mode:** Cảnh báo nổi bật và bắt buộc người dùng tích vào ô xác nhận trước khi phát thư thật. |

---

## 3. CÔNG NGHỆ BẮT BUỘC SỬ DỤNG

- **Python 3.10+**: Ngôn ngữ lập trình chính.
- **Streamlit**: Xây dựng giao diện web đa trang (Multi-page App), tương tác thời gian thực.
- **Pandas**: Đọc, xử lý, lọc DataFrame và làm sạch dữ liệu.
- **OpenPyXL**: Đọc và ghi các tệp bảng tính định dạng Microsoft Excel `.xlsx`.
- **SQLite (sqlite3)**: Hệ quản trị cơ sở dữ liệu nhúng sẵn trong Python, không cần cài server.
- **smtplib & email.mime**: Xây dựng gói tin MIME và kết nối giao thức SMTP Gmail.
- **re (Regular Expressions)**: Kiểm tra cấu trúc địa chỉ email.
- **datetime**: Xử lý dấu thời gian (timestamps) cho chiến dịch và nhật ký gửi.
- **Jinja2**: Trình biên dịch nội dung thư cá nhân hóa động.
- **python-dotenv**: Nạp và lưu biến môi trường bảo mật từ file `.env`.

*Cam kết không sử dụng: Docker, PostgreSQL, MySQL, Redis, FastAPI, Django, Flask, React, Vue, LangChain, Machine Learning, dịch vụ gửi thư trả phí.*

---

## 4. CẤU TRÚC THƯ MỤC DỰ ÁN

```text
email_automation_pipeline/
│
├── app.py                     # Entry point chính của ứng dụng Streamlit
│
├── config/
│   ├── __init__.py
│   └── settings.py            # Quản lý đường dẫn, biến môi trường, bảo mật thông tin
│
├── modules/
│   ├── __init__.py
│   ├── data_handler.py        # Đọc/làm sạch Excel/CSV, tự tạo dữ liệu mẫu, xuất file
│   ├── email_validator.py     # Lớp EmailValidator kiểm tra Regex RFC 5322 & trùng lặp
│   ├── recipient_filter.py    # Bộ lọc người nhận linh hoạt đa điều kiện (AND logic)
│   ├── email_template.py      # Jinja2 Template Manager, kiểm tra biến, mẫu dựng sẵn
│   ├── email_sender.py        # Lớp EmailSender quản lý kết nối SMTP Gmail, STARTTLS, MIME
│   ├── attachment.py          # Quản lý file đính kèm, kiểm tra kích thước & MIMEBase
│   └── campaign_manager.py    # Điều phối chiến dịch, chống gửi trùng, gọi callback tiến trình
│
├── database/
│   ├── __init__.py
│   ├── db.py                  # Khởi tạo SQLite, Context Manager quản lý kết nối
│   ├── models.py              # Thao tác CRUD bảng campaigns & email_logs, parameterized query
│   └── email_history.db       # Tệp cơ sở dữ liệu SQLite (tự động tạo khi chạy)
│
├── templates/                 # Các mẫu email HTML và Plain text dựng sẵn
│   ├── academic_result.html   # Gửi điểm (HTML)
│   ├── academic_result.txt    # Gửi điểm (Text)
│   ├── new_year.html          # Chúc mừng năm mới (HTML)
│   ├── new_year.txt           # Chúc mừng năm mới (Text)
│   ├── schedule_notice.html   # Thông báo lịch học (HTML)
│   ├── schedule_notice.txt    # Thông báo lịch học (Text)
│   ├── periodic_report.html   # Báo cáo định kỳ (HTML)
│   ├── periodic_report.txt    # Báo cáo định kỳ (Text)
│   ├── payment_reminder.html  # Nhắc nợ / học phí (HTML)
│   ├── payment_reminder.txt   # Nhắc nợ / học phí (Text)
│   ├── birthday.html          # Chúc mừng sinh nhật (HTML)
│   ├── birthday.txt           # Chúc mừng sinh nhật (Text)
│   ├── general_notice.html    # Thông báo chung tùy biến (HTML)
│   └── general_notice.txt     # Thông báo chung tùy biến (Text)
│
├── pages/
│   ├── 1_Gui_Mail.py          # Soạn & Gửi 7 loại thư, đính kèm, hẹn giờ / định kỳ
│   └── 2_Lich_Su_Gui.py       # Tra cứu lịch sử chiến dịch, nhật ký chi tiết, gửi lại lỗi
│
├── sample_data/               # Thư mục chứa file mẫu Excel (.xlsx) & .csv cho cả 7 loại thư
│   ├── sample_grade.xlsx / .csv
│   ├── sample_ny.xlsx / .csv
│   ├── sample_schedule.xlsx / .csv
│   ├── sample_report.xlsx / .csv
│   ├── sample_payment.xlsx / .csv
│   ├── sample_birthday.xlsx / .csv
│   └── sample_notice.xlsx / .csv
│
├── uploads/                   # Thư mục lưu dữ liệu danh sách tải lên
├── attachments/               # Thư mục lưu tệp đính kèm khi gửi thư
├── logs/                      # Thư mục nhật ký hệ thống
├── tests/                     # Bộ kiểm thử tự động toàn diện (30 test cases)
│   ├── test_automation.py
│   └── test_audit_fixes.py
│
├── MailHog.exe                # Máy chủ SMTP giả lập chạy cục bộ (tùy chọn)
├── .env.example               # File cấu hình môi trường mẫu
├── .gitignore                 # Chặn commit tệp nhạy cảm và cơ sở dữ liệu
├── requirements.txt           # Danh mục thư viện Python phụ thuộc
└── README.md                  # Tài liệu hướng dẫn sử dụng chi tiết
```

---

## 5. HƯỚNG DẪN CÀI ĐẶT VÀ CHẠY ỨNG DỤNG TRÊN WINDOWS

### Bước 1: Mở Terminal PowerShell tại thư mục dự án vừa clone
```powershell
cd email_automation_pipeline
```

### Bước 2: Tạo và kích hoạt môi trường ảo (Khuyến nghị)
```powershell
python -m venv venv
venv\Scripts\activate
```

### Bước 3: Cài đặt các thư viện cần thiết
```powershell
pip install -r requirements.txt
```

### Bước 4: Thiết lập file môi trường `.env`
Sao chép tệp mẫu `.env.example` thành `.env`:
```powershell
Copy-Item .env.example .env
```
Mở file `.env` bằng trình soạn thảo và điền các thông tin:
- `SMTP_MODE`: `gmail` (mặc định gửi thật) hoặc `mailhog` (chạy thử cục bộ).
- `SMTP_HOST`: `smtp.gmail.com` (mặc định cổng `587`) hoặc `localhost` (MailHog cổng `1025`).
- `SMTP_PORT`: `587` (hoặc `1025` nếu dùng MailHog).
- `SMTP_EMAIL`: Địa chỉ Gmail của bạn (hoặc để trống nếu dùng MailHog, hệ thống tự đặt `test@localhost`).
- `SMTP_PASSWORD`: Mật khẩu ứng dụng 16 chữ cái do Google cấp (MailHog không cần).
- `TEST_EMAIL`: Địa chỉ email nhận thử nghiệm trong chế độ Test Mode.
*(Sau khi điền hoặc thay đổi file `.env`, hãy khởi động lại ứng dụng để áp dụng cấu hình).*

### Bước 5: Chạy ứng dụng Streamlit
```powershell
streamlit run app.py
```
Ứng dụng sẽ tự động mở trên trình duyệt tại địa chỉ mặc định: `http://localhost:8501`.

---

## 6. HƯỚNG DẪN CẤU HÌNH GMAIL SMTP & TẠO APP PASSWORD

Để gửi email qua Python bằng tài khoản Gmail của bạn mà không bị Google từ chối kết nối:

1. **Bước 1:** Đăng nhập vào tài khoản Google tại: [https://myaccount.google.com](https://myaccount.google.com)
2. **Bước 2:** Chọn tab **Bảo mật (Security)** ở danh mục bên trái.
3. **Bước 3:** Bật tính năng **Xác minh 2 bước (2-Step Verification)** (bắt buộc).
4. **Bước 4:** Truy cập trực tiếp đường link tạo Mật khẩu ứng dụng: [https://myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
5. **Bước 5:** Đặt tên ứng dụng (Ví dụ: `Email Pipeline A4`), rồi nhấn nút **Tạo (Create)**.
6. **Bước 6:** Google sẽ cấp một mật khẩu gồm **16 chữ cái** (dạng `xxxx xxxx xxxx xxxx`).
7. **Bước 7:** Mở file `.env` trong thư mục dự án và điền:
   - `SMTP_MODE=gmail`
   - `SMTP_HOST=smtp.gmail.com`
   - `SMTP_PORT=587`
   - `SMTP_EMAIL=your_email@gmail.com`
   - `SMTP_PASSWORD=xxxx xxxx xxxx xxxx` (dán chuỗi 16 chữ cái trên vào)
   - `TEST_EMAIL=your_test_email@example.com`
8. Khởi động lại ứng dụng (`streamlit run app.py`). Ứng dụng sẽ tự động kiểm tra xác thực trước khi gửi thư.

---

### Chạy thử với MailHog (Thử nghiệm cục bộ không cần Gmail & không cần Internet)

Nếu muốn thử nghiệm gửi email hoàn toàn trên máy mà không cần tài khoản Gmail hay kết nối Internet:
1. **Bước 1:** Nhấp đúp mở file `MailHog.exe` có sẵn ngay trong thư mục dự án (hoặc chạy lệnh `.\MailHog.exe` trên PowerShell).
   *(Đối với máy macOS hoặc Linux, bạn có thể tải bản tương ứng từ: [https://github.com/mailhog/MailHog/releases](https://github.com/mailhog/MailHog/releases) hoặc dùng `brew install mailhog`).*
2. **Bước 2:** Mở file `.env` và đặt chế độ:
   ```env
   SMTP_MODE=mailhog
   ```
   *(Không cần điền mật khẩu hay tài khoản gì thêm).*
3. **Bước 3:** Khởi động ứng dụng Streamlit (`streamlit run app.py`) và thực hiện gửi thư từ giao diện.
4. **Bước 4:** Mở trình duyệt truy cập: **[http://localhost:8025](http://localhost:8025)** để xem toàn bộ thư đã gửi trong hòm thư ảo.

*> **Lưu ý:** Chế độ mặc định của dự án là `gmail` để phục vụ gửi email thực tế; chế độ `mailhog` chỉ bật khi bạn cấu hình tường minh `SMTP_MODE=mailhog` trong file `.env`.*

---

## 7. QUY TRÌNH SỬ DỤNG ỨNG DỤNG TỪNG BƯỚC

### Bước 1: Chọn loại thư và nạp danh sách (Trang `Gửi thư`)
- Chọn 1 trong **7 loại email** phù hợp nhu cầu:
  1. **Gửi điểm**: Tự động gộp nhiều môn của 1 sinh viên vào 1 thư, hiển thị bảng điểm trực quan.
  2. **Gửi chúc mừng năm mới**: Thư chúc Tết ấm áp, cá nhân hóa tên người nhận.
  3. **Thông báo lịch học**: Bảng lịch học, phòng học, giảng viên phụ trách.
  4. **Gửi báo cáo định kỳ**: Tự động hỗ trợ chu kỳ lặp hàng tháng.
  5. **Nhắc hạn thanh toán**: Cảnh báo số tiền và thời hạn thanh toán.
  6. **Gửi chúc mừng sinh nhật**: Hỗ trợ quét tự động hàng ngày (bao gồm năm nhuận 29/02).
  7. **Gửi thông báo chung**: Tự do nhập nội dung thông báo, ghi chú và chữ ký/lời kết thư.
- Tải lên file Excel (`.xlsx`, `.xls`) hoặc `.csv` (có thể dùng thử các file mẫu trong thư mục `sample_data/`). Hệ thống tự động nhận diện cột email, họ tên... và lọc email hợp lệ.

### Bước 2: Soạn nội dung thư và đính kèm
- Xem trước nội dung thư cá nhân hóa hiển thị theo người nhận được chọn ở khung bên phải.
- Tùy chỉnh tiêu đề, đoạn mở đầu, nội dung, lời nhắn thêm, chữ ký / lời kết và tải lên các tệp đính kèm nếu cần (tối đa 25MB).

### Bước 3: Gửi ngay hoặc Hẹn giờ gửi
- **Gửi thử nghiệm (Test Mode)**: Thư chuyển hướng an toàn về hòm thư `TEST_EMAIL` hoặc xem trực tiếp trên MailHog.
- **Gửi thật (Live Mode)**: Cảnh báo nổi bật và yêu cầu tích xác nhận trước khi phát thư thật.
- **Thời điểm gửi**: Hỗ trợ chọn **"Gửi ngay"** hoặc **"Hẹn giờ"** (gửi 1 lần, định kỳ hàng tháng, hoặc quét hàng ngày).

### Bước 4: Xem lịch sử và gửi lại email lỗi (Trang `Lịch sử gửi`)
- Xem danh sách toàn bộ các chiến dịch đã chạy cùng tỷ lệ thành công.
- Lọc theo trạng thái: Thành công, Thất bại, Bỏ qua.
- Nhấn nút **"Gửi lại các email thất bại ngay"** để gửi bù một cách an toàn mà không lo gửi trùng lặp cho người đã nhận.

---

## 8. CHẠY BỘ KIỂM THỬ TỰ ĐỘNG (AUTOMATED TESTS)

Dự án đi kèm bộ unit test tự động toàn diện kiểm thử **30 test cases** thuộc các nhóm chức năng quan trọng: Dữ liệu, Gộp điểm môn học, Bộ lọc, Template Jinja2, SMTP Mock, Chống gửi trùng SQLite, Thu hồi job treo, Chế độ Test Mode, Múi giờ Việt Nam, Reset form tự động...

Chạy toàn bộ kiểm thử bằng lệnh:
```powershell
python -m unittest discover tests
```
Kết quả mong đợi: **`Ran 30 tests in ...s - OK`**.

---

## 9. GIẢI THÍCH MÃ NGUỒN VÀ VẬN DỤNG KIẾN THỨC COMP1804

1. **Python cơ bản:**
   - Sử dụng biến, kiểu số, chuỗi, boolean, cấu trúc rẽ nhánh `if / elif / else` trong kiểm tra điều kiện lọc.
   - Vòng lặp `for` duyệt danh sách người nhận và lặp kiểm tra từng dòng dữ liệu.
   - Cấu trúc `try / except / finally` bắt ngoại lệ phân tầng (lỗi đọc file, lỗi render template, lỗi SMTP).

2. **Lập trình hàm (Functions):**
   - Tách bạch các nghiệp vụ thành hàm thuần túy có docstring tiếng Việt rõ ràng: `read_data_file()`, `clean_recipients_data()`, `render_final_email()`, `create_mime_attachment()`.

3. **Cấu trúc dữ liệu List, Tuple, Dict, Set:**
   - `Set`: Sử dụng `seen_emails = set()` để phát hiện và loại bỏ email trùng lặp với độ phức tạp $O(1)$.
   - `Dict`: Biểu diễn từng bản ghi người nhận và cấu hình hệ thống.
   - `List[Dict]`: Danh sách người nhận phục vụ cho vòng lặp gửi email.

4. **Lập trình hướng đối tượng (OOP):**
   - Xây dựng các lớp chuyên trách:
     - `EmailValidator`: Đóng gói logic kiểm tra biểu thức chính quy Regex và phân loại dữ liệu.
     - `EmailSender`: Đóng gói kết nối, xác thực và đóng mở socket SMTP.
     - `CampaignManager`: Nhạc trưởng điều phối vòng đời chiến dịch, chống trùng lặp và lưu vết.
     - `BackgroundScheduler`: Bộ lập lịch chạy ngầm định kỳ và kiểm tra các job đến hạn.

5. **Regular Expressions (`re`):**
   - Áp dụng regex `^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$` để kiểm định cú pháp hộp thư.
   - Dùng regex `\{\{\s*([a-zA-Z0-9_]+)\s*\}\}` để trích xuất danh sách biến trong mẫu thư.

6. **Xử lý tệp tin (File Handling & Pathlib):**
   - Quản lý toàn bộ đường dẫn qua thư viện chuẩn `pathlib.Path` tương thích đa nền tảng (Windows/Linux/macOS).
   - Đọc ghi tệp tin an toàn với Context Manager `with open(...) as f`.

7. **Cơ sở dữ liệu SQLite:**
   - Kết nối qua `sqlite3` nhúng với context manager `get_db_connection()`.
   - Sử dụng Parameterized Queries (`?`) để đảm bảo an toàn bảo mật.
   - Khóa chính `AUTOINCREMENT`, khóa ngoại `FOREIGN KEY REFERENCES`, xóa theo tầng `ON DELETE CASCADE`.
   - Ràng buộc chống gửi trùng: `UNIQUE(campaign_id, recipient_email)`.

8. **Pandas:**
   - Đọc bảng tính đa định dạng (`.xlsx`, `.xls`, `.csv`).
   - Xử lý giá trị khuyết thiếu `isna()`, thay thế khoảng trắng, lọc điều kiện `series.str.contains()`.

9. **Streamlit:**
   - Sử dụng `st.session_state` để lưu trữ trạng thái người nhận, bản thảo thư và cấu hình, ngăn chặn mất dữ liệu khi ứng dụng rerun.
   - Sử dụng các widget phong phú: `st.sidebar`, `st.metric`, `st.progress`, `st.dataframe`, `st.file_uploader`, `st.download_button`.

---

## 10. XỬ LÝ CÁC SỰ CỐ THƯỜNG GẶP (TROUBLESHOOTING)

| Hiện tượng lỗi | Nguyên nhân | Cách khắc phục |
|:---|:---|:---|
| **Lỗi 535: Authentication Error** | Sai tài khoản hoặc dùng mật khẩu Gmail thông thường thay vì App Password. | Tạo Mật khẩu ứng dụng 16 ký tự tại `myaccount.google.com/apppasswords` và điền vào biến `SMTP_PASSWORD` trong file `.env`. |
| **Lỗi Timeout / Connection Error** | Mạng chặn cổng 587 hoặc mất kết nối Internet. | Kiểm tra đường truyền Internet, tường lửa hoặc chuyển sang `SMTP_MODE=mailhog` để test offline cục bộ. |
| **Không hiển thị nút Gửi thật** | Chưa tích vào ô xác nhận an toàn ở Live Mode. | Tích vào checkbox *"Tôi xác nhận muốn gửi thật cho..."* để kích hoạt nút gửi. |
| **Email bị bỏ qua (Skipped)** | Cơ chế chống gửi trùng phát hiện email này đã được gửi thành công trước đó trong cùng chiến dịch. | Đây là tính năng an toàn. Nếu muốn gửi lại từ đầu, hãy tạo chiến dịch mới. |
| **Không thấy gửi email ra ngoài** | Đang ở chế độ "Gửi thử cho tôi" (Test Mode mặc định). | Thư đang được gửi an toàn về email `TEST_EMAIL` của bạn. Hãy chuyển sang "Gửi thật" nếu muốn gửi tới người nhận thực tế. |

---

*Dự án hoàn thành đáp ứng 100% tiêu chí đề tài A4 học phần COMP1804.*
