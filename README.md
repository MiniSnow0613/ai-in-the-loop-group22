# Ai-in-the-loop in Software Project Cycle (group22)

## TOPIC - Collaborative Experiment Orchestration for Resource-Constrained AI Research Teams
Keep experiments connected, GPU usage visible, and teammates on the same page—even when everyone is working with their own AI coding agent.

## The Problem
Small research teams often work on several interdependent experiments at once:
- Simulation and data collection: Generate datasets using different environments, scenarios, or collection strategies.
- Model training: Explore datasets, hyperparameters, configurations, and checkpoints.
- Simulation-based evaluation: Test checkpoints, inspect rollouts, and render results.

These tasks depend on one another and may compete for the same limited GPU resources. Meanwhile, teammates—and their individual AI coding agents—modify code and configurations independently.

We are building a tool to make these dependencies and handoffs explicit, rather than requiring teammates to reconstruct them manually.

## Target Users
- Graduate students from our labs.
- Students taking ML related courses and need to conduct model experiments in their final project.

---

## 功能一覽

![看板全貌：左邊是一週的 Timeline 和下方的 Task Pool，右邊是 AI Assistant 把一段機器手臂實驗描述拆成的候選任務](docs/images/overview.png)

- **Timeline**：每位成員一欄、一週七天，把任務卡拖到成員和時間上就完成分工。後端會檢查前置任務：任務不能在還沒完成的前置任務結束之前開始，排不進去時會顯示原因，不會自動移動別的任務。
- **Task Pool**：還沒排時間的任務。
- **AI Assistant**：用一句話描述實驗，AI 會拆成有前後依賴的候選任務。你確認後按 **Add to Task Pool** 才會加入看板。

![GPU schedule：每張 GPU 一列，上方是本機 GPU 的即時使用狀態，下方是選取的預約和還在等 GPU 的任務](docs/images/gpu-schedule.png)

- **GPU schedule**：預約 GPU 時段，預約和任務的時間會同步移動。伺服器有 NVIDIA GPU 時，會用 `nvidia-smi` 顯示即時使用狀態。

各功能的詳細操作步驟見 [docs/DEMO.md](docs/DEMO.md)。

## 安裝與執行

