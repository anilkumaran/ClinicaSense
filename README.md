# ClinicaSense

ClinicaSense is an **AI-powered, local-first** app that converts **lab report PDFs** into a clear, patient-friendly summary and a structured table of results, then lets you ask follow-up questions grounded in that analysis—without needing to paste your report into a general chatbot.

**Highlights**

- **Local-first by default**: prefers **Ollama** (offline) and can fall back to **Gemini** based on `LLM_PRIORITY`.
- **Structured output**: consistent JSON + UI (summary, follow-ups, extracted values).
- **Repeatable**: on-disk caching under `api/responses/` for the same filename.

---

## Setup guide (fresh laptop)

For a **longer, standalone** walkthrough (checklists, verification, expanded troubleshooting), see **[SETUP.md](SETUP.md)**.

Use this section from a machine that has **none** of the tooling installed yet. Pick your OS where paths differ.

### What you will install

| Piece | Why |
|--------|-----|
| **Git** | Clone the repository. |
| **Python 3.10+** | Runs the Flask API (`api/app.py`). |
| **pip + venv** | Isolated dependencies from `api/requirements.txt`. |
| **Ollama** *(recommended)* | Local LLM; default order tries Ollama before Gemini. |
| **Google Gemini API key** *(optional)* | Cloud LLM when `gemini` is in `LLM_PRIORITY` and the key is set. |
| **Tesseract OCR** *(often needed)* | Required for **scanned** PDFs (pages that are images). PDFs with **selectable text** work without it. |

**Time estimate:** about 15–30 minutes on a fast connection (mostly Ollama model download).

---

### A. macOS (Apple Silicon or Intel)

1. **Apple developer tools** (gives you `git` and build tools some Python wheels expect):

   ```bash
   xcode-select --install
   ```

