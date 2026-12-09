# capcut-agent: Hướng dẫn cài đặt và sử dụng

Công cụ dựng video ngắn tiếng Nhật thành **project CapCut** trên Mac, không cần Claude:

- **Đầu vào:** kịch bản tiếng Nhật chia theo cảnh. Mỗi cảnh gồm một video, một câu thoại, và một file giọng đọc (không bắt buộc).
- **Công cụ tự làm:**
  - Lọc tạp âm giọng đọc.
  - Khớp thời lượng từng cảnh đúng bằng câu thoại tương ứng.
  - Cắt đoạn nói vấp, khoảng lặng và "えーと / あのー / ừm" trong video.
  - Ghép các cảnh theo thứ tự, gắn phụ đề tiếng Nhật: mỗi câu một dòng phụ đề.
- **Đầu ra:**
  - Project CapCut có sẵn hình, giọng đọc và phụ đề tiếng Nhật, để bạn chỉnh tiếp.
  - File MP4 hoàn chỉnh dùng ngay được, ở một hoặc nhiều kích thước (dọc 9:16, 4:5, vuông, ngang 16:9; từ HD tới 4K).

Phụ đề được tạo ngay trên máy bằng Whisper, nên dùng được với **CapCut bản miễn phí**.

---

## 0. Cần chuẩn bị

| Hạng mục | Yêu cầu |
| --- | --- |
| Máy | MacBook / iMac / Mac mini chip **Apple Silicon** (M1, M2, M3, M4, M5). Không chạy trên Mac chip Intel |
| macOS | Bản gần đây, có cập nhật đầy đủ |
| Ổ đĩa trống | Khoảng 5 GB (model Whisper 1,6 GB, Python, ffmpeg) |
| Internet | Cần cho lần cài đầu tiên. Sau đó dựng video không cần mạng |
| CapCut | Bản desktop cho Mac, miễn phí. Đã chạy thử với **CapCut 9.1.0** |

---

## 1. Cài đặt lần đầu (khoảng 20–30 phút)

Mở **Terminal**: bấm ⌘ + Space, gõ `Terminal`, Enter.

**Bước 1.1: Cài Xcode Command Line Tools**

```bash
xcode-select --install
```

Bấm **Install** trong cửa sổ hiện ra. Nếu báo "already installed" thì bỏ qua.

**Bước 1.2: Cài Homebrew**

Bỏ qua nếu lệnh `brew --version` đã chạy được.

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Cuối quá trình, Homebrew in ra 2 lệnh dạng `echo … >> ~/.zprofile` và `eval …`. **Chạy đúng 2 lệnh đó**, rồi kiểm tra:

```bash
brew --version
```

**Bước 1.3: Giải nén gói**

Giải nén `capcut-agent-v0.4.zip` vào thư mục nhà, để được `~/capcut-agent`. Không đặt trong Desktop/Documents nếu máy bật đồng bộ iCloud cho hai thư mục này.

```bash
cd ~
unzip ~/Downloads/capcut-agent-v0.4.zip
cd ~/capcut-agent
```

**Bước 1.4: Chạy script cài đặt**

```bash
zsh setup_mac.sh
```

Script tự làm tất cả:

- Cài `uv` và `ffmpeg-full`.
- Tạo môi trường Python riêng (`.venv`).
- Cài thư viện.
- Tải model Whisper tiếng Nhật (khoảng 1,6 GB).
- Tải model lọc tạp âm RNNoise (khoảng 300 KB).
- Kiểm tra máy.

Khi cài `ffmpeg-full`, Homebrew in ra một đoạn dài "ffmpeg-full is keg-only…". Đó là thông báo bình thường, **không phải lỗi**.

Kết quả đúng: mọi dòng có ✅, trừ "CapCut installed", "CapCut drafts folder" (làm ở phần 2) và "VOICEVOX" (không bắt buộc).

---

## 2. Chuẩn bị CapCut (làm 1 lần)

Công cụ ghi video vào một project trống do chính CapCut tạo, gọi là **slot**. Làm như vậy để CapCut nhận project như của chính nó.