以下用 **Windows PowerShell** 示範。macOS／Linux 請把 `.\backend\.venv\Scripts\python.exe` 換成 `backend/.venv/bin/python`，路徑裡的 `\` 換成 `/`，設定環境變數的 `$env:PORT = "5001"` 換成 `export PORT=5001`。

除了第 1 步，所有指令都在專案根目錄（同時看得到 `backend` 和 `frontend` 的資料夾）執行。

### 0. 需要的工具

- [Git](https://git-scm.com/downloads)
- [Python](https://www.python.org/downloads/) 3.11 以上（已用 3.13 測試）
- [Node.js](https://nodejs.org/) 18 以上，內含 npm（已用 Node 22 測試）
- AI 服務的 API key（第 5 步說明怎麼申請）。沒有 key 時，除了 AI Assistant 之外的功能都能正常使用。

確認版本：

```powershell
git --version
python --version
node --version
npm --version
```

如果 `python --version` 沒有輸出、跳出 Microsoft Store，或顯示找不到指令，第 2 步請把 `python` 換成 `py -3`，或是 `python.exe` 的完整路徑（例如 `C:\Users\<你的帳號>\miniconda3\python.exe`）。之後的步驟都用虛擬環境裡的 Python，不受影響。

### 1. 下載專案

```powershell
git clone https://github.com/MiniSnow0613/ai-in-the-loop-group22.git
cd ai-in-the-loop-group22
```

### 2. 安裝後端（Flask）

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

不需要啟用（activate）虛擬環境，之後的指令都直接呼叫 `.\backend\.venv\Scripts\python.exe`。

### 3. 建置前端（React + Vite）

```powershell
cd frontend
npm install
npm run build
cd ..
```

這會產生 `frontend\dist`，由 Flask 直接提供網頁，所以只需要開一個伺服器。新版 npm 在 `npm install` 時可能出現 `npm warn install-scripts esbuild ...` 的警告，可以忽略，只要 `npm run build` 最後顯示 `✓ built` 就成功了。

### 4. 建立看板並啟動伺服器

**不需要另外安裝或設定資料庫。** 看板用的是 SQLite，Python 本身就有，資料庫只是 `backend\data\` 裡的一個檔案。

第一次使用時，先建立一個空白看板（4 位成員 Member A–D、2 張 GPU，沒有任務）：

```powershell
.\backend\.venv\Scripts\python.exe backend\create_empty_demo.py
```

成功時會顯示 `Created the empty demo: 4 members, 2 GPUs, 0 tasks, ...`。這一步只要做一次；之後再執行，它會要求輸入 `REPLACE` 才會清空重建（會先備份舊檔），不想清空就直接跳過。

啟動伺服器：

```powershell
$env:PORT = "5001"
$env:BOARD_DB_PATH = "backend\data\board_empty_demo.db"
.\backend\.venv\Scripts\python.exe backend\app.py
```

用瀏覽器開啟 [http://localhost:5001](http://localhost:5001)。使用期間這個視窗要保持開著，按 Ctrl+C 會停止伺服器。

注意事項：

- `$env:` 設定的值只在這個 PowerShell 視窗有效。之後開新視窗重新啟動時，要再貼一次上面這三行。少了 `BOARD_DB_PATH` 那行，伺服器會改用另一個檔案 `backend\data\board.db`，看起來就像資料不見了。
- 執行伺服器的電腦如果有 NVIDIA GPU，伺服器啟動時會把這台電腦的 GPU 加進看板，GPU schedule 就只顯示它們，不顯示看板原本的兩張 `lab-server` GPU。這是正常的。想用原本的兩張，啟動前先執行 `$env:BOARD_LOCAL_GPUS = "0"`。
- `backend\data\` 已被 Git 忽略，看板資料不會被提交。要從頭開始，先停止伺服器，再刪掉 `backend\data\board_empty_demo.db`，然後重做這一步。
- macOS／Linux 把 `$env:BOARD_DB_PATH = "..."` 換成 `export BOARD_DB_PATH=backend/data/board_empty_demo.db`。

### 5. 設定 AI 的 API key

AI 的設定是 `backend\.env` 裡的環境變數。這個檔案已被 Git 忽略，伺服器每次啟動都會讀取它。在 PowerShell 用 `$env:GROQ_API_KEY` 設定**沒有作用**，一定要寫在這個檔案裡。

| 變數 | 說明 |
|---|---|
| `AI_PROVIDER` | 用哪個 AI 服務：`groq`、`gemini` 或 `openrouter`。沒有設定時是 `openrouter`。建議用 `groq`，這是唯一用 prompt 測試驗證過的設定。 |
| `GROQ_API_KEY` | Groq 的 key。從 [Groq Console 的 API Keys 頁面](https://console.groq.com/keys) 按 **Create API Key** 建立，只會顯示一次。 |
| `GEMINI_API_KEY` | 選填，Google Gemini 的 key，從 [Google AI Studio](https://aistudio.google.com/apikey) 申請。 |
| `OPENROUTER_API_KEY` | 選填，OpenRouter 的 key，從 [OpenRouter](https://openrouter.ai) 申請。 |
| `GROQ_MODEL`、`GEMINI_MODEL`、`OPENROUTER_MODEL` | 選填，要用的模型。空白時用預設模型（Groq 是 `openai/gpt-oss-20b`）。只能選免費模型。 |

兩種設定方式，結果一樣：

- **在網頁設定**：在**執行伺服器的那台電腦**上開啟 [http://localhost:5001](http://localhost:5001)，點 AI Assistant 右上角的 **AI settings**，Provider 選 **Groq**，貼上 key 後按 **Save**。伺服器會把它寫進 `backend\.env`，立即生效。從別台電腦打開的話無法儲存。

  ![AI settings 對話框](docs/images/ai-settings.png)

- **自己寫檔案**：把範例檔複製成 `backend\.env`，再用編輯器填入 `GROQ_API_KEY=` 後面的值，然後重新啟動伺服器。

  ```powershell
  Copy-Item backend\env.example backend\.env
  ```

設定好之後，AI Assistant 上方會顯示 `Groq · openai/gpt-oss-20b`。輸入 `更新資料集，再用新版資料訓練模型` 並按 Enter，應該會出現候選任務的預覽。

請不要把 key 寫進程式碼、文件或提交到 Git。刪除 `backend\.env` 就能清掉存好的 key。Groq 和 Gemini 只要沒有在它們的後台綁定付款方式就不會收費，超過免費額度只會出現 `Rate limited`。Gemini 免費方案的輸入可能被 Google 用來改善產品，請不要輸入機密資訊。

### 6. 執行測試

後端測試（不需要 API key 或網路，AI 會換成假的模型）：

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend
```

