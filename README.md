# ClinicaSense

ClinicaSense is an **AI-powered, local-first** app that converts **lab report PDFs** into a clear, patient-friendly summary and a structured table of results, then lets you ask follow-up questions grounded in that analysis—without needing to paste your report into a general chatbot.

**Highlights**
- **Local-first by default**: prefers **Ollama** (offline) and can fall back to **Gemini** based on `LLM_PRIORITY`.
- **Structured output**: consistent JSON + UI (summary, follow-ups, extracted values).
- **Repeatable**: on-disk caching under `api/responses/` for the same filename.

## Prerequisites

| Requirement | Purpose |
|-------------|---------|
| **Python 3.10+** | Flask API |
| **[Ollama](https://ollama.com)** (recommended) | Local LLM; default **`LLM_PRIORITY=ollama,gemini`** tries Ollama first |
| **Google AI Studio API key** *(optional)* | Only needed if you want **Gemini** in `LLM_PRIORITY` — [create a key](https://aistudio.google.com/apikey) |
| **[Tesseract](https://github.com/tesseract-ocr/tesseract)** *(optional)* | Needed only for **scanned PDFs** (image-only pages). Selectable-text PDFs work without it. |

## Project layout

- **`ui/`** — `index.html`, `static/css/`, `static/js/` (served by Flask)
- **`api/`** — `app.py`, `requirements.txt`, `.env`, `responses/` (cached analyses as `*.json`, gitignored)

## Setup

### 1. Virtual environment (use `api/.venv`)

Use a venv **inside `api/`** so imports match `pip install -r requirements.txt` (includes `ollama`, `google-genai`, etc.). If you still have an old **`.venv` at the repo root**, you can remove it and use only `api/.venv`.

```bash
cd api
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Always run the app with this venv’s Python (e.g. **`python app.py`** after `activate`, or **`api/.venv/bin/python api/app.py`** from the repo root). Plain `python3` on the PATH may **not** have `ollama` installed.

### 2. Environment file

```bash
cp .env.example .env
```

Edit **`api/.env`**:

| Variable | Required | Description |
|----------|----------|-------------|
| **`LLM_PRIORITY`** | No | Comma-ordered backends: **`ollama`**, **`gemini`** (extensible in code). Default **`ollama,gemini`**. Example: **`gemini,ollama`** to prefer Gemini. |
| **`GEMINI_API_KEY`** | Only if using Gemini | From [Google AI Studio](https://aistudio.google.com/apikey). Required only when `gemini` is in `LLM_PRIORITY` and reached. |
| **`GEMINI_MODEL`** | No | Overrides default `gemini-2.5-flash`. |
| **`OLLAMA_ENABLED`** | No | Default **`1`**. Set **`0`** to skip Ollama even if it appears in **`LLM_PRIORITY`**. |
| **`OLLAMA_MODEL`** | No | Default **`llama3.2`**. Use any tag you have pulled (e.g. `llama3.1:8b`). |
| **`OLLAMA_HOST`** | No | Only if Ollama is not on `http://127.0.0.1:11434`. |
| **`OLLAMA_TIMEOUT_SEC`** | No | Default `180`. |
| **`OLLAMA_AUTO_FALLBACK`** | No | Legacy health flag only; routing uses **`LLM_PRIORITY`**. |

A **repo-root `.env`** is also loaded as a fallback after `api/.env` (later keys do not override earlier ones for duplicates—see `app.py`).

### 3. Ollama (default first in `LLM_PRIORITY`)

1. Install Ollama from [ollama.com](https://ollama.com) and start the daemon (**`ollama serve`**), or use the desktop app (it keeps the API running).
2. Pull a model (default assumed by the app is **`llama3.2`**):

   ```bash
   ollama pull llama3.2
   ```

3. There is **no** Ollama build of Gemini; **`llama3.2`** / **`llama3.1`** / **Qwen**-class models are common open alternatives for similar chat + JSON tasks.

With default **`LLM_PRIORITY=ollama,gemini`**, analyze/chat **try Ollama first**; if Ollama errors or is disabled, **Gemini** is used only when **`GEMINI_API_KEY`** is set.

### 4. Run the API

```bash
cd api
source .venv/bin/activate
python app.py
```

Open **http://127.0.0.1:5000**

**From repo root without activating:**

```bash
api/.venv/bin/pip install -r api/requirements.txt
api/.venv/bin/python api/app.py
```

### 5. Quick health check

```bash
curl -s http://127.0.0.1:5000/api/health
```

You should see `llm_priority`, `gemini_configured`, `gemini_model`, `ollama_model`, and `ollama_enabled`.

## Notes

- **Report cache:** Successful analyses are saved under **`api/responses/<sanitized-filename>.json`** (gitignored). Same filename → cached response without another LLM call (until you delete that file).
- **Chat:** Use the **“about my analyzed report”** checkbox only for follow-ups tied to the last analysis; leave it off for general health questions.
- **Disclaimer:** Not a medical device; not for clinical decisions.
- **Storage:** No server-side chat DB; chat history stays in the browser for this prototype.

## Prepared By

- **Sharanya B** (25000I0011)  
- **Sabitha G** (25000I0052)

### Project Guide

**Saloni F**

IEEE paper: https://ieeexplore.ieee.org/document/11396293