1. Cài CapCut cho Mac từ capcut.com và đăng nhập tài khoản miễn phí.
2. **Tạo slot:**
   1. Bấm **Create project**.
   2. Kéo một ảnh hoặc video bất kỳ vào timeline, rồi xoá nó đi. Thao tác này buộc CapCut ghi file project ra ổ đĩa.
   3. Đổi tên project thành `AGENT_SLOT`: ở bảng **Details** bên phải, bấm **Modify** rồi sửa ô **Name**.
   4. Thoát hẳn CapCut bằng **⌘Q**.
3. **Kiểm tra:**

   ```bash
   cd ~/capcut-agent
   .venv/bin/python -m capcut_agent projects
   ```

   - Phải thấy một dòng `[plain ]` kèm `(tên trong CapCut: AGENT_SLOT)`.
   - Nếu là `[locked]`, CapCut đã mã hoá project đó. Hãy tạo một project trống khác.
4. **Cấp quyền để công cụ bấm Export giúp bạn** (không bắt buộc): System Settings ▸ Privacy & Security ▸ **Accessibility**, bật cho **Terminal**. Lần đầu macOS hỏi cho phép Terminal điều khiển CapCut và System Events: chọn **Allow**.
5. **Không cập nhật CapCut** khi đang dùng ổn định. Bản CapCut 10.x được ghi nhận là có thể từ chối project do công cụ bên ngoài tạo.

---

## 3. Dựng video theo cảnh bằng giao diện (khuyên dùng)

### Mở giao diện

Trong Finder, mở thư mục `capcut-agent`, **bấm đúp file `Mo giao dien.command`**.

- Một cửa sổ Terminal mở ra và trình duyệt tự mở trang `http://127.0.0.1:8765`.
- **Giữ cửa sổ Terminal đó mở** trong lúc dùng. Đóng nó là tắt giao diện.
- Lần đầu, nếu macOS chặn file vì "unidentified developer": bấm chuột phải vào file ▸ **Open** ▸ **Open**.
- Cách khác: trong Terminal chạy `cd ~/capcut-agent && .venv/bin/python -m capcut_agent ui`, hoặc chọn `u` trong `zsh menu.sh`.

Trang chỉ chạy trên máy bạn, không gửi dữ liệu đi đâu.

### Các bước

1. **Tạo video:** gõ tên bất kỳ (có dấu cũng được) ở màn hình chào hoặc cột trái, bấm **Tạo** hoặc Enter. Tên thư mục được tự đổi sang không dấu, hiện ngay dưới ô nhập (ví dụ "Cà phê sáng" → `Ca_phe_sang`).
   - Bốn ô màu đầu trang cho biết tình trạng: số cảnh có lời thoại, số cảnh có video, số cảnh có giọng riêng, số file MP4 sẽ xuất. Bấm vào ô để nhảy tới phần đó.
2. **Cảnh (mục 01):** mỗi cảnh gồm **1 video + 1 câu thoại tiếng Nhật + 1 giọng đọc (không bắt buộc)**.
   - **📋 Dán cả kịch bản:** dán toàn bộ lời thoại, **mỗi dòng một cảnh**.
   - **🎞 Thêm nhiều video** và **🎙 Thêm nhiều giọng đọc:** chọn cả loạt file, hoặc **kéo cả loạt file từ Finder thả vào danh sách cảnh** (video và giọng thả lẫn cũng được). File được gắn vào các cảnh **theo thứ tự tên file**, nên đặt tên `01_…`, `02_…`, `03_…`.
   - Hoặc thả từng file vào thẻ của cảnh đó: file âm thanh thành giọng của cảnh, file video/ảnh thành hình của cảnh. Nút **▶** nghe lại giọng, **Đổi** thay file, **✕** bỏ giọng riêng.
   - Rê chuột lên ảnh thu nhỏ để xem video chạy. Kéo số thứ tự bên trái (hoặc bấm ↑ ↓) để đổi chỗ cảnh. Giọng riêng đi theo cảnh khi đổi chỗ.
   - Đang gõ lời thoại, bấm **⌘ + Enter** để sang cảnh tiếp theo (hoặc tạo cảnh mới).
   - Ô **Tự cắt vấp / lặng / ừm**: bỏ chọn nếu muốn giữ nguyên video của cảnh đó.
   - **Cảnh lấy tiếng từ đâu:**

     | Cảnh có | Tiếng của cảnh | Cảnh dài bao lâu |
     | --- | --- | --- |
     | Giọng riêng | File giọng của cảnh | Đúng bằng file giọng |
     | Không có giọng riêng, video có **giọng chung** (mục 02) | Đoạn trong giọng chung đọc câu của cảnh | Câu thoại + một nửa khoảng nghỉ hai bên |
     | Không có giọng nào | Tiếng gốc của video, đã cắt vấp, từ đệm, khoảng lặng | Phần video còn lại sau khi cắt |
     | Ảnh tĩnh, không có giọng | Im lặng | Đủ lâu để đọc phụ đề (tối thiểu 2 giây) |