前端單元測試：

```powershell
cd frontend
npm test
cd ..
```

用真實的 Groq 模型跑 prompt 測試（使用第 5 步設定的 key；Groq 免費方案有頻率限制，每次呼叫之間會等幾秒）：

```powershell
$env:PYTHONIOENCODING = "utf-8"
.\backend\.venv\Scripts\python.exe backend\run_prompt_cases.py S N
```

`S N` 只跑任務建議相關的測試；不加參數會跑全部，包括 GPU 和工時估計。測試案例和紀錄在 [docs/PROMPT_TESTS.md](docs/PROMPT_TESTS.md)。

## 其他設定

伺服器也讀下列環境變數，啟動前在同一個 PowerShell 視窗設定（例如 `$env:PORT = "5002"`）。都不設定也能正常執行。

| 變數 | 預設值 | 說明 |
|---|---|---|
| `PORT` | `5000` | 伺服器的 port。上面的步驟用 `5001`，因為 macOS 的 AirPlay 會占用 5000。 |
| `BOARD_DB_PATH` | `backend/data/board.db` | 看板資料庫的位置。第 4 步設成 `backend\data\board_empty_demo.db`。相對路徑是從專案根目錄算起。 |
| `BOARD_ESTIMATE_BACKLOG` | `1` | 設成 `0` 時，啟動時不會讓 AI 補估還沒有工時的任務：`$env:BOARD_ESTIMATE_BACKLOG = "0"` |
| `BOARD_LOCAL_GPUS` | `1` | 設成 `0` 時，不用 `nvidia-smi` 讀取本機 GPU：`$env:BOARD_LOCAL_GPUS = "0"` |

雲端部署才會用到的變數（`TURSO_DATABASE_URL`、`TURSO_AUTH_TOKEN`、`BOARD_PASSCODE`、`SESSION_SECRET`）見 [docs/DEPLOY.md](docs/DEPLOY.md)。

## 讓組員從其他電腦連線（同一個網路）

看板由一台電腦（主機）執行並保存資料庫，組員只需要用瀏覽器開啟，不用安裝任何東西。

第 4 步的啟動方式只接受主機自己的連線。要讓同一個區網的其他電腦連進來，主機先按 Ctrl+C 停止伺服器，再改用：

```powershell
$env:BOARD_DB_PATH = "backend\data\board_empty_demo.db"
.\backend\.venv\Scripts\python.exe -m flask --app backend\app.py run --host 0.0.0.0 --port 5001
```

1. 主機在 PowerShell 執行 `ipconfig`，找到使用中網卡的 **IPv4 位址**，例如 `192.168.1.23`。
2. 組員在瀏覽器開啟 `http://<主機的 IPv4 位址>:5001`，例如 `http://192.168.1.23:5001`。

連不上時：第一次這樣啟動時，Windows 防火牆可能詢問是否允許 Python，請只允許**私人網路**。有些公共或訪客 Wi-Fi 不允許裝置互連，可以改用手機熱點。

**安全提醒**：看板沒有登入功能，同一個網路上的任何人都能查看和修改看板，也能用主機的 key 呼叫 AI。只在信任的網路使用，用完請按 Ctrl+C 停止伺服器。AI 的 key 只能在主機上設定。

