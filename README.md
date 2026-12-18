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

以下步驟從零開始把專案跑起來，適用於 **Windows PowerShell**。除了第 1 步，所有指令都在專案根目錄（同時看得到 `backend` 和 `frontend` 的資料夾）執行。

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

之後在新的 PowerShell 視窗重新啟動時，一樣執行這三行即可。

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
- 設定會存在 `backend\.env`（已被 Git 忽略），之後每次啟動都會自動讀取，所以只需要貼一次。刪除 `backend\.env` 就能清掉存好的 key。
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

**排程規則**：Timeline 每位成員一欄，一次顯示從星期一開始的 7 天，每天再細分成小時（左邊標出 06:00、12:00、18:00，紅線是現在時間）。任務有計畫的開始和結束時間（以半小時為單位，結束時間是任務做完的時刻）才會排在 Timeline 上，其他任務（包括已有負責人的）都在 Task Pool。卡片放下或拉邊緣時會對齊整點，拖曳時會先用虛線框顯示會落在哪裡。從 Task Pool 拖出的新卡，有 GPU 時數的任務長度等於 GPU 要跑的時間，其他任務預設排一天；Timeline 上的卡移動時長度不變。請先試時間（步驟 1–4）再試完成狀態（步驟 5–6），因為已完成的前置任務就不再限制時間。

1. 在 Task Pool 找到 `Train ACT policy`。它需要三份資料，Member A 的 dataset 1 已經完成，所以顯示 `Waiting for 2 prerequisites`。
2. 把它拖到 **Member A 本週星期四 12:00**。會被拒絕並顯示 `Not saved.` 開頭的訊息，因為前置任務 `Collect dataset 3: random start, noisy trajectory` 在星期四 18:00 結束，後續任務要等它結束（18:00 或之後）才能開始。卡片留在 Task Pool。
3. 改拖到 **Member A 星期五 09:00**，就能儲存，按 F5 後卡片仍在。拖曳卡片的上緣或下緣可以調整開始或結束時間；點開卡片在 Scheduling 區塊按 **Edit schedule** 也能直接輸入日期和時間。
4. 把 `Train Diffusion Policy` 也拖到 Member A 星期五 09:00。會顯示 `Saved with warnings`：同一人時間重疊只會警告，不會擋下；重疊的卡片會並排顯示。
5. 點開 Member B 的 `Collect dataset 2: random start, clean trajectory`，按 **Mark as completed**。`Train ACT policy` 改成只等待 Member C。
6. 點開 Member C 的 `Collect dataset 3: random start, noisy trajectory`，按 **Mark as completed**。`Train ACT policy` 變成 `Ready`。標為完成不會移動任何卡片。
7. 把 Timeline 上的卡拖回 Task Pool，只會清除計畫時間，負責人和前置任務都會保留。

**工時與難度**：每張卡顯示預估人力工時和 1–5 顆星的難度，成員名稱下方顯示這位成員本週的總工時。點開卡片在 Workload 區塊可以修改。設定 key 後，AI 會自動估計並標示紫色的 `AI estimate`，按 Confirm 採用或 Edit 修改。工時只是估計，不會改變計畫時間，也和 GPU 時數分開計算。

**GPU 預約**：

1. 點開 Member D 的 `Pilot run: time one epoch of ACT and Diffusion Policy`，在 GPU 區塊按 **Needs a GPU**，時數填 4 後儲存。
2. 按 **Schedule on GPU**，畫面切到 **GPU schedule** 分頁並放好一個 4 小時的時段，可以拖曳調整，按 Book 預約。
3. 在同一張 GPU 上和這筆預約重疊的位置再新增一筆，會顯示紅色的 `Overlaps` 且無法預約；按 **Use earliest free slot** 會改到最早的空檔。
4. 點一筆預約可以 **Start job**，結束後按 **Mark finished**。
   預約是未來的計畫：現在之前的時段會以灰色斜紋顯示、不能點選，新的或移動過的預約只能從現在之後開始，改結束時間也必須晚於現在（伺服器同樣會檢查）。
   預約和 Timeline 上任務的時間會同步：移動預約或改變預約長度時，任務的開始和結束會跟著移動同樣的時間（如果排程規則不允許，就只延長到涵蓋預約；原本的時間還涵蓋得住就不變）。替任務新增預約時，任務會延長到涵蓋預約，完全錯開時則移到預約的時間（還在 Task Pool、但已有負責人的任務會直接排到預約的時間）；在 Timeline 上移動任務（長度不變）時，它還沒開始的預約也會跟著移動同樣的時間。如果另一邊跟不上（例如任務會變成早於前置任務結束、移動後的預約和別人重疊或落在過去、或縮短任務後有預約或正在跑的 job 落在外面），整個變更都不會儲存，並顯示原因。把任務拖回 Task Pool 時預約會保留在原處。