3. **Giọng đọc (mục 02):**
   - **Giọng chung cho cả video** (không bắt buộc): một file đọc cả kịch bản. Công cụ tự tìm câu của từng cảnh trong đó. Không cần nếu cảnh nào cũng có giọng riêng. Bấm ✕ để bỏ.
   - Chọn mức **Lọc tạp âm**, áp dụng cho mọi giọng (riêng, chung) và tiếng gốc của video:

     | Mức | Dùng khi |
     | --- | --- |
     | Tắt | File giọng đã sạch (thu phòng studio, giọng AI) |
     | Nhẹ (mặc định) | Có tiếng xì, tiếng quạt, điều hoà. Giữ giọng tự nhiên nhất |
     | Mạnh | Có tiếng ồn nền rõ: xe cộ, người nói xung quanh. Dùng AI RNNoise |

   - Bấm **🎧 Nghe thử 20 giây sau khi lọc** để so với bản gốc trước khi dựng (dùng giọng chung, nếu không có thì giọng riêng của cảnh đầu tiên có giọng).
4. **Xuất video (mục 03):**
   - Bấm chọn **một hoặc nhiều kích thước**. Mỗi kích thước ra một file MP4 riêng, tên `<tên video>_<rộng>x<cao>.mp4` trong thư mục `output/`:

     | Khung | Kích thước | Dùng cho |
     | --- | --- | --- |
     | Dọc 9:16 | 720×1280 (HD), 1080×1920 (Full HD), 2160×3840 (4K) | TikTok, Reels, Shorts |
     | Dọc 4:5 | 1080×1350 | Bài đăng Instagram, Facebook |
     | Vuông 1:1 | 1080×1080 | Instagram, Facebook |
     | Ngang 16:9 | 1280×720 (HD), 1920×1080 (Full HD), 3840×2160 (4K) | YouTube, máy tính |

   - **Khung project CapCut:** kích thước timeline ghi vào CapCut (mặc định 1080×1920). Chỉ một khung, vì project CapCut chỉ có một khung; khi xuất từ CapCut bạn vẫn chọn lại độ phân giải được.
   - **Hình khác tỉ lệ khung** (ví dụ clip dọc trong video ngang): **Lấp đầy** phóng to và cắt bớt mép · **Nền mờ** giữ trọn hình, hai bên là chính hình đó làm mờ · **Viền đen** giữ trọn hình, thêm viền đen.
   - Mỗi kích thước làm thêm vài giây tới vài chục giây lúc dựng (4K lâu nhất).
5. **Tuỳ chọn (mục 04):**
   - **Project CapCut (slot):** tên project trống đã tạo ở phần 2.
   - **Tiếng gốc của video:** cho cảnh có giọng đọc. 0% là chỉ nghe giọng đọc. Cảnh không có giọng nào luôn dùng tiếng gốc của video, không phụ thuộc mức này.
   - **Cắt khoảng lặng dài hơn:** mặc định 0,35 giây. Tăng lên nếu thấy cắt dồn dập quá.
   - **Cỡ chữ** và **vị trí** phụ đề, áp dụng cho cả CapCut và mọi file MP4.
   - Phụ đề **không cần chỉnh số ký tự**: mỗi câu (kết thúc bằng 。！？) là một dòng phụ đề. Câu quá dài (hơn hai dòng chữ trên khung CapCut) được tách ở dấu 、 thành các vế có nghĩa. Xuống dòng được tự đặt ở chỗ ngắt tự nhiên, theo bề ngang của từng khung: cùng một câu có thể là 2 dòng trên video dọc và 1 dòng trên video ngang.