從其他網路連線（SSH tunnel）或部署到雲端（Turso + Render），見 [docs/DEPLOY.md](docs/DEPLOY.md)。

## 更新程式

`git pull` 之後，重新執行第 2 步的 `pip install`、第 3 步的 `npm install` 和 `npm run build`，再重新啟動伺服器。不重新 build 前端的話，看到的會是舊畫面。

## 專案結構

| 路徑 | 內容 |
|---|---|
| `backend/app.py` | Flask 伺服器、所有 `/api/...` 路由，也提供建置好的前端網頁 |
| `backend/schedule.py` | 排程驗證：前置任務、同一人時間重疊、GPU 資源夠不夠 |
| `backend/gpu.py` | GPU 預約、預約和任務的時間同步、本機 GPU 偵測 |
| `backend/ai_suggest.py` | 送給模型的 prompt（`SYSTEM_PROMPT`）、AI 服務設定和固定回覆 |
| `backend/db.py` | 資料庫連線：本機 SQLite 或雲端 Turso |
| `backend/auth.py`、`backend/ai_store.py` | 雲端看板的共用密碼登入，以及把 AI 設定存在 Turso |
| `backend/wsgi.py`、`Dockerfile`、`render.yaml`、`scripts/deploy_cloud.py` | 雲端部署 |
| `backend/create_empty_demo.py`、`backend/seed_demo.py` | 建立空白看板（第 4 步）和範例資料的 Demo 看板（[docs/DEMO.md](docs/DEMO.md)） |
| `backend/env.example` | AI 設定的範例檔（複製成 `backend/.env` 使用） |
| `backend/test_*.py`、`backend/run_prompt_cases.py` | 後端測試和 prompt 測試 |
| `backend/data/` | 執行時產生的 SQLite 資料庫（Git 忽略） |
| `frontend/src/` | React 前端（`App.jsx` 是主畫面，`*.test.js` 是單元測試） |
| `docs/` | 決策紀錄、開發規範、評估計畫和 prompt 測試紀錄 |

## 疑難排解

- **`npm install` 出現 `The "file" argument must be of type string. Received undefined`**：PowerShell 裡少了 `ComSpec` 環境變數（常見於 Anaconda 的 `(base)` 視窗）。先執行 `$env:ComSpec = "$env:SystemRoot\System32\cmd.exe"`，刪掉 `frontend\node_modules` 後再重新 `npm install`。
- **PowerShell 說不能執行 `npm.ps1`**：改用 `npm.cmd install` 和 `npm.cmd run build`。
- **網頁顯示 `Frontend not built`**：執行第 3 步後重新啟動伺服器。
- **5001 port 已被占用**：改用其他 port，例如 `$env:PORT = "5002"`，再開啟對應的網址。
- **`no API key` 或 `API key missing`**：`backend\.env` 裡沒有目前 `AI_PROVIDER` 的 key（第 5 步）。
- **`API key rejected`**：key 貼錯或已失效，到 AI 服務的後台重新建立一組。
- **`Rate limited`（HTTP 429）**：超過免費方案每分鐘的次數限制，等一分鐘再送出。
- **`Unexpected answer from the model`** 或換了模型後回答格式不對：模型偶爾會回傳格式錯誤的 JSON，再送一次即可；一直出現的話，換回 Groq 的 `openai/gpt-oss-20b`。

## 專案文件

- [Demo 看板與功能試用](docs/DEMO.md)
- [從其他網路連線與雲端部署](docs/DEPLOY.md)
- [Contributors](CONTRIBUTORS.md)
- [AI Usage Guidelines](docs/AI_USAGE_GUIDELINES.md)
- [Development Guidelines](docs/DEVELOPMENT_GUIDELINES.md)
- [Decisions Log](docs/DECISIONS.md)
- [Evaluation Plan](docs/EVALUATION_PLAN.md)
- [Prompt Tests](docs/PROMPT_TESTS.md)
- [Project Checkpoint 1](docs/Group22_CP1.pdf)
- [Project Checkpoint 2](docs/Group22_CP2.pdf)
