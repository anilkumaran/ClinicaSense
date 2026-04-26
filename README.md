# ClinicaSense

Prototype SPA (Bootstrap 5 + vanilla JS) under **`ui/`**, with a Flask backend under **`api/`**: OCR lab reports with **Tesseract**, summarize with **Google Gemini** (primary), optional **Ollama** fallback, and a health Q&A chat (general vs “about my report” via a checkbox).

## Prerequisites

| Requirement | Purpose |
|-------------|---------|
| **Python 3.10+** | Flask API |
| **[Tesseract](https://github.com/tesseract-ocr/tesseract)** | OCR for images / scanned PDF pages (`brew install tesseract` on macOS) |
| **Google AI Studio API key** | Primary LLM (`google-genai`, default **`gemini-2.5-flash`**) — [create a key](https://aistudio.google.com/apikey) |
| **[Ollama](https://ollama.com)** (recommended) | Local fallback when Gemini errors (quota, spend cap) or when you prefer offline models |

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
| **`GEMINI_API_KEY`** | For Gemini | From [Google AI Studio](https://aistudio.google.com/apikey). Without it, the app can still run if Ollama fallback works (see below). |
| **`GEMINI_MODEL`** | No | Overrides default `gemini-2.5-flash`. |
| **`OLLAMA_AUTO_FALLBACK`** | No | Default **`1`** (on): after a Gemini failure, try **Ollama**. Set **`0`** to disable unless **`OLLAMA_MODEL`** is set. |
| **`OLLAMA_MODEL`** | No | Default **`llama3.2`** when auto-fallback is on. Use any tag you have pulled (e.g. `llama3.1:8b`). |
| **`OLLAMA_HOST`** | No | Only if Ollama is not on `http://127.0.0.1:11434`. |
| **`OLLAMA_TIMEOUT_SEC`** | No | Default `180`. |

A **repo-root `.env`** is also loaded as a fallback after `api/.env` (later keys do not override earlier ones for duplicates—see `app.py`).

### 3. Ollama (local fallback)

1. Install Ollama from [ollama.com](https://ollama.com) and start the daemon (**`ollama serve`**), or use the desktop app (it keeps the API running).
2. Pull a model (default assumed by the app is **`llama3.2`**):

   ```bash
   ollama pull llama3.2
   ```

3. There is **no** Ollama build of Gemini; **`llama3.2`** / **`llama3.1`** / **Qwen**-class models are common open alternatives for similar chat + JSON tasks.

With **`OLLAMA_AUTO_FALLBACK=1`** (default), a **429** or other Gemini failure on analyze/chat will **automatically** call Ollama using **`OLLAMA_MODEL`** (default `llama3.2`). Ensure that model is pulled and `ollama serve` is reachable.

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

You should see `model` (Gemini), `gemini_configured`, `ollama_auto_fallback`, and `ollama_model`.

## Notes

- **Report cache:** Successful analyses are saved under **`api/responses/<sanitized-filename>.json`** (gitignored). Same filename → cached response without another Gemini call (until you delete that file).
- **Chat:** Use the **“about my analyzed report”** checkbox only for follow-ups tied to the last analysis; leave it off for general health questions.
- **Disclaimer:** Not a medical device; not for clinical decisions.
- **Storage:** No server-side chat DB; chat history stays in the browser for this prototype.