6. Thanh dưới cùng ghi **Còn thiếu: …** nếu chưa đủ dữ liệu; bấm vào từng mục để nhảy tới chỗ thiếu. Khi thanh báo **Sẵn sàng**, bấm **DỰNG VIDEO**, hoặc **Chỉ làm MP4** nếu chưa muốn đụng tới CapCut.

Mọi thay đổi được **tự lưu** (⌘ + S để lưu ngay). Lần dựng đầu chậm hơn vì phải nhận diện giọng nói. Các lần sau, nếu chỉ đổi chữ hoặc thứ tự cảnh, công cụ dùng lại kết quả cũ nên nhanh hơn nhiều.

### Công cụ làm gì khi dựng

1. Lọc tạp âm và cân âm lượng từng giọng (riêng, chung, tiếng gốc video) về cùng một mức.
2. Tìm thời lượng từng cảnh: cảnh có giọng riêng dài đúng bằng giọng đó; cảnh dùng giọng chung thì công cụ nghe giọng chung để biết **mỗi câu thoại bắt đầu và kết thúc lúc nào**; cảnh không có giọng dài bằng phần video còn lại sau khi cắt.
3. Nghe tiếng trong từng video và cắt:
   - từ đệm: えーと, えっと, あのー, うーん, ừm…
   - đoạn nói vấp: "こ、この…" thì bỏ lần nói hỏng, giữ lần nói chuẩn;
   - khoảng lặng dài và đoạn im trước câu đầu, sau câu cuối.
4. Lấy đúng thời lượng cảnh cần từ phần còn lại:
   - Video dài hơn câu thoại: cắt bớt phần cuối.
   - Video ngắn hơn: giữ lại khoảng lặng, dùng thêm đoạn im đầu/cuối clip, hoặc làm chậm nhẹ. Từ đệm thì không bao giờ được thêm lại.
5. Ghi vào CapCut: **mỗi đoạn giữ lại là một clip riêng trên timeline**, nên trong CapCut bạn kéo mép clip là mở lại được đoạn đã bị cắt.
6. Phụ đề lấy **đúng chữ trong kịch bản** của bạn, **mỗi câu một dòng phụ đề**, căn theo lúc câu đó được đọc.
7. Ghép tiếng của các cảnh thành một track giọng đọc, ghi vào CapCut, rồi xuất MP4 cho từng kích thước đã chọn.

### Đọc kết quả

Trong lúc dựng, mục **05 — Dựng & kết quả** hiện 5 bước (Giọng chung → Căn câu → Từng cảnh → CapCut → MP4) và bước đang chạy. Video không có giọng chung thì bỏ qua hai bước đầu. Xong thì có:

- Video MP4 xem ngay (nhiều kích thước thì bấm nút kích thước phía trên để đổi), các con số tổng (độ dài, số câu phụ đề, số chỗ vấp/từ đệm đã cắt, số giây lặng đã bỏ).
- Danh sách **Cần xem lại**: bấm vào một dòng để nhảy tới cảnh đó.

Kết quả của từng cảnh nằm ngay **trong thẻ cảnh** đó:

- Thanh màu là toàn bộ video của cảnh. **Tím đậm** là đoạn được dùng, **sọc cam** là đoạn vấp/từ đệm đã cắt (di chuột vào để xem chữ), tím nhạt là phần giữ lại nhưng thừa thời lượng, xám là im lặng hoặc ngoài lời nói.
- Nhãn 🔊 cho biết tiếng của cảnh lấy từ đâu: giọng riêng, giọng chung, tiếng gốc của clip, hoặc im lặng.
- Dòng "Đã cắt:" liệt kê từ đệm, chỗ vấp và số giây lặng đã bỏ.
- Nhãn cam ⚠ cần xem lại:

  | Nhãn | Nghĩa và cách xử lý |
  | --- | --- |
  | `chậm 0.9x` | Video ngắn hơn câu thoại một chút. Thường không nhận ra |
  | `chậm 0.6x`, "nên thay clip dài hơn" | Video quá ngắn so với câu. Thay video dài hơn hoặc tách câu thoại |
  | "không tìm thấy câu này trong giọng đọc chung" | Chữ của cảnh không khớp lời đọc, hoặc **thứ tự cảnh khác thứ tự đọc**. Sửa chữ hoặc thứ tự rồi dựng lại |
  | "giọng riêng của cảnh này nghe không giống lời thoại" | Có thể đã gắn nhầm file giọng của cảnh khác. Kiểm tra bằng nút ▶ |
  | "tiếng trong clip của cảnh này nghe không giống lời thoại" | Cảnh không có giọng đọc, và lời nói trong video khác chữ trong kịch bản |
  | "giữ khoảng lặng vì clip ngắn" | Video ngắn nên công cụ giữ lại các khoảng nghỉ thay vì làm chậm |

- Nút **⬇ Tải** (một nút cho mỗi kích thước), **Mở CapCut**, **Xuất từ CapCut**, **Mở thư mục** nằm cạnh video.

### Sửa phụ đề

Mở mục **Sửa chữ phụ đề** dưới video kết quả. Mỗi dòng là một câu. Sửa chữ trực tiếp, bấm **Lưu phụ đề**, rồi dựng lại. Dòng chuyển màu cam là câu dài hơn hai dòng chữ trên khung CapCut. Khi đổi giọng đọc, bấm **Dùng lại phụ đề tự động** để căn lại theo giọng mới.

### Mẹo để cắt chuẩn

- Mỗi video nên là **một lần nói trọn câu thoại** của cảnh đó, có thể kèm đoạn vấp hay ngập ngừng: công cụ sẽ cắt.
- Câu thoại của cảnh nên giống lời đọc trong file giọng. Công cụ dùng nó để biết cảnh nào ở đâu và để đặt từng câu phụ đề.
- Có giọng AI (ElevenLabs…) cho từng câu: gắn mỗi file vào đúng cảnh làm giọng riêng. Thời lượng cảnh sẽ chính xác nhất, không phụ thuộc việc nhận diện giọng.
- Nếu một cảnh bị cắt sai (cắt mất chữ thật), bỏ chọn **Tự cắt** cho cảnh đó, hoặc chỉnh lại trong CapCut bằng cách kéo mép clip.

---

## 4. Cách khác: dòng lệnh và thư mục ảnh

Cách này dùng khi bạn có một loạt ảnh/video minh hoạ (không cần cắt) cho cả bài, thời lượng chia đều.

### Cách nhanh: dùng menu

```bash
cd ~/capcut-agent
zsh menu.sh
```

Menu có các lựa chọn bấm số: kiểm tra máy, xem slot, tạo video mới, tạo giọng thử, dựng video, chỉ làm MP4, xuất từ CapCut, mở thư mục video.

### Từng bước

Mọi lệnh chạy trong thư mục `~/capcut-agent`. Thay `ca_phe_01` bằng tên video của bạn: chỉ dùng chữ không dấu, số, `_` hoặc `-`.

**Bước 4.1: Tạo thư mục video**

```bash
.venv/bin/python -m capcut_agent new ca_phe_01
```

Lệnh này tạo `workspace/ca_phe_01/` với cấu trúc:

```
workspace/ca_phe_01/
├── job.json      cài đặt của video
├── script.txt    lời thoại tiếng Nhật, mỗi câu một dòng (có sẵn bản mẫu)
└── visuals/      ảnh và video
```

**Bước 4.2: Viết lời thoại**

Sửa `script.txt`, mỗi câu một dòng.

**Bước 4.3: Chuẩn bị giọng đọc.** Chọn một trong ba cách:

| Cách | Làm gì |
| --- | --- |
| File có sẵn (ElevenLabs, thu âm, người lồng tiếng…) | Chép vào thư mục video, đặt tên `voice.wav` (mp3, m4a cũng được; khi đó sửa `"path"` trong `job.json` cho đúng tên file) |
| Giọng thử của macOS (chỉ để test) | `.venv/bin/python -m capcut_agent say ca_phe_01`. Lần đầu có thể phải tải giọng: System Settings ▸ Accessibility ▸ Spoken Content ▸ System Voice ▸ Manage Voices ▸ Japanese ▸ **Kyoko** |
| VOICEVOX (giọng Nhật miễn phí, chạy trên máy) | Cài và mở ứng dụng VOICEVOX (voicevox.hiroshiba.jp), rồi sửa `job.json`: `"voice": {"source": "voicevox", "speaker": 3, "speed": 1.1}`. Đọc điều khoản của nhân vật giọng và ghi tín dụng (ví dụ `VOICEVOX:ずんだもん`) |

**Bước 4.4: Thêm ảnh/video**

Chép vào `visuals/`, đặt tên `01_…`, `02_…` để quyết định thứ tự. Ảnh ngang tự được cắt cho vừa khung dọc 9:16.

**Bước 4.5: Dựng video**

```bash
.venv/bin/python -m capcut_agent run ca_phe_01
```

Công cụ làm lần lượt:

1. Tự thoát CapCut.
2. Chuẩn hoá giọng đọc.
3. Tạo phụ đề tiếng Nhật.
4. Ghi timeline vào AGENT_SLOT, kèm bản sao media trong project.
5. Render MP4.
6. Mở lại CapCut.

**Bước 4.6: Xem kết quả**

- **Trong CapCut:** mở project AGENT_SLOT. Timeline có 3 track: hình, giọng đọc, phụ đề.
- **File MP4:** `workspace/ca_phe_01/output/ca_phe_01_1080x1920.mp4` (mỗi kích thước trong `outputs` một file), phụ đề đã gắn sẵn.

Chỉ muốn MP4, không đụng CapCut:

```bash
.venv/bin/python -m capcut_agent run ca_phe_01 --mode preview
```

---

## 5. Chỉnh sửa video (cách dòng lệnh)

**Quan trọng:** mỗi lần chạy `run`, project slot bị **ghi đè toàn bộ**. Bản cũ được sao lưu trong `workspace/backups`. Vì vậy:

1. Chốt nội dung bằng cách sửa file và chạy lại `run` (bảng dưới). Chạy lại bao nhiêu lần cũng được.
2. Khi đã ưng, mới chỉnh tinh trong CapCut.
3. Sau khi đã chỉnh tay trong CapCut, **không chạy `run` vào slot đó nữa**.

| Muốn sửa | Sửa ở đâu (trong `workspace/<tên video>/`) | Ghi chú |
| --- | --- | --- |
| Lời thoại | `script.txt` | Giọng từ file sẽ không tự đổi theo: phải làm lại file giọng (hoặc chạy lại lệnh `say`) |
| Giọng đọc | Thay file `voice.*`, hoặc mục `voice` trong `job.json` | VOICEVOX: đổi `speaker` và `speed` |
| Chữ phụ đề | Chép `output/captions.srt` thành `output/captions.edited.srt`, sửa chữ, **giữ nguyên mốc thời gian** | Lần chạy sau dùng bản đã sửa. Đổi giọng đọc thì xoá file `.edited.srt` cũ |
| Ảnh, video | Thư mục `visuals/` | Thêm, xoá, đổi tên để đổi thứ tự. Thời lượng hiện chia đều cho các cảnh |
| Cỡ, vị trí phụ đề | `job.json` ▸ `subtitles` | `size` (cỡ chữ, mặc định 11), `pos_y` (vị trí dọc: 0 là giữa, -1 là sát đáy). Phụ đề chia theo câu, không có giới hạn ký tự (`max_chars` cũ được bỏ qua) |
| Khung hình | `job.json` ▸ `canvas`, `outputs`, `fit` | `canvas` là khung project CapCut. `outputs` là danh sách kích thước MP4, ví dụ `[{"width": 1080, "height": 1920}, {"width": 1920, "height": 1080}]` (mặc định: bằng `canvas`). `fit: "cover"` cắt ảnh cho đầy khung, `"contain"` giữ nguyên ảnh và thêm viền đen, `"blur"` giữ nguyên ảnh trên nền mờ |
| Nhạc nền | `job.json`: `"bgm": {"path": "bgm.mp3", "volume": 0.12}` | Đặt file nhạc cạnh `job.json` |
| Slot dùng | `job.json` ▸ `capcut` ▸ `slot` | Ghi tên hiển thị trong CapCut (ví dụ `AGENT_SLOT_2`) |

