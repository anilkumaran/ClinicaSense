# ClinicaSense — Fresh laptop setup guide

This document walks through installing and running **ClinicaSense** on a new machine from scratch. For a short project overview, see [README.md](README.md).

ClinicaSense is a small Flask app plus a browser UI: you upload a **lab report PDF**, the backend extracts text (and OCRs scanned pages), an LLM produces a structured summary and test table, and you can chat with optional grounding in that analysis.

---

## What gets installed (checklist)

Before you start, decide your LLM path:

| Goal | Install |
|------|---------|
| **Recommended default** (local first) | Python 3.10+, Git, **Ollama**, **Tesseract** (for scanned PDFs), project Python deps |
| **Cloud-first** | Same, plus **Gemini API key**; you can set `LLM_PRIORITY=gemini,ollama` |
| **Gemini only** | Python, Git, Gemini key, Tesseract for scans; set `OLLAMA_ENABLED=0` if you want to skip Ollama entirely |

You need **Python 3.10 or newer** (3.11 and 3.12 are fine).

---

## 1. System prerequisites

### macOS (Intel or Apple Silicon)

1. **Xcode Command Line Tools** (provides `git` and compilers some wheels need):

   ```bash
   xcode-select --install
   ```

2. **Homebrew** (recommended): follow [https://brew.sh](https://brew.sh), then:

   ```bash
   brew install python tesseract
   ```

   Alternatively, install Python from [python.org](https://www.python.org/downloads/) and install Tesseract only via `brew install tesseract`.

3. Confirm:

   ```bash
   python3 --version
   tesseract --version
   ```

### Windows 10 or 11

1. **Git**: [https://git-scm.com/download/win](https://git-scm.com/download/win)

2. **Python 3.10+** from [python.org](https://www.python.org/downloads/). During setup, enable **“Add python.exe to PATH”**.

   ```powershell
   py -3 --version
   ```

3. **Tesseract** (for scanned PDFs): use a Windows build such as [UB Mannheim Tesseract](https://github.com/UB-Mannheim/tesseract/wiki). After install, ensure the folder containing `tesseract.exe` is on your **PATH** (PyTesseract invokes the `tesseract` executable).

4. **WSL2** (optional): If you develop inside WSL, use the Linux steps below inside Ubuntu; install Tesseract with `apt` there.

### Linux (Debian / Ubuntu family)

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip tesseract-ocr
python3 --version
tesseract --version
```

---

## 2. Install Ollama (recommended)

Ollama runs a local HTTP API (default `http://127.0.0.1:11434`) that ClinicaSense uses when `ollama` appears in `LLM_PRIORITY`.

1. Install from [https://ollama.com](https://ollama.com) (macOS app or Linux install script; Windows has an installer).

2. Verify the service:

   ```bash
   ollama --version
   curl -s http://127.0.0.1:11434/api/tags
   ```

   If `curl` fails, start Ollama (macOS: open the Ollama app; Linux: run `ollama serve` in a terminal or via systemd per Ollama docs).

3. Pull the **default model** the app expects (`llama3.2` unless you set `OLLAMA_MODEL`):

   ```bash
   ollama pull llama3.2
   ```

**Disk space:** Models are often several gigabytes; ensure free space before `pull`.

---

## 3. Get the code

Replace the URL with your fork or upstream repository.

```bash
git clone <repository-url> ClinicaSense
cd ClinicaSense
```

---

## 4. Python virtual environment and dependencies

The project keeps its virtual environment under **`api/.venv`** (this matches `run.sh`).

```bash
cd api
python3 -m venv .venv
```

**Activate the venv:**

- **macOS / Linux:**

  ```bash
  source .venv/bin/activate
  ```

- **Windows Command Prompt:**

  ```bat
  .venv\Scripts\activate.bat
  ```

- **Windows PowerShell:**

  ```powershell
  .venv\Scripts\Activate.ps1
  ```

Install packages:

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

**Important:** Always run the app with this environment activated, or call the venv Python explicitly: `api/.venv/bin/python app.py` (paths differ on Windows: `api\.venv\Scripts\python.exe`).

---

## 5. Configuration (environment variables)

1. Copy the example env file:

   ```bash
   cd api
   cp .env.example .env
   ```

2. Edit **`api/.env`** with a text editor.

### Minimal local-first `.env`

```env
LLM_PRIORITY=ollama,gemini
# Leave GEMINI_API_KEY empty until you add Gemini; Ollama is tried first.
GEMINI_API_KEY=
```

### Cloud-first `.env`

Get a key from [Google AI Studio](https://aistudio.google.com/apikey).

```env
LLM_PRIORITY=gemini,ollama
GEMINI_API_KEY=your_key_here
# GEMINI_MODEL=gemini-2.5-flash
```

### Variable reference

| Variable | Default / notes |
|----------|------------------|
| `LLM_PRIORITY` | `ollama,gemini` in code if unset. Comma-separated order; first backend that succeeds wins. |
| `GEMINI_API_KEY` | Required for Gemini. If unset, Gemini is skipped. |
| `GEMINI_MODEL` | Default `gemini-2.5-flash`. |
| `OLLAMA_ENABLED` | Default `1`. Set `0` to never call Ollama. |
| `OLLAMA_MODEL` | Default `llama3.2`. Must be pulled locally (`ollama pull …`). |
| `OLLAMA_HOST` | Empty = default client host. Set if Ollama is not on localhost:11434. |
| `OLLAMA_TIMEOUT_SEC` | Default `180`. |
| `PORT` | Default `5000` for `python app.py`. |
| `FLASK_DEBUG` | Set to `1` for Flask debug (development only). |

**Loading order:** `app.py` loads `api/.env` first, then the **repository root** `.env` if present. Variables already set by the first file are not overwritten by the second (`python-dotenv` behavior). Prefer keeping secrets in **`api/.env`** and add that file to `.gitignore` (it should not be committed).

---

## 6. Run the application

### Option A — `run.sh` (macOS / Linux, from repo root)

`run.sh` creates `api/.venv` if missing, optionally starts `ollama serve` when the API is not reachable, then runs Flask with the venv Python.

```bash
chmod +x run.sh
./run.sh
```

Requires `curl` for the Ollama health check.

### Option B — Manual (any OS)

```bash
cd api
source .venv/bin/activate    # Windows: use activate.bat or Activate.ps1
python app.py
```

Open **http://127.0.0.1:5000** in a browser (change port with `PORT=8080 python app.py`).

---

## 7. Verify the installation

1. **Health JSON**

   ```bash
   curl -s http://127.0.0.1:5000/api/health | python3 -m json.tool
   ```

   Confirm:

   - `llm_priority` matches your `LLM_PRIORITY`
   - `ollama_enabled` is what you expect
   - `gemini_configured` is `true` only if `GEMINI_API_KEY` is set

2. **UI:** Go to the home page, use **Report**, and upload a **PDF**. The current server path expects PDFs (image upload is not enabled in the active code path).

3. **Sample files:** Under `demo/` there are sample PDFs you can use for a dry run.

---

## 8. How caching works (so you are not surprised)

Successful analyses are written to **`api/responses/<sanitized-filename>.json`**. If you upload again with the **same filename**, the server may return the cached JSON **without** calling the LLM. Delete that JSON file to force a new analysis.

This helps when a cloud quota error (e.g. Gemini 429) blocks new calls but you already analyzed that file once.

---

## 9. Troubleshooting

| Symptom | What to do |
|---------|------------|
| `ModuleNotFoundError` (Flask, ollama, …) | Activate `api/.venv` and `pip install -r requirements.txt` again. |
| Ollama connection errors | Run `ollama serve` (or the Ollama app). Check `curl http://127.0.0.1:11434/api/tags`. Pull your model: `ollama pull llama3.2` (or your `OLLAMA_MODEL`). |
| Gemini 429 / quota / billing | Raise cap or wait for reset in Google AI / Cloud billing. Cached `api/responses/*.json` still serves the same filename. |
| No text from a **scanned** PDF | Install Tesseract and verify `tesseract --version`. |
| Message about image upload / “image_future” | Use a **PDF** for now. |
| Port 5000 already in use | `PORT=8080 python app.py` or free the port. |
| `TesseractNotFoundError` | Tesseract binary not on PATH; fix install and PATH, then retry. |

---

## 10. Security and privacy notes

- Do not commit **`api/.env`** or API keys.
- This prototype does not implement a server-side chat database; the browser keeps chat history and a report snapshot in **session storage** for convenience.
- ClinicaSense is **not** a medical device and is **not** a substitute for professional care.

---

## 11. Where things live in the repo

| Path | Role |
|------|------|
| `api/app.py` | Flask API, OCR, LLM orchestration |
| `api/requirements.txt` | Python dependencies |
| `api/.env` | Your local secrets (create from `.env.example`) |
| `api/responses/` | Cached analysis JSON (generated; typically gitignored) |
| `ui/` | HTML, CSS, JS served by Flask |
| `run.sh` | Convenience launcher (Unix) |

For credits and references, see [README.md](README.md).
