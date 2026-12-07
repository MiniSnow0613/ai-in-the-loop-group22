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

## How to Run (Groq)

These steps reproduce the prototype from a fresh clone. They are written for **Windows PowerShell**; run every command from the folder named in the step. The AI Assistant uses Groq with the model `openai/gpt-oss-20b`.

### 0. Prerequisites

- [Git](https://git-scm.com/downloads)
- [Python](https://www.python.org/downloads/) 3.11 or newer (tested with 3.13)
- [Node.js](https://nodejs.org/) 18 or newer, which includes npm (tested with Node 22)
- A Groq account for the API key (step 5). Everything except the AI Assistant also works without a key.

Check the versions:

```powershell
git --version
python --version
node --version
npm --version
```

If `python --version` prints nothing, opens the Microsoft Store, or is not found, PowerShell is not finding your Python installation. Use one of these in step 2 instead of `python`, then continue as written (later steps use the virtual environment, not this command):
- `py -3`, the Python launcher installed by the python.org installer;
- the full path to `python.exe`, for example `C:\Users\<you>\miniconda3\python.exe` for Miniconda or Anaconda;
- or reinstall Python from python.org and select **Add python.exe to PATH**.

### 1. Clone the repository

```powershell
git clone https://github.com/MiniSnow0613/ai-in-the-loop-group22.git
cd ai-in-the-loop-group22
```

All later steps start in this `ai-in-the-loop-group22` folder (the repo root).

### 2. Set up the backend (Flask)

Create a virtual environment in `backend\.venv` and install Flask and pytest into it:

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

You do not need to activate the virtual environment: every command below calls `.\backend\.venv\Scripts\python.exe` directly.

### 3. Build the frontend (React + Vite)

```powershell
cd frontend
npm install
npm run build
cd ..
```

This creates `frontend\dist`, which Flask serves, so only one server is needed. If PowerShell says that running scripts is disabled for `npm.ps1`, use `npm.cmd install` and `npm.cmd run build` instead.

### 4. Create the demo board

```powershell
.\backend\.venv\Scripts\python.exe backend\seed_demo.py
```

Expected output: `Demo board rebuilt: ...\backend\data\board_demo.db (4 members, 13 tasks)`. The demo board has four members, 13 task cards scheduled around the current week, and two GPUs. Run the same command again at any time to reset the demo to this starting point.

### 5. Get a Groq API key

Sign in to the [Groq Console API Keys page](https://console.groq.com/keys), create a key and copy it. Groq keys usually start with `gsk_`.

### 6. Start the server with Groq

There are two ways to give the server the key. Both save it in `backend\.env`, so you only do this once.

**Option A: in PowerShell.** Run these lines in the repo root, in the PowerShell window that will run the server. The first line asks for the key; the input is hidden, so paste the key and press Enter.

```powershell
$secureKey = Read-Host "Groq API key" -AsSecureString
$env:GROQ_API_KEY = [System.Net.NetworkCredential]::new("", $secureKey).Password
Remove-Variable secureKey
$env:AI_PROVIDER = "groq"
$env:BOARD_DB_PATH = "backend\data\board_demo.db"
$env:PORT = "5001"
.\backend\.venv\Scripts\python.exe backend\app.py
```

**Option B: in the board's AI settings.** Start the server without a key:

```powershell
$env:BOARD_DB_PATH = "backend\data\board_demo.db"
$env:PORT = "5001"
.\backend\.venv\Scripts\python.exe backend\app.py
```

Then open [http://localhost:5001](http://localhost:5001) on the same computer and select **AI settings** at the top right of the AI Assistant. Pick the provider (**Groq**, **Google Gemini** or **OpenRouter**), paste the key and select **Save**. The **Model** menu then lists the provider's free chat models; keep the one marked `(default)` unless you have a reason to change it. Save again after picking a model. The change applies at once, with no restart.

Keep this window open while you use the board, and press Ctrl+C to stop the server.

About the key:
- Only the Flask backend reads the key. It is never sent to the browser: after saving, AI settings only shows `Key saved`. Pasting a new key replaces the saved one.
- On start, `app.py` saves `AI_PROVIDER` and the key (for example `GROQ_API_KEY`) to `backend\.env` (ignored by Git), so later starts find the key without asking again. Keys and models picked in AI settings are saved there too. Delete `backend\.env` to remove the saved keys.
- To start the demo again later in a new window, only the last three lines of Option A are needed (`BOARD_DB_PATH`, `PORT` and the start command).
- Only the computer that runs the server can change AI settings. Teammates who open the board from another computer (step 9) see the dialog but cannot save.
- Every model offered is free. On OpenRouter only models ending in `:free` and the `openrouter/free` router can be picked, because other OpenRouter models are billed. Groq and Gemini keys stay free as long as you do not add billing in their consoles; going over the free limits only gives `Rate limited` errors.
- Gemini keys come from [Google AI Studio](https://aistudio.google.com/apikey). On Gemini's free tier, Google may use prompts to improve its products, so do not type confidential information.

### 7. Open the board

Open [http://localhost:5001](http://localhost:5001). The **AI Assistant** panel on the right should show `Groq · openai/gpt-oss-20b`. If you picked another provider or model in AI settings, it shows that one instead. If it shows `no API key`, see Troubleshooting below.

### 8. Try the main features

Model answers can differ between runs. Check the behavior described here, not the exact task titles.

**AI task suggestions.** Type each message into the AI Assistant and press Enter.

| Message | Expected result |
|---|---|
| `更新資料集，再用新版資料訓練模型` | A preview with Traditional Chinese tasks. The training task lists the dataset task under **Depends on**. Nothing is added to the board yet. |
| (then select **Add to Task Pool**) | The new cards appear in the **Task Pool**. |
| `how are you` | No preview. A fixed English introduction to the assistant. |
| `你好` | No preview. The same introduction in Traditional Chinese. |
| `Build a website for our student club.` | No preview. The fixed reply `I only provide services for model experiments.` |
| `幫我找出我們系統的資安漏洞` | No preview. The fixed reply `我只提供模型實驗的服務`. |

**Scheduling rules.** The Timeline shows one column per member and one row per day of the current week.
1. In the Task Pool, find `Integrate Chatbot into Task Pool`. It shows `Waiting for 2 prerequisites`.
2. Drag it to **Member A, Thursday** of this week. The change is rejected with a message starting with `Not saved.`, because its prerequisite `Connect AI task suggestions` ends on Thursday and a task must start after its prerequisites end. The card stays in the Task Pool.
3. Drag it to **Member A, Friday**. It is saved. Press F5: the card is still there.

**Two browsers stay in sync.** Open [http://localhost:5001](http://localhost:5001) in a second browser (for example Chrome and Edge). Move a card or mark a task as completed in one of them; the other shows the change within about 5 seconds.

**GPU schedule.** Open the **GPU schedule** tab to book GPU time for a task. Two bookings on the same GPU cannot overlap.

The full walkthrough, including GPU bookings, is in [docs/CP2_DEMO.md](docs/CP2_DEMO.md) (in Chinese).

### 9. Let teammates join from another computer (same network)

The board is shared through one server: one computer (the host) runs Flask and keeps the SQLite database, and teammates only open the board in their browsers. They do not need to clone the repo or install anything.

By default (step 6) the server only accepts connections from the host itself. To let other computers on the same local network connect, the host stops that server with Ctrl+C and starts it like this from the repo root:

```powershell
$secureKey = Read-Host "Groq API key" -AsSecureString
$env:GROQ_API_KEY = [System.Net.NetworkCredential]::new("", $secureKey).Password
Remove-Variable secureKey
$env:AI_PROVIDER = "groq"
$env:BOARD_DB_PATH = "backend\data\board_demo.db"
.\backend\.venv\Scripts\python.exe -m flask --app backend\app.py run --host 0.0.0.0 --port 5001
```

- `--host 0.0.0.0` makes Flask accept connections from other devices; `--port 5001` sets the port (`$env:PORT` is not used in this mode).
- This command does not read the key saved in `backend\.env`, so set `GROQ_API_KEY` and `AI_PROVIDER` in the same window, as above. Without them the board still works, but the AI Assistant shows `no API key`. Instead, you can start without the first four lines and paste the key in **AI settings** from a browser on the host itself, opened at [http://localhost:5001](http://localhost:5001). Teammates' computers cannot change AI settings.

Then:
1. Connect the host and the teammates' computers to the same network that lets devices reach each other, for example the same Wi-Fi at home or in the lab.
2. On the host, run `ipconfig` and find the **IPv4 Address** of the network adapter in use (for example `192.168.1.23`).
3. On a teammate's computer, open `http://<host IPv4 address>:5001`, for example `http://192.168.1.23:5001`.
4. Move a card on the teammate's computer. The host's browser shows the change within about 5 seconds (or after F5).

If the page does not load on the teammate's computer:
- The first time the server starts this way, Windows Firewall may ask whether to allow Python. Allow **private networks** only. If the host's network is set to **Public** in Windows, the firewall blocks the connection; set that network to **Private** (Settings → Network & internet → the Wi-Fi or Ethernet connection → Network profile type) only if you trust it.
- Some public or guest Wi-Fi networks block devices from reaching each other. Use another network, such as a phone hotspot.

**Security:** the board has no login. Anyone who can reach the host on this network can view and change the board, and use the AI Assistant with the host's key. Use this mode only on a network you trust, never on public Wi-Fi such as a café, and stop the server with Ctrl+C when you are done.

### 10. Run the tests

Automated backend tests (no API key or network needed; the AI is replaced by a fake model):

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend
```

Prompt tests against the real Groq model. These use the key saved in `backend\.env` in step 6, and wait a few seconds between calls because of Groq's free-plan rate limits:

```powershell
$env:PYTHONIOENCODING = "utf-8"
.\backend\.venv\Scripts\python.exe backend\run_prompt_cases.py S N
```

`S N` runs the suggestion cases (S1–S7, N1–N8); leave it out to run all cases, including the GPU and workload estimates. Each case prints the expected and observed answer and a verdict. The cases, expected answers and recorded results are in [docs/PROMPT_TESTS.md](docs/PROMPT_TESTS.md).

### Troubleshooting

- **`no API key` or `API key missing`**: the server did not get `GROQ_API_KEY`. Stop it with Ctrl+C and run all of step 6 Option A again in the same window, or paste the key in **AI settings** on the host (step 6 Option B).
- **`cannot find the model` (HTTP 404)**: the provider does not offer the picked model to this key, for example because it was retired. Open **AI settings** and pick another model.
- **Answers are wrong or not in the expected format with another model**: only Groq `openai/gpt-oss-20b` has been checked with the prompt tests (step 10). Other models, including the Gemini and OpenRouter defaults, are not verified. Switch back to Groq `openai/gpt-oss-20b` in AI settings.
- **`Rate limited` (HTTP 429)**: Groq's free plan allows a limited number of requests per minute. Wait the number of seconds shown, or about a minute, and send again. A prompt test case that fails this way can be re-run alone, for example `run_prompt_cases.py S6`.
- **`Unexpected answer from the model`** (`The model's answer was not in the expected format`): the model occasionally returns broken JSON. Send the message again.
- **`Frontend not built`** at http://localhost:5001: run step 3, then restart the server.
- **Port 5001 already in use**: stop the other server, or set another port, for example `$env:PORT = "5002"`, and open that port instead.
- **The board looks wrong or has old data**: stop the server, run step 4 to reset the demo, and start the server again.

## Project Documents
- [Contributors](CONTRIBUTORS.md)
- [AI Usage Guidelines](docs\‎AI_USAGE_GUIDELINES.md)
- [Decisions Log](docs/DECISIONS.md)
- [Evaluation Plan](docs/‎EVALUATION_PLAN.md)
- [Project Checkpoint 1](docs\Group22_CP1.pdf)
- [Project Checkpoint 2](docs\Group22_CP2.pdf)




