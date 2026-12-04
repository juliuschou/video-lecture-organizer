# video-lecture-organizer — YouTube 演講下載、簡報擷取與 Standalone 圖文網頁整理技能

支援從 **YouTube 網址**或本機 **MP4 影片**出發，搭配**逐字稿（`.txt` / `.vtt` / `.srt`）**，自動整理為：
1. **瀏覽器相容的 MP4 影片與字幕逐字稿**（透過 `yt-dlp` 自動下載 `<=1080p` H.264 MP4，並可一併擷取清理後的 WebVTT `逐字稿.txt`）
2. **不重複、無主持人頭像（自動裁除子母畫面 PiP）的高畫質簡報圖集**（`slides/slide_01.png ...`）
3. **單一純 HTML＋Vanilla JS 離線互動網頁**（`*_Standalone.html`，內嵌 Base64 壓縮簡報與完整可搜尋逐字稿、支援點擊時間軸同步跳轉 MP4 播放）

---

## 核心特色

- **免手動安裝的 YouTube 轉 MP4 與字幕下載**：內建 `scripts/download_youtube.py`，透過 `uv run` 自動載入 `yt-dlp` 下載 H.264/AAC `.mp4`（預設最高 `1080p`，兼顧簡報清晰度與檔案大小），並支援 `--subs` 自動下載清理後的 WebVTT `逐字稿.txt`。
- **無字幕自動中／英文語音轉譯逐字稿（Whisper ASR & English Translation）**：內建 `scripts/transcribe_mp4.py`（基於 `faster-whisper` ＋ Silero VAD 靜音過濾），自動偵測 NVIDIA GPU（CUDA `float16`）加速或無縫切換 CPU（`int8`），支援三種語言模式：
  1. **自動偵測原音語言（預設 `--lang auto`）**：英文演講自動輸出英文標點與大小寫 WebVTT；中文演講自動透過 OpenCC `s2twp` 輸出台灣繁體中文 WebVTT。
  2. **指定英文語音轉錄（`--lang en` / `--whisper-lang en`）**：針對全英文技術／財經演講直接指定英文辨識。
  3. **非英文語音直接翻譯為英文逐字稿（`--translate-to-en` / `--task translate`）**：將中文或其他外語的無字幕 MP4 直接翻譯成英文 WebVTT `逐字稿.txt`（自動切換至支援翻譯任務的 `large-v3` 模型）。
- **兩階段多模態簡報擷取與去重**：透過 FFmpeg 等距取樣與避開子母畫面的全域餘弦相似度分群，跨全片自動去重；產生編號總覽圖（Contact Sheet）供 AI 視覺模型檢視後，精準裁除右下／角落人像視窗，同時自動保留全螢幕簡報不誤裁。
- **內建 Adaptive Knowledge Orchestrator（自適應知識編排引擎）**：不套用僵化模板，而是以閉環工作流組織演講知識：
  1. **任務與演講類型分類（Topic Classification）**：自動判斷演講屬於財經戰略分析（Analytical/Strategic）、技術實作教學（Procedural/Technical）、學術概念課（Educational）或資訊簡報（Factual），動態調整結構重點。
  2. **知識依賴有向無環圖（Knowledge DAG）**：梳理演講中的「前提／定義 → 證據／數據 → 關鍵瓶頸 → 推論／建議」真實依賴關係並視覺化呈現，將偏離主軸的片尾觀眾提問／閒聊隔離至附錄。
  3. **動態版型元件（Adaptive Output Forms）**：依演講屬性動態選用比較／決策權衡矩陣（`matrix`）、步驟／概念階梯（`ladder`）或關鍵數據速查表，不強塞無意義的固定表格。
  4. **高影響力人工決策點（Selective Human Checkpoints）**：僅在存在重大分歧且影響重工成本時詢問使用者，其餘細節自動採用合理預設。
  5. **五級確定性標記與回溯驗證（Epistemic Certainty & Validation）**：將內容明確標示為 `講者引述`（Established）、`講者推論`（Inferred）、`前提假設`（Assumed）、`預測／建議`（Proposed）、`待核`（Unknown），並透過腳本自動驗證簡報參照、DAG 邊界與 JS 語法，失敗時精準回溯至對應階段修復。
