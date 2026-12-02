# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Hoàng Đức An
- MSSV: 2A202603800
- Link repo và commit code đã chạy: commit `53aed65` (repo cá nhân `K5-L3B-Track3-Day18-HoangDucAn-2A202603800-MemorySystems4Agent`)
- Python, hệ điều hành, lệnh cài đặt và chạy:
  - Hệ điều hành: Windows, Python 3.12.6
  - Cài đặt: `python -m pip install -r lab/config/requirements.txt`
  - Kiểm tra và chạy:
    ```powershell
    python lab/tools/check_frozen.py
    python lab/tools/test_lab.py lab/tests/autograder -q 2>&1 | Tee-Object lab/results/pytest-core.txt
    python lab/tools/test_lab.py lab/tests/student -q 2>&1 | Tee-Object lab/results/pytest-student.txt
    python lab/src/benchmark.py 2>&1 | Tee-Object lab/results/benchmark.txt
    python lab/tools/test_lab.py -q
    ```

## Thiết kế CP1–CP3

- **Token estimator (`estimate_tokens` trong `lab/src/memory_store.py`):** Chuẩn hóa khoảng trắng đầu/cuối; trả về `0` nếu chuỗi rỗng, ngược lại tính xác định theo độ dài ký tự `max(1, (len(cleaned) + 3) // 4)`. Cả `BaselineAgent` và `AdvancedAgent` đều dùng chung hàm này.
- **Persistent memory (`UserProfileStore` trong `lab/src/memory_store.py`):**
  - Mỗi `user_id` được ánh xạ tới một file `User.md` riêng biệt dưới `root_dir/<safe_id>/User.md`.
  - Bảo vệ đường dẫn qua `_sanitize_user_id`: từ chối các ký tự thoát thư mục (`/`, `\`, `..`, `:`, `\x00`) bằng `ValueError`, đồng thời kiểm tra `target.is_relative_to(self.root_dir.resolve())`. Nếu `user_id` chứa ký tự đặc biệt hợp lệ, tên thư mục được chuẩn hóa kèm mã băm SHA-256 ngắn để hai user khác nhau không bao giờ dùng chung file.
  - Hỗ trợ `read_text`, `write_text`, `edit_text` (chỉ thay thế lần xuất hiện đầu tiên, trả `False` nếu không tìm thấy), `file_size`, `facts()` và `upsert_facts()`. Hồ sơ lưu dạng Markdown với các dòng `- **<key>**: <value>`.
- **Trích xuất fact, xử lý correction và nhiễu (`extract_profile_updates` trong `lab/src/memory_store.py`):**
  - Chuẩn hóa Unicode NFC và tách câu bằng `split_sentences` (`vi_text.py`), loại bỏ hoàn toàn các câu hỏi (`?` hoặc từ nghi vấn như `phải không`, `tên gì`, `ở đâu`, `làm nghề gì`, `có ... không`).
  - Tách mệnh đề và lọc bỏ các mệnh đề nhiễu (`chỉ là câu đùa`, `đùa thôi`, `nơi đi họp`, `bay ra họp`, `đi công tác`, `tạm thời`) cũng như mệnh đề phủ định (`không còn`, `không sống`, `không ở`, `không phải`).
  - Khi có đính chính (ví dụ chuyển nơi ở từ Đà Nẵng sang Huế/Đà Nẵng), giá trị mới trong `updates` sẽ ghi đè khóa tương ứng trong `User.md` qua `upsert_facts`, không giữ song song giá trị cũ.
- **Compact memory (`summarize_messages` và `CompactMemoryManager` trong `lab/src/memory_store.py`):**
  - Tách biệt theo từng `thread_id` trong `self.state`.
  - Khi tổng token của `summary` + `messages` vượt `threshold_tokens` và `len(messages) > keep_messages`, phần tin nhắn cũ (`messages[:-keep_messages]`) được tóm tắt bằng `summarize_messages` (ưu tiên giữ các dòng `[Fact]` trích được từ tin nhắn cũ cùng các đoạn tóm tắt ngắn), ghép nối có khử trùng lặp với `summary` trước đó, giữ nguyên `keep_messages` gần nhất và tăng bộ đếm `compactions`.
- **Đối chứng Baseline & Advanced (`lab/src/agent_baseline.py`, `lab/src/agent_advanced.py`):**
  - `BaselineAgent`: chỉ lưu `SessionState` trên RAM theo `thread_id`, không đọc/ghi `User.md`, `memory_file_size` luôn bằng `0`.
  - `AdvancedAgent`: thực hiện tuần tự `extract_profile_updates` → `upsert_facts` → `compact_memory.append("user")` → `_estimate_prompt_context_tokens` (cộng `User.md` + `summary` + `recent messages`, tính tin nhắn hiện tại đúng một lần) → `_offline_response` → `compact_memory.append("assistant")` → cập nhật `thread_tokens` và `thread_prompt_tokens`.

## Hai bảng benchmark CP4

Kết quả trích trực tiếp từ `lab/results/benchmark.txt`:

**Standard Benchmark (10 conversations / 101 turns / 14 recall questions)**

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 3120 | 13924 | 0.00 | 0.50 | 0 | 0 |
| Advanced | 3629 | 21567 | 0.57 | 3.21 | 257 | 0 |

**Long-Context Stress Benchmark (1 conversation / 16 turns / 3 recall questions)**

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 2855 | 23686 | 0.00 | 0.50 | 0 | 0 |
| Advanced | 2777 | 8929 | 0.67 | 3.67 | 282 | 13 |

- **Công thức `Response quality` (thang 0–5, `heuristic_quality` trong `lab/src/benchmark.py`):**
  `score = 4.0 * recall_points(answer, expected) + bonus`, trong đó `bonus = 1.0` nếu câu trả lời không rỗng, không phải câu từ chối (`"chưa có thông tin"`, `"không biết"`), độ dài `>= 10` và `recall > 0`; ngược lại `bonus = 0.5` nếu câu trả lời có nội dung (`len > 0`), và `0.0` nếu chuỗi rỗng. Kết quả được giới hạn trong `[0.0, 5.0]`. Đây là heuristic kỹ thuật phục vụ mô phỏng offline, không phải đánh giá ngữ nghĩa của LLM thật.
- **Chuẩn hóa Recall (`recall_points`):** Chuẩn hóa Unicode NFC và `casefold()` cho cả `answer` và từng phần tử trong `expected_contains`. Đủ toàn bộ chuỗi kỳ vọng = `1.0`, có ít nhất một phần = `0.5`, không có hoặc `expected` rỗng = `0.0`.
- **Phạm vi phép đo & tính lặp lại:** Mỗi suite chạy trên một `tempfile.TemporaryDirectory()` riêng qua `dataclasses.replace(config, state_dir=...)` nên state luôn sạch và không phụ thuộc lần chạy trước. Mỗi câu hỏi recall được hỏi trên một `recall_thread` mới hoàn toàn ngay sau conversation tương ứng; toàn bộ token, prompt token và compaction của cả training thread lẫn recall thread đều được cộng gộp. Chạy `python lab/src/benchmark.py` hai lần trên cùng mã nguồn cho kết quả giống hệt nhau.

## Phân tích và test CP5

- **Recall qua instance mới:** `BaselineAgent` chỉ giữ lịch sử theo `thread_id` trên RAM nên khi sang thread mới để hỏi recall, `Cross-session recall` đạt `0.00` ở cả hai suite. `AdvancedAgent` ghi fact ổn định xuống `User.md` trên đĩa nên khi khởi tạo lại instance hoặc hỏi trên thread mới vẫn truy xuất được (`0.57` ở Standard và `0.67` ở Stress).
- **Trade-off ở hội thoại ngắn vs dài:**
  - Ở **Standard** (10 hội thoại ngắn, chưa chạm ngưỡng compact nên `Compactions = 0`), `AdvancedAgent` tốn nhiều `Prompt tokens processed` hơn `BaselineAgent` (`21567` so với `13924`) vì mỗi lượt đều phải mang thêm nội dung `User.md` vào ngữ cảnh prompt và câu trả lời dài hơn.
  - Ở **Long-Context Stress** (16 lượt dài, `Compactions = 13`), `AdvancedAgent` giảm mạnh `Prompt tokens processed` từ `23686` (Baseline) xuống `8929` (giảm ~62.3%), nhờ việc nén lịch sử cũ vào `summary` và chỉ giữ `keep_messages = 4` tin nhắn gần nhất.
- **Memory growth, rủi ro và giới hạn offline:**
  - `Memory growth` của Baseline luôn là `0` bytes; của Advanced là `257` bytes (Standard) và `282` bytes (Stress).
  - Rủi ro của heuristic offline: (1) trích xuất bằng regex có thể bỏ sót các cách diễn đạt tự do không theo mẫu (là lý do recall chưa đạt `1.00` tuyệt đối trên mọi câu hỏi mở như sở thích/món ăn gián tiếp); (2) nếu nén nhiều lần trong thread rất dài, các chi tiết ngữ cảnh không thuộc schema profile có thể bị lược bớt trong `summary`; (3) so khớp chuỗi `expected_contains` không kiểm chứng được đầy đủ tính tự nhiên hay suy luận ngữ nghĩa sâu như LLM thật.
- **Bốn test cá nhân (`lab/tests/student/test_agents.py`):**
  1. `test_user_markdown_read_write_edit`: kiểm tra tạo, đọc, sửa một lần (`edit_text` trả `True`/`False`) và `file_size` của `UserProfileStore`.
  2. `test_compact_trigger`: kiểm tra ngưỡng nén, giữ đúng `keep_messages` gần nhất, tăng `compaction_count` và bảo toàn fact `"Minh Quân"` trong `summary`.
  3. `test_cross_session_recall`: kiểm tra Baseline quên ở thread mới, còn Advanced sau khi tạo lại instance vẫn nhớ tên và nơi ở.
  4. `test_compact_reduces_prompt_load_on_long_thread`: kiểm tra trên chuỗi 20 lượt dài rằng `AdvancedAgent` kích hoạt compaction (`> 0`) và có `prompt_token_usage` nhỏ hơn `BaselineAgent`.
  - Log chạy thật: `lab/results/pytest-core.txt` (27 passed), `lab/results/pytest-student.txt` (4 passed), toàn bộ suite `python lab/tools/test_lab.py -q` (51 passed) và `check_frozen.py` đạt `39/39`.
- **Lỗi đã phát hiện và khắc phục trong quá trình làm:**
  - Khi chạy CP2/CP3 ban đầu, regex trích xuất tên không có cờ xử lý chữ hoa ở đại từ đầu câu (`"Mình tên là Lan Anh."`) và thiếu mẫu câu hỏi `"nơi mình đang sống là gì?"` trong `_offline_response`, khiến recall bị sót. Đã sửa lại pattern nhận diện đại từ đầu câu và bổ sung từ khóa `"đang sống"`, `"nơi mình"`, sau đó chạy lại toàn bộ `cp1`–`cp4` và xác nhận tất cả test đều pass.

## Bonus và tự đánh giá

- **Bonus:** Không thực hiện phần bonus (`B1`–`B3`), tập trung hoàn thiện đầy đủ 100 điểm bắt buộc chạy offline.
- **Tự đánh giá theo Rubric:**
  - C1 (5/5), C2 (10/10), C3 (15/15), C4 (10/10), C5 (15/15), C6 (10/10), C7 (10/10), C8 (10/10), C9 (5/5), C10 (10/10).
  - Tổng điểm bắt buộc tự đánh giá: **100/100**; Bonus: **0/10**.
  - Phần còn hạn chế: bộ trích xuất regex trong `extract_profile_updates` mới đạt recall `0.57` (Standard) và `0.67` (Stress) đối với các câu diễn đạt phức tạp hoặc gián tiếp.

## AI, tài liệu tham khảo và khó khăn

- **Công cụ AI hỗ trợ:** Sử dụng trợ lý lập trình AI để giải thích cấu trúc đề, gợi ý triển khai các hàm TODO trong `memory_store.py`, `agent_baseline.py`, `agent_advanced.py`, `benchmark.py`, viết test cá nhân và tổng hợp báo cáo.
- **Cách tự kiểm chứng:** Đọc lại toàn bộ code và hiểu rõ từng luồng xử lý, chạy trực tiếp `check_frozen.py`, `test_lab.py` (51/51 test pass), và chạy `benchmark.py` nhiều lần để đối chiếu tính lặp lại của các bảng số liệu.
- **Tài liệu tham khảo:** Các tài liệu chính thức trong `docs/` (`RULES.md`, `CHECKPOINTS.md`, `contracts.md`, `student_guide.md`, `RUBRIC.md`, `SUBMISSION.md`) và helper `vi_text.py`.
- **Khó khăn gặp phải:** Thiết kế `extract_profile_updates` sao cho vừa tách được fact ổn định tiếng Việt, vừa loại bỏ được câu hỏi và các mệnh đề nhiễu/đính chính mà không phụ thuộc cứng vào câu chữ của dataset.
