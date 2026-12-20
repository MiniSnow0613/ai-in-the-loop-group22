# 從其他網路連線與雲端部署

README 說明了在本機和同一個區網使用看板。這份文件說明另外兩種方式：

- [SSH tunnel](#ssh-tunnel)：看板放在有 SSH 帳號的伺服器（例如實驗室的 GPU 機器），組員從任何網路連線。
- [雲端部署（Turso + Render）](#雲端部署turso--render免信用卡)：看板放在雲端，主機不用一直開著。

## SSH tunnel

主機是有 SSH 帳號的伺服器時，不需要開放任何連接埠，也不用密碼或 HTTPS：伺服器只接受主機自己的連線，每個人再用自己的 SSH 帳號建立 tunnel。

主機（Linux）先照 README 安裝並建立空白看板（`backend/.venv/bin/python backend/create_empty_demo.py`），再啟動：

```bash
BOARD_DB_PATH=backend/data/board_empty_demo.db PORT=5001 backend/.venv/bin/python backend/app.py
```

每個想看網頁的人在自己的電腦執行（保持這個視窗開著）：

```bash
ssh -N -L 5001:127.0.0.1:5001 <帳號>@<主機位址>
```

然後開啟 [http://localhost:5001](http://localhost:5001)。如果自己電腦的 5001 已被占用，把第一個 `5001` 換成別的號碼（例如 `-L 5002:127.0.0.1:5001`，再開 `http://localhost:5002`）。VS Code Remote-SSH 的 **Ports** 面板轉送 5001 也可以。

能連上看板的只有能 SSH 登入主機的人，連線也由 SSH 加密。注意：經過 tunnel 的請求在伺服器看來都來自主機本身，所以每個透過 tunnel 連線的人都能修改 **AI settings**。

## 雲端部署（Turso + Render，免信用卡）

如果想讓組員在不同網路隨時存取看板、且主機不需要一直開著 Flask 伺服器，可用 **Turso（雲端 SQLite）+ Render（免費 Docker 方案）** 取得永久分享網址。只需 Python 3.11+（不需安裝額外 CLI 或 WSL）：

```powershell
python scripts/deploy_cloud.py
```

（若想預先匯入 LeRobot Demo 資料，可加上 `--seed-demo`；預設使用目前的 Git 分支，也可用 `--branch main` 指定。）

腳本會引導輸入 **Turso Platform API token**、**Render API key**、看板名稱（`3–48` 字元，限小寫英數 `a-z`、`0-9` 與 `-`，開頭和結尾須為英數且不可與現有服務重複）與共用團隊密碼（`BOARD_PASSCODE`），自動建立資料庫與網站並印出永久 `https://...onrender.com` 網址。過程中**不需要輸入任何 AI API key**。

### 申請兩個 API token

兩者都不需信用卡；沒有到期日欄位，部署完成後再到後台撤銷即可。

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

### 部署之後

- 組員開啟網址並輸入一次 `BOARD_PASSCODE` 即可存取（以 `HttpOnly` Cookie 記住 30 天）。
- 任一已解鎖的組員都能打開右上角的 **AI settings** 選擇供應商、模型並貼上 API key，設定會自動儲存在 Turso 雲端資料庫中（不靠 `backend/.env`）。可勾選存為看板預設值供全隊共用，或儲存個人設定覆蓋預設值（可隨時按 **Use board default** 還原）。
- Render 免費方案在閒置 15 分鐘後會休眠，下次開啟時網頁會自動顯示「Waking up the server…」並重試約 30–50 秒；在雲端環境沒有 `nvidia-smi` 時，**Manage GPUs** 會自動隱藏本機 GPU 偵測按鈕。
- 雲端伺服器的環境變數（`TURSO_DATABASE_URL`、`TURSO_AUTH_TOKEN`、`BOARD_PASSCODE`）由腳本設定在 Render 上，不需要自己填。選填的 `SESSION_SECRET` 會混進登入 Cookie 的簽章；要設定的話，到 Render 服務的 **Environment** 頁面新增。