5. 右上方的 **Manage GPUs** 可以新增、改名、停用或刪除 GPU。

**本機 GPU**：伺服器所在的電腦如果有 NVIDIA GPU，GPU schedule 會每幾秒用 `nvidia-smi` 讀取它們的型號、記憶體 (VRAM)、使用率和正在跑的程式。

- 本機有 GPU 還不在排程上時，上方會出現 **Add to schedule**（同 Manage GPUs 裡的 **Detect GPUs on this machine**），把它們以 `電腦名稱 / GPU 0` 加入，並記下型號和記憶體。
- 每張本機 GPU 的名稱下方顯示 `Idle` 或 `In use · 使用率 · 已用 / 總記憶體`；使用中時，今天那一列底部會有一條斜紋，從伺服器第一次看到它在忙到現在。沒有預約卻在使用時會變紅，並在上方提醒「In use without a booking」。這只是顯示，不會自動建立或移動預約。
- AI 估計 GPU 時數時，會收到團隊 GPU 的數量、型號和記憶體（排程上啟用中的 GPU；如果都沒有型號和記憶體資訊，就用本機偵測到的 GPU），小顯卡或記憶體不夠時會估得比較久。

**Timeline 上的 GPU 空閒提示**：左邊日期欄的細色條顯示什麼時候有 GPU 可用：深綠 = 全部空閒、淺綠 = 部分使用中、紅色斜紋 = 沒有空的。拖曳或拉長需要 GPU 的任務時，整個 Timeline 會改成顯示「這個任務能用的 GPU」（依記憶體和一次要用幾張）何時空閒，虛線框也會寫出放在這裡 GPU 夠不夠。顏色只是提示，存檔時仍由伺服器檢查。

**GPU 資源與排程順序**：兩個任務即使沒有前後依賴，只要 GPU 不夠同時跑，在 Timeline 上也要排成一前一後。

- 在任務的 GPU 區塊按 **Edit GPU needs**，可以填 GPU 總時數、**GPUs at once**（一次要用幾張，空白 = 1）和 **Memory per GPU (GB)**（每張要多少記憶體，空白 = 任何 GPU 都可以）。
- 需求超過看板上啟用中的 GPU（例如要 40 GB 但最大的只有 24 GB，或要 4 張但只有 2 張）時，GPU 區塊會顯示黃色警告。
- 同一段時間內，排在其中的 GPU 任務還需要的時數加起來，不能超過這段時間 GPU 的空閒時間（每張啟用中的 GPU 每小時都能用，扣掉別人的預約；已完成的預約不再計算）。超過時會顯示紅色的 Conflict，並建議把其中一個改到另一個結束之後開始。一個任務的 GPU 時數分給一次用的張數後，也要在它自己的計畫時間內跑得完。把任務拖到這種時間會被拒絕、不會儲存；修改 GPU 需求或停用 GPU 造成的問題則照樣儲存，並在卡片上標示。系統不會自動移動任何任務。
- 試試看：Demo 有 2 張 24 GB 的 GPU。在 Task Pool 先把 `Train ACT policy` 和 `Train Diffusion Policy` 都設成 GPU 時數 60、GPUs at once 2（各自一次用兩張，跑 30 小時）。把第一個拖到 Member A 星期五 09:00（新卡會自動排 30 小時，等於 GPU 要跑的時間），再把第二個拖到 Member B 同一時間：兩個加起來要 120 小時，但這 30 小時裡兩張 GPU 只有 60 小時，所以會被拒絕；改拖到第一個結束的時間（星期六 15:00）或之後開始就可以儲存。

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