Chỉnh tay trong CapCut:

- Bấm đúp khối chữ trên track phụ đề để sửa chữ.
- Kéo mép clip để đổi thời lượng.
- Kéo ảnh mới vào để thay ảnh.
- Chọn track giọng để chỉnh âm lượng.

**Làm nhiều video:** tạo thêm slot (`AGENT_SLOT_2`, `AGENT_SLOT_3`…) theo phần 2, rồi ghi tên slot vào `job.json` của từng video.

---

## 6. Xuất video từ CapCut

- **Tự bấm:** mở project ▸ nút **Export** góc phải trên. Bản miễn phí xuất tối đa 1080p.
- **Để công cụ bấm giúp:** cần quyền Accessibility (phần 2, mục 4). Để project đang mở rồi chạy:

  ```bash
  .venv/bin/python -m capcut_agent export
  ```

  Mặc định công cụ dùng phím tắt ⌘E. Nếu CapCut của bạn dùng phím khác, sửa `export_shortcut` trong `settings.toml`, ví dụ `"cmd+shift+e"`.

---

## 7. Bảng lệnh

Mọi lệnh chạy trong thư mục `~/capcut-agent`.

| Lệnh | Tác dụng |
| --- | --- |
| Bấm đúp `Mo giao dien.command` | Mở giao diện dựng theo cảnh |
| `.venv/bin/python -m capcut_agent ui` | Mở giao diện (cách dòng lệnh) |
| `zsh menu.sh` | Menu bấm số |
| `.venv/bin/python -m capcut_agent doctor` | Kiểm tra máy |
| `.venv/bin/python -m capcut_agent projects` | Liệt kê project CapCut (`plain` = dùng làm slot được, `locked` = không dùng được) |
| `.venv/bin/python -m capcut_agent jobs` | Liệt kê video trong `workspace/` |
| `.venv/bin/python -m capcut_agent new <tên>` | Tạo video mới |
| `.venv/bin/python -m capcut_agent say <tên>` | Tạo giọng thử bằng giọng Kyoko của macOS |
| `.venv/bin/python -m capcut_agent run <tên>` | Dựng video (CapCut + MP4) |
| `.venv/bin/python -m capcut_agent run <tên> --mode preview` | Chỉ làm MP4 |
| `.venv/bin/python -m capcut_agent run <tên> --mode draft` | Chỉ ghi vào CapCut |
| `.venv/bin/python -m capcut_agent export` | Xuất project đang mở trong CapCut |
| `.venv/bin/python -m capcut_agent --debug run <tên>` | Chạy và hiện chi tiết lỗi |
| `.venv/bin/pip install pytest && .venv/bin/python -m pytest -q` | Chạy bộ kiểm thử (không cần CapCut) |

---

## 8. Xử lý sự cố

Nếu CapCut có vấn đề, file MP4 trong `output/` vẫn dùng được.

