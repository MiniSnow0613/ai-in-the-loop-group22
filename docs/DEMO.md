# Demo 看板與功能試用

這份文件說明怎麼建立 Demo 看板，並一步一步試用主要功能。安裝和啟動請先照 [README](../README.md) 做完。指令都在專案根目錄的 Windows PowerShell 執行（macOS／Linux 把 `.\backend\.venv\Scripts\python.exe` 換成 `backend/.venv/bin/python`）。

## 建立 Demo 看板

```powershell
.\backend\.venv\Scripts\python.exe backend\seed_demo.py
```

成功時會顯示 `Demo board rebuilt: ...\backend\data\board_demo.db (4 members, 13 tasks)`。Demo 看板有 4 位成員、2 張 GPU，以及一個範例實驗的 13 張任務卡：用 LeRobot 訓練 Franka 機器手臂擺放餐具。流程是先在 NVIDIA Isaac Sim 蒐集三種版本的資料，接著訓練 ACT 和 Diffusion Policy，再到 Isaac Sim 評估，最後分析結果。已完成的任務排在上週，進行中的排在本週，後面的訓練、評估和分析還在 Task Pool。

用 Demo 看板啟動伺服器：

```powershell
$env:BOARD_DB_PATH = "backend\data\board_demo.db"
$env:PORT = "5001"
.\backend\.venv\Scripts\python.exe backend\app.py
```