**安全提醒**：看板沒有登入功能。同一個網路上的任何人都能查看和修改看板，也能用主機的 key 呼叫 AI。只在信任的網路使用（不要在咖啡廳等公共 Wi-Fi），用完請按 Ctrl+C 停止伺服器。

#### 從其他網路連線（SSH tunnel）

主機是有 SSH 帳號的伺服器（例如實驗室的 GPU 機器）時，不需要開放任何連接埠，也不用密碼或 HTTPS：用第 5 步的方式啟動（只接受主機自己的連線），每個人再用自己的 SSH 帳號建立 tunnel。

主機（Linux）啟動：

```bash
BOARD_DB_PATH=backend/data/board_demo.db PORT=5001 backend/.venv/bin/python backend/app.py
```

每個想看網頁的人在自己的電腦執行（保持這個視窗開著）：

```bash
ssh -N -L 5001:127.0.0.1:5001 <帳號>@<主機位址>
```

然後開啟 [http://localhost:5001](http://localhost:5001)。如果自己電腦的 5001 已被占用，把第一個 `5001` 換成別的號碼（例如 `-L 5002:127.0.0.1:5001`，再開 `http://localhost:5002`）。VS Code Remote-SSH 的 **Ports** 面板轉送 5001 也可以。

能連上看板的只有能 SSH 登入主機的人，連線也由 SSH 加密。注意：經過 tunnel 的請求在伺服器看來都來自主機本身，所以每個透過 tunnel 連線的人都能修改 **AI settings**。

### 9. 雲端託管與一鍵部署（Turso + Render，免信用卡）

如果想讓組員在不同網路隨時存取看板、且主機不需要一直開著 Flask 伺服器，可用 **Turso（雲端 SQLite）+ Render（免費 Docker 方案）** 取得永久分享網址。只需 Python 3.11+（不需安裝額外 CLI 或 WSL）：

```powershell
python scripts/deploy_cloud.py
```

（若想預先匯入 LeRobot Demo 資料，可加上 `--seed-demo`；預設使用目前的 Git 分支，也可用 `--branch main` 指定。）

腳本會引導輸入 **Turso Platform API token**、**Render API key**、看板名稱（`3–48` 字元，限小寫英數 `a-z`、`0-9` 與 `-`，開頭和結尾須為英數且不可與現有服務重複）與共用團隊密碼（`BOARD_PASSCODE`），自動建立資料庫與網站並印出永久 `https://...onrender.com` 網址。過程中**不需要輸入任何 AI API key**：

**申請兩個 API Token（皆不需信用卡；沒有到期日欄位，部署完成後再到後台撤銷即可）：**

1. **Turso Platform API token**
   1. 登入 `https://app.turso.tech`（免費 Starter 方案）。
   2. 左側欄點 **Settings** → **API Tokens** → **Create Token**。
   3. 填入任意 `Name`（例如 `deploy-script`），**Group (optional)** 維持預設 **`All groups (organization-scoped)`** → 點 **Create Token** 並複製。

2. **Render API key**
   1. 登入 `https://dashboard.render.com`（免費方案）。
   2. 點右上角**帳號頭像（Account menu）** → **Account settings** → 右側目錄點 **API Keys**（或直接開啟 `https://dashboard.render.com/u/settings#api-keys`）→ 點 **Create API key**。
   3. **Step 1（Name）**：填入不重複的 `API key name`（例如 `deploy-script`，上限 32 字元）→ 點 **Continue**。
   4. **Step 2（Workspace）**：點選你的 Workspace（例如 **My Workspace**）。
   5. **Step 3（Permissions）**：
      - **最小權限（建議）**：其餘開關（`Workflows`、`Sandboxes`、`Shared filesystems`、`Monitoring`、`Postgres`、`Key Value`、`Projects`、`Environment groups`、`Blueprints`、`Audit logs`）全部保持關閉（OFF），只開啟以下三項：
        - **Services** → 開啟：**Web and private services, static sites, background workers, and cron jobs** 改選 **`Read & write`**；**Environment variables and secret files** 改選 **`Write`**
        - **Deploys** → 開啟（若加上 `--no-wait` 可不開）：**Deployment information** 維持預設 **`Read`**；**Run deployments** 維持預設 **`—`**
        - **Workspaces** → 開啟（若指定 `--render-owner` ID 可不開）：**Members, notifications, webhooks, and log and metric streams** 維持預設 **`Read`**
      - **快速選項**：若部署完就會立刻撤銷這把 key，也可在 Step 3 直接點 **`All`**，不用逐項切換下拉選單。
   6. 點 **Generate API key** 並立刻複製（只顯示一次）。部署完成後回到 **API Keys** 將此 key 刪除（Revoke）即可，線上網站不會用到它。
   7. **排解**：若出現紅色 `Unable to create your API key. Please try again.`，通常是暫時性的網路／DNS 波動（`api.render.com` 解析逾時）、頁面狀態過期，或 key 名稱重複；再按一次 **Generate API key**，或重新整理頁面並改用新的 key 名稱即可。

- 組員開啟網址並輸入一次 `BOARD_PASSCODE` 即可存取（以 `HttpOnly` Cookie 記住 30 天）。
- 任一已解鎖的組員都能打開右上角的 **AI settings** 選擇供應商、模型並貼上 API key，設定會自動儲存在 Turso 雲端資料庫中（不靠 `backend/.env`）。可勾選存為看板預設值供全隊共用，或儲存個人設定覆蓋預設值（可隨時按 **Use board default** 還原）。
- Render 免費方案在閒置 15 分鐘後會休眠，下次開啟時網頁會自動顯示「Waking up the server…」並重試約 30–50 秒；在雲端環境沒有 `nvidia-smi` 時，**Manage GPUs** 會自動隱藏本機 GPU 偵測按鈕。

### 10. 重設 Demo 與更新程式

- **重設 Demo**：再執行一次第 4 步的 `seed_demo.py`，然後在網頁按 F5。這會清除所有分工、進度、GPU 預約和用 AI 加入的任務（伺服器執行中也可以重設）。`create_empty_demo.py` 則要先停止伺服器；如果空白看板已經存在，它會要求輸入 `REPLACE` 確認，並先備份舊檔。
- **拉取新版程式後**（`git pull`）：重新執行第 2 步的 `pip install` 和第 3 步的 `npm install`、`npm run build`，再重新啟動伺服器。不重新 build 前端的話，看到的會是舊畫面。

### 11. 執行測試

後端自動測試（不需要 API key 或網路，AI 會換成假的模型）：

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend
```

前端單元測試：

```powershell
cd frontend
npm test
cd ..
```

用真實 Groq 模型跑 prompt 測試（使用第 6 步存好的 key；因為 Groq 免費方案有頻率限制，每次呼叫之間會等幾秒）：

```powershell
$env:PYTHONIOENCODING = "utf-8"
.\backend\.venv\Scripts\python.exe backend\run_prompt_cases.py S N
```

`S N` 只跑任務建議相關的測試（S1–S7、N1–N8）；不加參數會跑全部，包括 GPU 和工時估計。每個測試會印出預期結果、實際回答和判定。測試案例和紀錄在 [docs/PROMPT_TESTS.md](docs/PROMPT_TESTS.md)。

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

## 專案文件

- [Contributors](CONTRIBUTORS.md)
- [AI Usage Guidelines](docs/AI_USAGE_GUIDELINES.md)
- [Development Guidelines](docs/DEVELOPMENT_GUIDELINES.md)
- [Decisions Log](docs/DECISIONS.md)
- [Evaluation Plan](docs/EVALUATION_PLAN.md)
- [Prompt Tests](docs/PROMPT_TESTS.md)
- [Project Checkpoint 1](docs/Group22_CP1.pdf)
- [Project Checkpoint 2](docs/Group22_CP2.pdf)
