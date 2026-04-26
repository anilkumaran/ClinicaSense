# ClinicaSense

Prototype SPA (Bootstrap 5 + vanilla JS) under `ui/`, with a Flask backend under `api/`: OCR lab reports with Tesseract, summarize with Google Gemini, and a simple health Q&A chat.

**Gemini** matches the AdPulseAI cloud setup (`google-genai`, default model **`gemini-2.5-flash`**). Set **`GEMINI_MODEL`** in `api/.env` to override.

**Ollama fallback:** After a Gemini failure (e.g. **429 spend cap**), the API tries **local Ollama** by default (**`OLLAMA_AUTO_FALLBACK`** defaults to on). Model defaults to **`llama3.2`** unless **`OLLAMA_MODEL`** is set. Install [Ollama](https://ollama.com), run **`ollama serve`**, then **`ollama pull llama3.2`**. Set **`OLLAMA_AUTO_FALLBACK=0`** if you only want Ollama when **`OLLAMA_MODEL`** is explicitly set.

## Setup

1. **Python 3.10+**
2. **Install Tesseract** on your machine (e.g. `brew install tesseract` on macOS) so `pytesseract` can run.
3. Backend env and dependencies:

**Virtualenv:** use **`api/.venv`** only (see commands below). If you still have a **`.venv` at the repo root** from an older layout, delete that folder and recreate the env under `api/`. Virtualenvs are gitignored (`.gitignore`) and ignored for Cursor indexing where configured (`.cursorignore`).

```bash
cd api
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set GEMINI_API_KEY from https://aistudio.google.com/apikey
python app.py
```

Open http://127.0.0.1:5000

**Alternate:** from the repo root, `api/.venv/bin/pip install -r api/requirements.txt` and `api/.venv/bin/python api/app.py` after creating `api/.venv` as above. Secrets: copy `api/.env.example` to **`api/.env`** (preferred); a repo-root `.env` is still loaded as a fallback if present.

## Notes

- Cached report analyses are written as JSON under **`api/responses/*.json`** (same filename key). The `api/responses/` folder is tracked; only `*.json` is gitignored.
- This is not a medical device and not for clinical decisions.
- No SQLite in this prototype; chat context is kept in the browser session only.