2. **Homebrew** (optional but convenient for Python/Tesseract):

   Follow [https://brew.sh](https://brew.sh), then:

   ```bash
   brew install python tesseract
   ```

   If you prefer **python.org** installers instead of Homebrew, install Python 3.10+ from [python.org](https://www.python.org/downloads/) and install Tesseract with `brew install tesseract` only.

3. **Verify Python:**

   ```bash
   python3 --version
   ```

   You need **3.10 or newer** (3.11/3.12 are fine).

4. **Ollama:**

   - Download and install from [https://ollama.com](https://ollama.com) (includes the background service on macOS), **or** `brew install ollama` if you use Homebrew.
   - Confirm the API is up:

     ```bash
     ollama --version
     curl -s http://127.0.0.1:11434/api/tags | head
     ```

   - Pull the default model the app expects (**`llama3.2`** unless you override `OLLAMA_MODEL`):

     ```bash
     ollama pull llama3.2
     ```

5. **Clone and enter the project:**

   ```bash
   git clone <your-clone-url> ClinicaSense
   cd ClinicaSense
   ```

---

### B. Windows 10/11

1. **Git**: [https://git-scm.com/download/win](https://git-scm.com/download/win)

2. **Python 3.10+**: install from [python.org](https://www.python.org/downloads/) and check **“Add python.exe to PATH”** during setup.

   ```powershell
   py -3 --version
   ```

3. **Tesseract** (for scanned PDFs): installer from the [UB Mannheim builds](https://github.com/UB-Mannheim/tesseract/wiki) or your preferred distribution. Ensure `tesseract.exe` is on your **PATH** (the app calls the `tesseract` binary; PyTesseract uses PATH by default).

4. **Ollama**: install from [https://ollama.com](https://ollama.com), then in **PowerShell** or **cmd**:

   ```bat
   ollama pull llama3.2
   ```

5. **Clone:**

   ```bat
   git clone <your-clone-url> ClinicaSense
   cd ClinicaSense
   ```

Use **`py -3`** instead of **`python3`** in the venv commands below if that is what works on your PC.

---

### C. Linux (Debian/Ubuntu-style)

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip tesseract-ocr
```

Install Ollama per [https://ollama.com](https://ollama.com) (Linux instructions), then:

```bash
ollama pull llama3.2
```

Clone the repo and `cd` into it as on macOS.

---

### D. Python virtual environment and dependencies

The app expects a virtual environment **inside `api/`** (matches `run.sh` and avoids mixing with system Python).

```bash
cd api
python3 -m venv .venv
```

**Activate the venv:**

- macOS / Linux: `source .venv/bin/activate`
- Windows **cmd**: `.venv\Scripts\activate.bat`
- Windows **PowerShell**: `.venv\Scripts\Activate.ps1`

Install packages:

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

**Important:** After setup, run the server with **this venv’s Python** (activated `python` / `pip`, or `api/.venv/bin/python api/app.py` from the repo root). A random system `python3` may not have Flask, `google-genai`, or `ollama` installed.

---

### E. Configuration (`.env`)

1. Copy the example file:

   ```bash
   cd api
   cp .env.example .env
   ```

2. Edit **`api/.env`**. Typical **offline-first** setup:

   - `LLM_PRIORITY=ollama,gemini`
   - Leave `GEMINI_API_KEY` blank until you want Gemini; Ollama will be used first.

   Typical **cloud-first** setup:

   - `LLM_PRIORITY=gemini,ollama`
   - Set `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/apikey).

**Variable reference**

| Variable | Required | Description |
|----------|----------|-------------|
| `LLM_PRIORITY` | No | Comma order: `ollama`, `gemini`. Default in code: `ollama,gemini`. First backend that succeeds wins. |
| `GEMINI_API_KEY` | If using Gemini | API key from AI Studio. |
| `GEMINI_MODEL` | No | Default: `gemini-2.5-flash`. |
| `OLLAMA_ENABLED` | No | Default `1`. Set `0` to skip Ollama even if listed in `LLM_PRIORITY`. |
| `OLLAMA_MODEL` | No | Default `llama3.2`. Must be a model you have pulled (`ollama pull …`). |
| `OLLAMA_HOST` | No | If Ollama is not on `127.0.0.1:11434`. |
| `OLLAMA_TIMEOUT_SEC` | No | Default `180`. |
| `OLLAMA_AUTO_FALLBACK` | No | Legacy health flag; routing uses `LLM_PRIORITY`. |

**Optional repo-root `.env`:** The app also loads `.env` from the **repository root** after `api/.env`. Per `python-dotenv` rules, **already-set variables are not overwritten** by the second file—so put primary settings in `api/.env`.

**Runtime overrides:** You can export variables in the shell before starting the app (e.g. `export PORT=8080`).

---

### F. Run the application

**Option 1 — Manual (good for learning)**

```bash
cd api
source .venv/bin/activate    # Windows: see above
python app.py
```

**Option 2 — `run.sh` from repo root (macOS/Linux)**

Creates `api/.venv` if missing, optionally starts `ollama serve` if not reachable, then runs Flask:

```bash
chmod +x run.sh
./run.sh
```

Requires `curl` for the Ollama check inside `run.sh`.

**URL:** [http://127.0.0.1:5000](http://127.0.0.1:5000) (default). Change with `PORT`, e.g. `PORT=8080 python app.py`.

**Debug mode:** `FLASK_DEBUG=1 python app.py` (development only).

---

### G. Verify the install

1. **Health endpoint**

   ```bash
   curl -s http://127.0.0.1:5000/api/health | python3 -m json.tool
   ```

   Check `llm_priority`, `ollama_enabled`, `gemini_configured`, and model names.

2. **Browser:** open the app, upload a **PDF** under **Report** (the UI currently expects PDFs for upload).

---

### H. Troubleshooting (fresh install)

| Symptom | What to check |
|---------|----------------|
| `ModuleNotFoundError` (flask, ollama, …) | You are not using `api/.venv`’s Python. `cd api && source .venv/bin/activate && pip install -r requirements.txt`. |
| Chat/analyze says Ollama connection failed | Run `ollama serve` (or the Ollama app) and `ollama pull <OLLAMA_MODEL>`. Test `curl http://127.0.0.1:11434/api/tags`. |
| Gemini 429 / quota | Billing or spend cap on the Google AI project; see error text in UI. Cached analyses under `api/responses/` still work for the **same** filename. |
| “No text could be extracted” on a **scanned** PDF | Install Tesseract and ensure it is on PATH (`tesseract --version`). |
| “Image upload is a planned feature” | Upload a **PDF** for now; image uploads are not enabled in the current server path. |
| Port 5000 in use | `PORT=8080 python app.py` or stop the other process using 5000. |
| SSL/corporate proxy | Pip or `ollama pull` may need proxy env vars (`HTTPS_PROXY`, etc.); fix network first. |

---

### I. Project layout

- **`ui/`** — `index.html`, `static/css/`, `static/js/` (served by Flask)
- **`api/`** — `app.py`, `requirements.txt`, `.env`, `responses/` (cached analyses as `*.json`, gitignored)
- **`demo/`** — sample PDFs and prompts (optional)

---

### J. Behavior notes

- **Report cache:** Successful analyses are saved as **`api/responses/<sanitized-filename>.json`**. Re-uploading the **same filename** returns the cached JSON without calling the LLM again (delete the file to force re-analysis).
- **Chat:** Use **“about my analyzed report”** only for questions tied to the last analysis; leave it off for general health questions so the model does not use lab context.
- **Disclaimer:** Not a medical device; not for clinical decisions.
- **Privacy:** No server-side chat database in this prototype; chat history stays in the browser session (`sessionStorage` for report snapshot).

---

## Prepared By

- **Sharanya B** (25000I0011)  
- **Sabitha G** (25000I0052)

### Project Guide

**Saloni F**

IEEE paper: https://ieeexplore.ieee.org/document/11396293