- **零外部依賴 Standalone 網頁**：無須任何 CDN 或前端框架，單一 `.html` 檔即可離線開啟、下載與分享：
  - 頂部章節導覽列、深／淺色主題切換、`A-` / `A+` 字級縮放
  - 核心命題摘要卡、邏輯依賴脈絡圖、互動式章節時間軸（標記簡報出現時間點）
  - 關鍵數據速查表、簡報燈箱檢視器（支援鍵盤 `←` `→` `Esc` 與一鍵跳轉影片）
  - 浮動可縮放 `<video>` 播放器 ＋ 即時關鍵字高亮搜尋逐字稿
- **跨平台與 Windows 中文路徑安全**：Python 腳本採用 PEP 723 內嵌相依套件（透過 `uv run` 免手動建環境），並全面使用 `np.fromfile` + `cv2.imdecode` 解決 OpenCV 在 Windows 中文路徑讀寫失敗問題。

---

## 環境需求（Prerequisites）

執行本技能的輔助腳本需具備以下命令列工具：

- **[FFmpeg](https://ffmpeg.org/)**（含 `ffmpeg` 與 `ffprobe`，用於影片取樣與擷取高畫質影格）
- **[uv](https://docs.astral.sh/uv/)**（用於直接執行 `uv run scripts/*.py`，會自動快取安裝 `opencv-python-headless` 與 `numpy`，無須手動管理虛擬環境）
- **[Node.js](https://nodejs.org/)**（選用，`build_standalone.py` 會自動呼叫 `node --check` 驗證內嵌 JavaScript 語法）

Windows（Scoop）快速安裝環境工具範例：
```powershell
scoop install ffmpeg uv nodejs
```

---

## 安裝方式（Installation）

支援所有相容 Agent Skills 規範的工具（Google Antigravity、Claude Code、GitHub Copilot CLI、Codex、Cursor、OpenCode、Amp 等）。

> **注意**：由於 `juliuschou/video-lecture-organizer` 為 **Private（私有）** 儲存庫，安裝前請確認本機 `git` 或 `gh auth status` 已登入並具備讀取權限。

### 方式一：使用 `npx skills` 安裝（跨 Agent 通用）

```bash
npx skills add https://github.com/juliuschou/video-lecture-organizer --skill video-lecture-organizer
```

### 方式二：直接 Clone 至全域 Skills 目錄

- **Google Antigravity（Windows PowerShell）**：
  ```powershell
  gh repo clone juliuschou/video-lecture-organizer "$HOME\.gemini\config\skills\video-lecture-organizer"
  ```
- **Google Antigravity（macOS / Linux）**：
  ```bash
  gh repo clone juliuschou/video-lecture-organizer ~/.gemini/config/skills/video-lecture-organizer
  ```
- **Claude Code**：
  ```bash
  gh repo clone juliuschou/video-lecture-organizer ~/.claude/skills/video-lecture-organizer
  ```

### 方式三：安裝至單一專案工作區（Workspace-local）

在專案根目錄下執行：
```bash
gh repo clone juliuschou/video-lecture-organizer .agents/skills/video-lecture-organizer
```

### 更新技能

在安裝目錄下執行 `git pull` 即可取得最新版本：
```powershell
git -C "$HOME\.gemini\config\skills\video-lecture-organizer" pull
```

---

## 使用方式（Usage）

在對話中直接輸入 `/video-lecture-organizer` 或以自然語言描述需求，支援以下執行模式：

1. **從 YouTube 網址一鍵下載 MP4（有字幕抓字幕、無字幕自動轉譯逐字稿＋做成 Standalone 網頁）**
   ```text
   /video-lecture-organizer
   請將這個 YouTube 影片 https://www.youtube.com/watch?v=XXXX 下載為 MP4（若無字幕請自動轉譯逐字稿），擷取無頭像去重簡報並做成 Standalone HTML。
   ```
   若只需要單純下載為 MP4，或將無字幕 MP4 轉譯為中／英文逐字稿：
   ```text
   請幫我把 https://www.youtube.com/watch?v=XXXX 下載成 MP4，若沒字幕請轉成逐字稿.txt（或轉成英文逐字稿）。
   請將「D:\演講整理\主題\English_Talk.mp4」轉譯成英文逐字稿.txt。
   請將「D:\演講整理\主題\中文演講.mp4」直接語音翻譯成英文逐字稿.txt。
   ```

2. **本機端到端整理（MP4 ＋ 逐字稿 → 簡報圖 ＋ Standalone HTML）**
   ```text
   /video-lecture-organizer
   請將「D:\演講整理\主題資料夾」內的 MP4 擷取不重複且無頭像的簡報圖，並結合逐字稿.txt 製作圖文並茂的純 JS + HTML Standalone 網頁。
   ```

3. **僅擷取去重、無頭像簡報圖（Stage 1）**
   ```text
   請擷取 "D:\演講整理\主題\演講.mp4" 圖片，注意不要重複；若一個畫面有兩個圖像，請擷取比例較大的簡報並排除人像。
   ```

4. **已有簡報圖與逐字稿，直接產出 Standalone 網頁（Stage 2–4）**
   ```text
   /video-lecture-organizer
   請根據 逐字稿.txt、slides 資料夾與 演講.mp4 製作圖文並茂的純 JS + HTML Standalone 網頁。
   ```

> **MP4 播放說明**：產出的 `*_Standalone.html` 已將所有簡報圖片與逐字稿內嵌於單一檔案中；由於演講 MP4 動輒數百 MB，網頁採相對路徑讀取影片，離線觀看與點擊時間跳轉時請將 `.html` 與 `.mp4` 放在同一個資料夾下。

---

## 檔案結構說明（File Inventory）

- `SKILL.md` — 技能主指令檔：定義 Stage 0–4 工作流、多模態檢視清單、知識確定性標籤規範與 `content.json` 結構範例。
- `scripts/download_youtube.py` — 透過 `yt-dlp` 將 YouTube 網址下載為 H.264/AAC `.mp4`（預設 `<=1080p`），支援 `--subs` 下載清理 WebVTT 字幕、`--transcribe-if-missing` 無字幕自動中／英原音轉錄，以及 `--translate-to-en` 無英文母帶時自動語音翻譯為英文逐字稿。
- `scripts/transcribe_mp4.py` — 使用 `faster-whisper` 將無字幕 MP4／音訊轉譯為帶時間軸的 WebVTT `逐字稿.txt`（支援 `--lang auto/en/zh`、`--translate-to-en` 語音直譯英文、Windows NVIDIA GPU CUDA 自動載入／CPU 自動降級，以及中文輸出的 OpenCC `s2twp` 繁體轉換）。
- `scripts/extract_slides.py` — 兩階段（`candidate` 初篩總覽 ／ `finalize` 裁切輸出）簡報擷取去重腳本，輸出 `slides/slide_01.png ...` 與含出現秒數的 `slides/slides_manifest.json`。
- `scripts/build_standalone.py` — 自動縮圖並轉為 Base64 JPEG（預設最大寬度 `1400px`）、解析 WebVTT／SRT／純文字逐字稿並合併段落、注入 `assets/template.html`，並執行圖片參照與 JS 語法檢查。
- `assets/template.html` — 純 HTML＋CSS＋Vanilla JS 互動式網頁範本（支援列印樣式、RWD、深淺色主題、字級調整、浮動影片視窗、燈箱與逐字稿即時搜尋）。