然後開啟 [http://localhost:5001](http://localhost:5001)。

如果想從空白的看板開始（同樣的 4 位成員和 2 張 GPU，但沒有任務），改用 `backend\create_empty_demo.py`，它會建立 `backend\data\board_empty_demo.db`，`BOARD_DB_PATH` 請改成這個檔案。

### 重設 Demo

再執行一次 `seed_demo.py`，然後在網頁按 F5。這會清除所有分工、進度、GPU 預約和用 AI 加入的任務（伺服器執行中也可以重設）。`create_empty_demo.py` 則要先停止伺服器；如果空白看板已經存在，它會要求輸入 `REPLACE` 確認，並先備份舊檔。

## 試用主要功能

模型每次的回答可能不同，請檢查下列行為，而不是逐字比對任務名稱。

### AI 產生候選任務

需要先設定 API key（見 README）。在 AI Assistant 輸入下列訊息後按 Enter。

| 訊息 | 預期結果 |
|---|---|
| `更新資料集，再用新版資料訓練模型` | 出現繁體中文的候選任務預覽，「訓練模型」的 **Depends on** 列出「更新資料集」。這時看板上還沒有新增任何卡片。 |
| （接著按 **Add to Task Pool**） | 新卡片出現在 **Task Pool**。 |
| `已經完成幾個任務了？` | 沒有預覽，回覆看板上已完成任務的數量和清單。 |
| `你好` / `how are you` | 沒有預覽，回覆固定的助理介紹（中文訊息回中文，英文回英文）。 |
| `幫我架一個社團網站` | 沒有預覽，回覆固定的 `我只提供模型實驗的服務`。 |

如果預覽出現 `Dependency problems`，這批任務無法加入，按 **Discard** 後換個方式描述再送出。

### 排程規則

Timeline 每位成員一欄，一次顯示從星期一開始的 7 天，每天再細分成小時（左邊標出 06:00、12:00、18:00，紅線是現在時間）。任務有計畫的開始和結束時間（以半小時為單位，結束時間是任務做完的時刻）才會排在 Timeline 上，其他任務（包括已有負責人的）都在 Task Pool。卡片放下或拉邊緣時會對齊整點，拖曳時會先用虛線框顯示會落在哪裡。從 Task Pool 拖出的新卡，有 GPU 時數的任務長度等於 GPU 要跑的時間，其他任務預設排一天；Timeline 上的卡移動時長度不變。請先試時間（步驟 1–4）再試完成狀態（步驟 5–6），因為已完成的前置任務就不再限制時間。

1. 在 Task Pool 找到 `Train ACT policy`。它需要三份資料，Member A 的 dataset 1 已經完成，所以顯示 `Waiting for 2 prerequisites`。
2. 把它拖到 **Member A 本週星期四 12:00**。會被拒絕並顯示 `Not saved.` 開頭的訊息，因為前置任務 `Collect dataset 3: random start, noisy trajectory` 在星期四 18:00 結束，後續任務要等它結束（18:00 或之後）才能開始。卡片留在 Task Pool。
3. 改拖到 **Member A 星期五 09:00**，就能儲存，按 F5 後卡片仍在。拖曳卡片的上緣或下緣可以調整開始或結束時間；點開卡片在 Scheduling 區塊按 **Edit schedule** 也能直接輸入日期和時間。
4. 把 `Train Diffusion Policy` 也拖到 Member A 星期五 09:00。會顯示 `Saved with warnings`：同一人時間重疊只會警告，不會擋下；重疊的卡片會並排顯示。
5. 點開 Member B 的 `Collect dataset 2: random start, clean trajectory`，按 **Mark as completed**。`Train ACT policy` 改成只等待 Member C。
6. 點開 Member C 的 `Collect dataset 3: random start, noisy trajectory`，按 **Mark as completed**。`Train ACT policy` 變成 `Ready`。標為完成不會移動任何卡片。
7. 把 Timeline 上的卡拖回 Task Pool，只會清除計畫時間，負責人和前置任務都會保留。

### 工時與難度

每張卡顯示預估人力工時和 1–5 顆星的難度，成員名稱下方顯示這位成員本週的總工時。點開卡片在 Workload 區塊可以修改。設定 key 後，AI 會自動估計並標示紫色的 `AI estimate`，按 Confirm 採用或 Edit 修改。工時只是估計，不會改變計畫時間，也和 GPU 時數分開計算。

### GPU 預約

1. 點開 Member D 的 `Pilot run: time one epoch of ACT and Diffusion Policy`，在 GPU 區塊按 **Needs a GPU**，時數填 4 後儲存。
2. 按 **Schedule on GPU**，畫面切到 **GPU schedule** 分頁並放好一個 4 小時的時段，可以拖曳調整，按 Book 預約。
3. 在同一張 GPU 上和這筆預約重疊的位置再新增一筆，會顯示紅色的 `Overlaps` 且無法預約；按 **Use earliest free slot** 會改到最早的空檔。
4. 點一筆預約可以 **Start job**，結束後按 **Mark finished**。
   預約是未來的計畫：現在之前的時段會以灰色斜紋顯示、不能點選，新的或移動過的預約只能從現在之後開始，改結束時間也必須晚於現在（伺服器同樣會檢查）。
   預約和 Timeline 上任務的時間會同步：移動預約或改變預約長度時，任務的開始和結束會跟著移動同樣的時間（如果排程規則不允許，就只延長到涵蓋預約；原本的時間還涵蓋得住就不變）。替任務新增預約時，任務會延長到涵蓋預約，完全錯開時則移到預約的時間（還在 Task Pool、但已有負責人的任務會直接排到預約的時間）；在 Timeline 上移動任務（長度不變）時，它還沒開始的預約也會跟著移動同樣的時間。如果另一邊跟不上（例如任務會變成早於前置任務結束、移動後的預約和別人重疊或落在過去、或縮短任務後有預約或正在跑的 job 落在外面），整個變更都不會儲存，並顯示原因。把任務拖回 Task Pool 時預約會保留在原處。
5. 右上方的 **Manage GPUs** 可以新增、改名、停用或刪除 GPU。

### 本機 GPU

伺服器所在的電腦如果有 NVIDIA GPU，GPU schedule 會每幾秒用 `nvidia-smi` 讀取它們的型號、記憶體 (VRAM)、使用率和正在跑的程式。

- 本機有 GPU 還不在排程上時，上方會出現 **Add to schedule**（同 Manage GPUs 裡的 **Detect GPUs on this machine**），把它們以 `電腦名稱 / GPU 0` 加入，並記下型號和記憶體。
- 每張本機 GPU 的名稱下方顯示 `Idle` 或 `In use · 使用率 · 已用 / 總記憶體`；使用中時，今天那一列底部會有一條斜紋，從伺服器第一次看到它在忙到現在。沒有預約卻在使用時會變紅，並在上方提醒「In use without a booking」。這只是顯示，不會自動建立或移動預約。
- AI 估計 GPU 時數時，會收到團隊 GPU 的數量、型號和記憶體（排程上啟用中的 GPU；如果都沒有型號和記憶體資訊，就用本機偵測到的 GPU），小顯卡或記憶體不夠時會估得比較久。

### Timeline 上的 GPU 空閒提示

左邊日期欄的細色條顯示什麼時候有 GPU 可用：深綠 = 全部空閒、淺綠 = 部分使用中、紅色斜紋 = 沒有空的。拖曳或拉長需要 GPU 的任務時，整個 Timeline 會改成顯示「這個任務能用的 GPU」（依記憶體和一次要用幾張）何時空閒，虛線框也會寫出放在這裡 GPU 夠不夠。顏色只是提示，存檔時仍由伺服器檢查。

### GPU 資源與排程順序

兩個任務即使沒有前後依賴，只要 GPU 不夠同時跑，在 Timeline 上也要排成一前一後。

- 在任務的 GPU 區塊按 **Edit GPU needs**，可以填 GPU 總時數、**GPUs at once**（一次要用幾張，空白 = 1）和 **Memory per GPU (GB)**（每張要多少記憶體，空白 = 任何 GPU 都可以）。
- 需求超過看板上啟用中的 GPU（例如要 40 GB 但最大的只有 24 GB，或要 4 張但只有 2 張）時，GPU 區塊會顯示黃色警告。
- 同一段時間內，排在其中的 GPU 任務還需要的時數加起來，不能超過這段時間 GPU 的空閒時間（每張啟用中的 GPU 每小時都能用，扣掉別人的預約；已完成的預約不再計算）。超過時會顯示紅色的 Conflict，並建議把其中一個改到另一個結束之後開始。一個任務的 GPU 時數分給一次用的張數後，也要在它自己的計畫時間內跑得完。把任務拖到這種時間會被拒絕、不會儲存；修改 GPU 需求或停用 GPU 造成的問題則照樣儲存，並在卡片上標示。系統不會自動移動任何任務。
- 試試看：Demo 有 2 張 24 GB 的 GPU。在 Task Pool 先把 `Train ACT policy` 和 `Train Diffusion Policy` 都設成 GPU 時數 60、GPUs at once 2（各自一次用兩張，跑 30 小時）。把第一個拖到 Member A 星期五 09:00（新卡會自動排 30 小時，等於 GPU 要跑的時間），再把第二個拖到 Member B 同一時間：兩個加起來要 120 小時，但這 30 小時裡兩張 GPU 只有 60 小時，所以會被拒絕；改拖到第一個結束的時間（星期六 15:00）或之後開始就可以儲存。

### 多人同步

用兩個瀏覽器（例如 Chrome 和 Edge）同時開 [http://localhost:5001](http://localhost:5001)。在其中一個移動卡片或完成任務，另一個約 5 秒內會更新。