| Thông báo / triệu chứng | Cách xử lý |
| --- | --- |
| `ensurepip … returned non-zero exit status 1` khi cài | Bạn đang dùng bản script cũ. Dùng `setup_mac.sh` trong gói này (tạo môi trường bằng uv) và chạy lại |
| `Không có project CapCut tên 'AGENT_SLOT'` | Chưa tạo slot, hoặc tên khác. Làm lại phần 2, kiểm tra bằng lệnh `projects`. Trong giao diện, ô **Project CapCut** có gợi ý tên các slot dùng được |
| `… bị CapCut mã hoá (locked)` hoặc slot hiện `[locked]` | CapCut đã mã hoá project đó. Tạo một project trống mới làm slot |
| `… chưa có file timeline` | Mở slot trong CapCut, kéo một clip vào rồi xoá, thoát bằng ⌘Q |
| Bấm đúp `Mo giao dien.command` không mở | Chuột phải ▸ Open. Hoặc trong Terminal: `chmod +x ~/capcut-agent/*.command` rồi thử lại |
| Trang báo không kết nối được (`127.0.0.1` refused) | Cửa sổ Terminal của giao diện đã bị đóng. Bấm đúp lại `Mo giao dien.command` |
| `address already in use` khi mở giao diện | Giao diện đang chạy ở cửa sổ Terminal khác. Dùng cửa sổ đó, hoặc đóng nó rồi mở lại |
| Cắt mất chữ thật trong video | Bỏ chọn **Tự cắt** cho cảnh đó, hoặc tăng "Cắt khoảng lặng dài hơn", hoặc kéo mép clip trong CapCut |
| Giọng sau khi lọc nghe "như trong hộp" hoặc mất hơi | Giảm mức lọc tạp âm từ Mạnh xuống Nhẹ |
| `CapCut did not quit` | Tự thoát CapCut bằng ⌘Q (xác nhận nếu có hộp thoại), rồi chạy lại |
| CapCut hiện hộp thoại **Link media** hoặc báo **File not accessible** | Project được tạo bằng bản cũ. Chạy lại `run` với gói này: media được chép vào thư mục `agent_media` trong project |
| CapCut báo project hỏng, hoặc mở ra trống | Thường do CapCut vừa được cập nhật. Tạo lại slot bằng bản CapCut hiện tại. Dùng MP4 trong lúc chờ |
| Lệnh `export` báo `not allowed assistive access` | Cấp quyền Accessibility cho Terminal (phần 2, mục 4), mở lại Terminal |
| Hộp thoại Export đòi nâng cấp Pro | Bạn đã thêm hiệu ứng, font hoặc sticker có nhãn Pro. Xoá chúng đi. Công cụ không tự thêm mục Pro |
| MP4 không có phụ đề | `brew install ffmpeg-full`, mở Terminal mới, chạy `doctor` |
| Phụ đề sai tên riêng | Giữ đúng chính tả trong `script.txt` (công cụ dùng nó làm gợi ý cho Whisper). Còn sai thì sửa bằng `captions.edited.srt` |
| `Không tạo được giọng 'Kyoko'` | Tải giọng Kyoko (bước 4.3) |
| `VOICEVOX engine is not running` | Mở ứng dụng VOICEVOX, đợi vài giây rồi chạy lại |
| Lỗi khác trong giao diện | Chi tiết lỗi được ghi ở `workspace/ui_errors.log`: gửi file đó cho người hỗ trợ |
| Lỗi khác | Chạy lại với `--debug` (ví dụ `.venv/bin/python -m capcut_agent --debug run ca_phe_01`) và gửi toàn bộ phần in ra cho người hỗ trợ |

---

## 9. Giới hạn hiện tại

- Chưa tự mở đúng project trong CapCut. Bạn mở project, công cụ chỉ bấm Export.
- Mỗi slot chứa một video tại một thời điểm.
- Phụ đề là chữ trắng viền đen cơ bản, chưa có hiệu ứng chữ.
- Cách dòng lệnh (phần 4): ảnh được chia thời lượng đều nhau. Giao diện theo cảnh (phần 3) thì khớp theo câu.
- Tự cắt dựa trên lời nói trong video. Video không có tiếng nói (cảnh minh hoạ) được giữ nguyên, chỉ cắt theo thời lượng.
- Whisper đôi khi tự bỏ qua từ đệm khi nhận diện. Khi đó chỗ từ đệm thường vẫn bị cắt vì là khoảng trống giữa hai chữ, nhưng sẽ hiện trong báo cáo là "khoảng lặng".
- CapCut không có API chính thức. Định dạng project có thể đổi khi CapCut cập nhật.

## 10. Tuỳ chọn: dùng với Claude

Gói có sẵn `mcp_server.py` để Claude điều khiển công cụ bằng lời. **Không cần cho việc chạy bình thường.** Nếu máy có Claude Code:

```bash
claude mcp add capcut-agent -- ~/capcut-agent/.venv/bin/python ~/capcut-agent/mcp_server.py
```
