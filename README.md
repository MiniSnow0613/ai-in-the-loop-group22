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

## 安裝與執行

以下步驟從零開始把專案跑起來，適用於 **Windows PowerShell**（macOS / Linux 的對應指令見第 0 步最後）。除了第 1 步，所有指令都在專案根目錄（同時看得到 `backend` 和 `frontend` 的資料夾）執行。

照順序做完第 0–5 步就能在瀏覽器看到 Demo 看板，不需要 API key；第 6 步才需要 key。所有用到的環境變數列在「[環境變數一覽](#環境變數一覽)」。

### 0. 需要的工具

- [Git](https://git-scm.com/downloads)
- [Python](https://www.python.org/downloads/) 3.11 以上（已用 3.13 測試）
- [Node.js](https://nodejs.org/) 18 以上，內含 npm（已用 Node 22 測試）
- AI 服務的 API key（第 6 步說明怎麼申請）。沒有 key 時，除了 AI Assistant 之外的功能都能正常使用。

確認版本：

```powershell
git --version
python --version
node --version
npm --version
```

如果 `python --version` 沒有輸出、跳出 Microsoft Store，或顯示找不到指令，代表 PowerShell 找不到 Python。第 2 步請把 `python` 換成下列其中一種，其餘照做即可（之後的步驟都用虛擬環境裡的 Python，不受影響）：
- `py -3`（python.org 安裝程式附的 Python launcher）
- `python.exe` 的完整路徑，例如 Miniconda／Anaconda 的 `C:\Users\<你的帳號>\miniconda3\python.exe`
- 重新從 python.org 安裝，並勾選 **Add python.exe to PATH**

**macOS / Linux**：步驟相同，只有路徑和設定環境變數的寫法不同。

| Windows PowerShell | macOS / Linux（bash、zsh） |
|---|---|
| `python -m venv backend\.venv` | `python3 -m venv backend/.venv` |
| `.\backend\.venv\Scripts\python.exe` | `backend/.venv/bin/python` |
| `$env:BOARD_DB_PATH = "backend\data\board_demo.db"` | `export BOARD_DB_PATH=backend/data/board_demo.db` |
| `$env:PORT = "5001"` | `export PORT=5001` |

### 1. 下載專案

```powershell
git clone https://github.com/MiniSnow0613/ai-in-the-loop-group22.git
cd ai-in-the-loop-group22
```

### 2. 安裝後端（Flask）

在 `backend\.venv` 建立虛擬環境並安裝套件：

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

這會產生 `frontend\dist`，由 Flask 直接提供網頁，所以只需要開一個伺服器。如果 `npm install` 出錯，請看最後的「疑難排解」。

### 4. 建立 Demo 看板

```powershell
.\backend\.venv\Scripts\python.exe backend\seed_demo.py
```

成功時會顯示 `Demo board rebuilt: ...\backend\data\board_demo.db (4 members, 13 tasks)`。Demo 看板有 4 位成員、2 張 GPU，以及一個範例實驗的 13 張任務卡：用 LeRobot 訓練 Franka 機器手臂擺放餐具。流程是先在 NVIDIA Isaac Sim 蒐集三種版本的資料，接著訓練 ACT 和 Diffusion Policy，再到 Isaac Sim 評估，最後分析結果。已完成的任務排在上週，進行中的排在本週，後面的訓練、評估和分析還在 Task Pool。之後隨時再執行一次同一個指令，就能把 Demo 重設回這個初始狀態。

如果想從空白的看板開始（同樣的 4 位成員和 2 張 GPU，但沒有任務），改用：

```powershell
.\backend\.venv\Scripts\python.exe backend\create_empty_demo.py
```

它會建立 `backend\data\board_empty_demo.db`。第 5 步的 `BOARD_DB_PATH` 請改成這個檔案。

### 5. 啟動伺服器

```powershell
$env:BOARD_DB_PATH = "backend\data\board_demo.db"
$env:PORT = "5001"
.\backend\.venv\Scripts\python.exe backend\app.py
```

看到伺服器開始執行後，用瀏覽器開啟 [http://localhost:5001](http://localhost:5001)。使用期間這個 PowerShell 視窗要保持開著，按 Ctrl+C 會停止伺服器。

之後在新的 PowerShell 視窗重新啟動時，一樣執行這三行即可。`$env:` 設定的變數只對這個視窗有效。沒有設定 `BOARD_DB_PATH` 時會使用空的 `backend\data\board.db`，不是 Demo 看板；沒有設定 `PORT` 時是 5000。

### 6. 設定 AI 的 API key（在網頁上貼）

API key 只能在網頁的 **AI settings** 設定。`$env:GROQ_API_KEY` 這類環境變數會被忽略，不需要也不要在 PowerShell 裡設定。

**6.1 申請 key**（建議用 Groq，這是唯一用 prompt 測試驗證過的設定）

登入 [Groq Console 的 API Keys 頁面](https://console.groq.com/keys)，按 **Create API Key** 建立一組 key 並複製下來。Groq 的 key 通常以 `gsk_` 開頭，只會顯示一次，請先存好。

**6.2 在網頁貼上 key**

1. 先完成第 5 步，讓伺服器維持執行。
2. 在**執行伺服器的那台電腦**上開啟 [http://localhost:5001](http://localhost:5001)。從別台電腦打開的話，看得到設定畫面，但無法儲存。
3. 點右側 AI Assistant 面板右上角的 **AI settings**。
4. Provider 選 **Groq**，把 key 貼進欄位，按 **Save**。
5. 儲存後 **Model** 選單會列出這個供應商可用的免費模型。保留標著 `(default)` 的模型（Groq 是 `openai/gpt-oss-20b`）；如果換了模型，要再按一次 **Save**。

設定會立即生效，不需要重開伺服器。AI Assistant 上方應顯示 `Groq · openai/gpt-oss-20b`。

**關於 key**
- key 只由 Flask 後端讀取，不會傳到瀏覽器。儲存後 AI settings 只會顯示 `Key saved`；貼上新的 key 會取代舊的。
- 設定會存在 `backend\.env`（已被 Git 忽略），變數名稱是 `AI_PROVIDER`、`<供應商>_API_KEY` 和 `<供應商>_MODEL`（見「[環境變數一覽](#環境變數一覽)」）。之後每次啟動都會自動讀取，所以只需要貼一次。刪除 `backend\.env` 就能清掉存好的 key。
- 請不要把 key 寫進程式碼、文件或提交到 Git。
- 也可以選 **Google Gemini**（key 從 [Google AI Studio](https://aistudio.google.com/apikey) 申請）或 **OpenRouter**（key 從 [OpenRouter](https://openrouter.ai) 申請）。這兩者的回答沒有經過 prompt 測試驗證。Gemini 免費方案的輸入可能被 Google 用來改善產品，請不要輸入機密資訊。
- 選單只會列出免費模型；OpenRouter 只能選 `:free` 結尾的模型和 `openrouter/free`。Groq 和 Gemini 只要沒有在它們的後台綁定付款方式就不會收費，超過免費額度只會出現 `Rate limited`。

### 7. 試用主要功能

模型每次的回答可能不同，請檢查下列行為，而不是逐字比對任務名稱。

**AI 產生候選任務**：在 AI Assistant 輸入下列訊息後按 Enter。

| 訊息 | 預期結果 |
|---|---|
| `更新資料集，再用新版資料訓練模型` | 出現繁體中文的候選任務預覽，「訓練模型」的 **Depends on** 列出「更新資料集」。這時看板上還沒有新增任何卡片。 |
| （接著按 **Add to Task Pool**） | 新卡片出現在 **Task Pool**。 |
| `已經完成幾個任務了？` | 沒有預覽，回覆看板上已完成任務的數量和清單。 |
| `你好` / `how are you` | 沒有預覽，回覆固定的助理介紹（中文訊息回中文，英文回英文）。 |
| `幫我架一個社團網站` | 沒有預覽，回覆固定的 `我只提供模型實驗的服務`。 |

如果預覽出現 `Dependency problems`，這批任務無法加入，按 **Discard** 後換個方式描述再送出。

**排程規則**：Timeline 每位成員一欄、每列是一天，一次顯示從星期一開始的 7 天。有計畫開始和結束日期的任務才會排在 Timeline 上，其他任務（包括已有負責人的）都在 Task Pool。請先試日期（步驟 1–4）再試完成狀態（步驟 5–6），因為已完成的前置任務就不再限制日期。

1. 在 Task Pool 找到 `Train ACT policy`。它需要三份資料，Member A 的 dataset 1 已經完成，所以顯示 `Waiting for 2 prerequisites`。
2. 把它拖到 **Member A 本週星期四**。會被拒絕並顯示 `Not saved.` 開頭的訊息，因為前置任務 `Collect dataset 3: random start, noisy trajectory` 在星期四結束，後續任務必須在隔天以後開始。卡片留在 Task Pool。
3. 改拖到 **Member A 星期五**，就能儲存，按 F5 後卡片仍在。拖曳卡片的上緣或下緣可以調整日期；點開卡片在 Scheduling 區塊按 **Edit schedule** 也能修改。
4. 把 `Train Diffusion Policy` 也拖到 Member A 星期五。會顯示 `Saved with warnings`：同一人日期重疊只會警告，不會擋下。
5. 點開 Member B 的 `Collect dataset 2: random start, clean trajectory`，按 **Mark as completed**。`Train ACT policy` 改成只等待 Member C。
6. 點開 Member C 的 `Collect dataset 3: random start, noisy trajectory`，按 **Mark as completed**。`Train ACT policy` 變成 `Ready`。標為完成不會移動任何卡片。
7. 把 Timeline 上的卡拖回 Task Pool，只會清除計畫日期，負責人和前置任務都會保留。

**工時與難度**：每張卡顯示預估人力工時和 1–5 顆星的難度，成員名稱下方顯示這位成員本週的總工時。點開卡片在 Workload 區塊可以修改。設定 key 後，AI 會自動估計並標示紫色的 `AI estimate`，按 Confirm 採用或 Edit 修改。工時只是估計，不會改變日期，也和 GPU 時數分開計算。

**GPU 預約**：

1. 點開 Member D 的 `Pilot run: time one epoch of ACT and Diffusion Policy`，在 GPU 區塊按 **Needs a GPU**，時數填 4 後儲存。
2. 按 **Schedule on GPU**，畫面切到 **GPU schedule** 分頁並放好一個 4 小時的時段，可以拖曳調整，按 Book 預約。
3. 在同一張 GPU 上和這筆預約重疊的位置再新增一筆，會顯示紅色的 `Overlaps` 且無法預約；按 **Use earliest free slot** 會改到最早的空檔。
4. 點一筆預約可以 **Start job**，結束後按 **Mark finished**。
5. 右上方的 **Manage GPUs** 可以新增、改名、停用或刪除 GPU。

**多人同步**：用兩個瀏覽器（例如 Chrome 和 Edge）同時開 [http://localhost:5001](http://localhost:5001)。在其中一個移動卡片或完成任務，另一個約 5 秒內會更新。

### 8. 讓組員從其他電腦連線（同一個網路）

看板由一台電腦（主機）執行 Flask 並保存資料庫，組員只需要用瀏覽器開啟，不用下載或安裝任何東西。

第 5 步的啟動方式只接受主機自己的連線。要讓同一個區網的其他電腦連進來，主機先按 Ctrl+C 停止伺服器，再改用：

```powershell
$env:BOARD_DB_PATH = "backend\data\board_demo.db"
.\backend\.venv\Scripts\python.exe -m flask --app backend\app.py run --host 0.0.0.0 --port 5001
```

1. 主機和組員連上同一個、可互相連線的網路，例如同一個 Wi-Fi。
2. 主機在 PowerShell 執行 `ipconfig`，找到使用中網卡的 **IPv4 位址**，例如 `192.168.1.23`。
3. 組員在瀏覽器開啟 `http://<主機的 IPv4 位址>:5001`，例如 `http://192.168.1.23:5001`。
4. 請組員移動一張卡，確認主機的畫面也看得到變更。

AI 會使用主機在 AI settings 存好的 key。要新增或更換 key，請在主機上開 [http://localhost:5001](http://localhost:5001) 設定，組員的電腦無法修改。

連不上時：
- 第一次這樣啟動時，Windows 防火牆可能詢問是否允許 Python，請只允許**私人網路**。如果主機的網路類型是「公用」，防火牆會擋下連線；只有在信任這個網路時，才到「設定 → 網路和網際網路 → 目前的連線 → 網路設定檔類型」改成「私人」。
- 有些公共或訪客 Wi-Fi 不允許裝置互連，可以改用手機熱點。

**安全提醒**：本機執行的看板沒有登入功能。同一個網路上的任何人都能查看和修改看板，也能用主機的 key 呼叫 AI。只在信任的網路使用（不要在咖啡廳等公共 Wi-Fi），用完請按 Ctrl+C 停止伺服器。需要密碼保護或跨網路使用時，改用第 9 步的雲端部署。

### 9. 雲端託管與一鍵部署（Turso + Render，免信用卡）

把看板放到網路上，取得固定的 `https://...onrender.com` 網址，組員在任何網路都能用，主機不用一直開著。資料庫放在 Turso（雲端 SQLite），網站跑在 Render 的免費 Docker 方案。只需要第 1–2 步裝好的 Python，不用額外安裝 CLI。

**9.1 申請兩個 token**（都不需要信用卡）

1. **Turso Platform API token**：登入 [app.turso.tech](https://app.turso.tech)，左側 **Settings** → **API Tokens** → **Create Token**。`Name` 隨意填（例如 `deploy-script`），**Group** 保持 `All groups (organization-scoped)`，建立後複製。
2. **Render API key**：登入 [Render 的 API Keys 頁面](https://dashboard.render.com/u/settings#api-keys) → **Create API key**。填一個名稱 → **Continue** → 選你的 Workspace。權限可以直接選 **All**；要用最小權限的話，其他項目全部關閉，只開：
   - **Services**：`Web and private services, ...` 選 `Read & write`；`Environment variables and secret files` 選 `Write`
   - **Deploys**：維持預設（加上 `--no-wait` 時可不開）
   - **Workspaces**：維持預設（加上 `--render-owner` 時可不開）

   按 **Generate API key** 後立刻複製，它只會顯示一次。

這兩個 token 只在部署時使用，線上網站不會用到。部署完成後可以到兩邊的後台把它們刪除。

**9.2 執行部署腳本**

```powershell
.\backend\.venv\Scripts\python.exe scripts\deploy_cloud.py --seed-demo
```

腳本會依序詢問：

| 詢問 | 填什麼 |
|---|---|
| Turso Platform API token | 9.1 第 1 項 |
| Render API key | 9.1 第 2 項 |
| Board / service name | 看板名稱，3–48 個字元，只能用小寫英文、數字和 `-`，開頭和結尾要是英文或數字，不能和已有的服務重名（例如 `lab-board-1`） |
| Shared team passcode | 組員開網站時要輸入的共用密碼（存成 `BOARD_PASSCODE`） |

接著腳本會自動建立 Turso 資料庫、建立 Render 網站並等待建置完成（約 2–4 分鐘），最後印出 `Permanent sharable URL`。

- `--seed-demo` 會先放入和第 4 步相同的 Demo 看板；不加則從空白看板開始。
- 預設部署這個 repo **目前所在的分支**，要指定分支時加上 `--branch main`。Render 之後會在這個分支有新的 commit 時自動重新部署。
- 其他選項可用 `--help` 查看。

**9.3 使用雲端看板**

- 開啟網址，輸入一次共用密碼，之後 30 天內同一個瀏覽器不用再輸入。
- 雲端看板的 AI key 一樣在 **AI settings** 貼上，但存在 Turso 資料庫，不存在 `backend\.env`。任何已輸入密碼的組員都能設定：可以存成全隊共用的看板預設值，或只存成自己瀏覽器的個人設定（按 **Use board default** 可改回共用設定）。
- Render 免費方案閒置 15 分鐘後會休眠。下次開啟時網頁會顯示 `Waking up the server…`，約 30–50 秒後自動載入。
- 雲端主機沒有 GPU，所以 **Manage GPUs** 裡不會出現偵測本機 GPU 的按鈕，GPU 需要手動新增。

### 10. 重設 Demo 與更新程式

- **重設 Demo**：再執行一次第 4 步的 `seed_demo.py`，然後在網頁按 F5。這會清除所有分工、進度、GPU 預約和用 AI 加入的任務（伺服器執行中也可以重設）。`create_empty_demo.py` 則要先停止伺服器；如果空白看板已經存在，它會要求輸入 `REPLACE` 確認，並先備份舊檔。
- **拉取新版程式後**（`git pull`）：重新執行第 2 步的 `pip install` 和第 3 步的 `npm install`、`npm run build`，再重新啟動伺服器。不重新 build 前端的話，看到的會是舊畫面。

### 11. 執行測試

後端自動測試（不需要 API key 或網路，AI 會換成假的模型）：

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend
```

最後一行應該只有 `passed`，沒有 `failed` 或 `error`。測試使用暫存的資料庫和暫存的 `.env`，不會動到 Demo 看板或你存好的 key。

前端單元測試和建置檢查：

```powershell
cd frontend
npm test
npm run build
cd ..
```

`npm test` 應顯示 `fail 0`，`npm run build` 應以 `built in ...` 結束。

用真實 Groq 模型跑 prompt 測試（使用第 6 步存好的 key；因為 Groq 免費方案有頻率限制，每次呼叫之間會等幾秒）：

```powershell
$env:PYTHONIOENCODING = "utf-8"
.\backend\.venv\Scripts\python.exe backend\run_prompt_cases.py S N
```

`S N` 只跑任務建議相關的測試（S1–S7、N1–N8）；不加參數會跑全部，包括 GPU 和工時估計。每個測試會印出預期結果、實際回答和判定。測試案例和紀錄在 [docs/PROMPT_TESTS.md](docs/PROMPT_TESTS.md)。

### 環境變數一覽

**啟動伺服器前在 PowerShell 設定**（只影響當下的視窗）：

| 變數 | 必填 | 用途 | 沒設定時 |
|---|---|---|---|
| `BOARD_DB_PATH` | 建議 | 看板使用的 SQLite 檔案，例如 `backend\data\board_demo.db` | `backend\data\board.db`（空看板） |
| `PORT` | 否 | `python backend\app.py` 使用的 port | `5000` |
| `BOARD_ESTIMATE_BACKLOG` | 否 | 設為 `0` 時，啟動時不讓 AI 補估缺少的工時 | 會補估 |

**AI 設定，存在 `backend\.env`**：由網頁的 **AI settings** 寫入（第 6 步），伺服器只從這個檔案讀取。在 PowerShell 用 `$env:` 設定這些變數**沒有作用**。

| 變數 | 用途 |
|---|---|
| `AI_PROVIDER` | 使用的供應商：`groq`（建議）、`openrouter` 或 `gemini`。沒設定時是 `openrouter` |
| `GROQ_API_KEY` / `GROQ_MODEL` | Groq 的 key 和模型（預設 `openai/gpt-oss-20b`） |
| `OPENROUTER_API_KEY` / `OPENROUTER_MODEL` | OpenRouter 的 key 和模型（預設 `openrouter/free`，只能選免費模型） |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | Google Gemini 的 key 和模型（預設 `gemini-flash-latest`） |

雲端看板的 AI 設定同樣由 AI settings 寫入，但存在 Turso 資料庫（第 9.3 步）。

**雲端部署**：`deploy_cloud.py` 會自動在 Render 設定前三個變數，不需要手動設定。

| 變數 | 必填 | 用途 |
|---|---|---|
| `TURSO_DATABASE_URL` | 雲端必填 | Turso 資料庫網址。有設定時改用 Turso，不使用 `BOARD_DB_PATH` |
| `TURSO_AUTH_TOKEN` | 雲端必填 | 連線 Turso 資料庫的 token |
| `BOARD_PASSCODE` | 雲端必填 | 共用密碼。沒設定時不需要密碼（本機就是這樣） |
| `SESSION_SECRET` | 否 | 簽署登入 cookie 的金鑰。沒設定時使用 `BOARD_PASSCODE` |
| `TURSO_API_TOKEN`、`RENDER_API_KEY` | 否 | 只給 `deploy_cloud.py` 用：先設定好就不會再詢問 9.1 的兩個 token |

### 疑難排解

- **`npm install` 出現 `The "file" argument must be of type string. Received undefined`**：PowerShell 裡少了 `ComSpec` 環境變數（常見於 Anaconda 的 `(base)` 視窗）。先執行 `$env:ComSpec = "$env:SystemRoot\System32\cmd.exe"`，刪掉 `frontend\node_modules` 後再重新 `npm install`。
- **PowerShell 說不能執行 `npm.ps1`**：改用 `npm.cmd install` 和 `npm.cmd run build`。
- **刪除 `node_modules` 時出現 `EPERM`**：有程式正在使用裡面的檔案，先關掉 VS Code 或開著這個資料夾的視窗再試。
- **`no API key` 或 `API key missing`**：目前選的供應商沒有存好 key。在主機上開 AI settings 貼上 key 並按 Save（第 6 步）。設定 `$env:GROQ_API_KEY` 沒有作用。
- **`API key rejected`**：key 貼錯或已失效。到供應商後台重新建立一組，再到 AI settings 貼上。
- **`cannot find the model`（HTTP 404）**：供應商不再提供選的模型，到 AI settings 換一個。
- **換了模型後回答格式不對**：只有 Groq `openai/gpt-oss-20b` 經過 prompt 測試驗證，請在 AI settings 換回這個模型。
- **`Rate limited`（HTTP 429）**：超過免費方案每分鐘的次數限制。等訊息上的秒數（或約一分鐘）再送出。
- **`Unexpected answer from the model`**：模型偶爾會回傳格式錯誤的 JSON，再送一次即可。
- **網頁顯示 `Frontend not built`**：執行第 3 步後重新啟動伺服器。
- **5001 port 已被占用**：停掉另一個伺服器，或改用其他 port，例如 `$env:PORT = "5002"`，再開啟對應的網址。
- **看板資料怪怪的或是舊資料**：依第 10 步重設 Demo。
- **啟動時想關掉 AI 自動補估工時**：啟動前先在同一個視窗執行 `$env:BOARD_ESTIMATE_BACKLOG = "0"`。
- **建立 Render API key 時出現 `Unable to create your API key. Please try again.`**：通常是暫時的網路問題、頁面停留太久，或 key 名稱和已有的重複。再按一次 **Generate API key**；還是不行就重新整理頁面，換一個新的名稱再建立。

## 專案結構

| 路徑 | 內容 |
|---|---|
| `backend/app.py` | Flask 伺服器、所有 `/api/...` 路由，也提供建置好的前端網頁 |
| `backend/schedule.py` | 排程驗證：前置任務的日期、同一人日期重疊的警告 |
| `backend/ai_suggest.py` | 送給模型的 prompt（`SYSTEM_PROMPT`）、供應商設定和固定回覆 |
| `backend/gpu.py` | GPU 管理、預約和本機 GPU 偵測 |
| `backend/db.py` | 資料庫連線：本機 SQLite 或雲端 Turso |
| `backend/auth.py` | 雲端看板的共用密碼登入 |
| `backend/ai_store.py` | 雲端看板把 AI 設定存在 Turso |
| `backend/wsgi.py`、`Dockerfile`、`render.yaml` | 雲端（Render）的啟動設定 |
| `scripts/deploy_cloud.py` | 一鍵建立 Turso 資料庫和 Render 網站 |
| `backend/seed_demo.py`、`backend/create_empty_demo.py` | 建立 Demo 看板和空白看板 |
| `backend/test_*.py` | 後端測試（pytest） |
| `backend/run_prompt_cases.py` | 用真實模型跑 prompt 測試 |
| `backend/data/` | 執行時產生的 SQLite 資料庫（Git 忽略） |
| `frontend/src/` | React 前端（`App.jsx` 是主畫面） |
| `docs/` | 決策紀錄、開發規範、評估計畫和 prompt 測試紀錄 |

## 專案文件

- [Contributors](CONTRIBUTORS.md)
- [AI Usage Guidelines](docs/AI_USAGE_GUIDELINES.md)
- [Development Guidelines](docs/DEVELOPMENT_GUIDELINES.md)
- [Decisions Log](docs/DECISIONS.md)
- [Evaluation Plan](docs/EVALUATION_PLAN.md)
- [Prompt Tests](docs/PROMPT_TESTS.md)
- [Walking Skeleton](docs/walking_skeleton.md)
- [Merge Day](docs/merge_day.md)
- [Project Checkpoint 1](docs/Group22_CP1.pdf)
- [Project Checkpoint 2](docs/Group22_CP2.pdf)
