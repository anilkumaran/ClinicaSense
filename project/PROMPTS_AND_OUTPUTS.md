# ClinicaSense — saved prompts and assistant outputs

This file archives **user prompts** from the conversation and the **corresponding outputs**: core logic summary, setup pointers, Mermaid UML sources, and narrative descriptions.

---

## User prompts (chronological)

1. **Core logic:** “give me imp codes\algorithms of this project which explains the core logics of the project with detailed description” (scope: ClinicaSense repo).

2. **Setup guide:** “create a readme kind of new file for the setup guide explaining in detailed for a fresh laptop” → produced **SETUP.md** (also linked from README); user copy may live at **project/SETUP.md**.

3. **UML Mermaid:** “give me mermaid codes for this project uml diagrams which explains the project overview and the flow of the project”.

4. **UML narrative:** “now give detailed description of this uml diagrams”.

5. **This save:** “save all the prompts and outputs to a file in project/ folder” → this document.

---

## Output 1 — Core logic and important code paths (summary)

### End-to-end pipeline

1. User uploads a **PDF** → server extracts text (native PDF text first, otherwise page images + OCR).
2. Text is sent to an LLM with a **fixed JSON schema** → `summary`, `abnormalities`, `tests[]` (each test may set `reference_range_source`: report vs **ClinicaSense estimate**).
3. Result is shown in the UI and optionally **cached on disk** keyed by a sanitized filename.
4. Chat sends recent turns plus **opt-in** report snapshot (or reload from cache by `report_key`).

### Multi-LLM failover (`LLM_PRIORITY`)

Backends are tried in order from `LLM_PRIORITY` (default `ollama,gemini`). Unknown names are skipped; Ollama can be disabled with `OLLAMA_ENABLED=0`; Gemini requires `GEMINI_API_KEY`.

### PDF → text

**Algorithm:** For each PDF page, if `get_text` returns meaningful text, use it; otherwise render the page to a bitmap (2× scale) and run **Tesseract** via PyMuPDF + PIL.

### Structured report analysis

The LLM returns JSON matching `REPORT_JSON_SCHEMA`. Gemini uses native JSON + schema; Ollama uses `format="json"` and the same prompt. **`parse_json_response`** strips markdown fences before `json.loads`.

### Analyze endpoint flow

1. Build `report_key` from filename (sanitized).
2. If `api/responses/{report_key}.json` exists → return cached payload.
3. Else extract text; if empty → **422** with reason tied to `source`.
4. Loop `_llm_priority()` until one backend returns valid JSON.
5. Normalize tests with `_normalize_test_rows`, write cache file.

### Chat: opt-in report grounding

`include_report_context` must be true before the server attaches report data. **`_report_bootstrap_contents`** prepends synthetic user + model turns so Gemini sees alternating content with the JSON analysis embedded.

### Frontend (`ui/static/js/app.js`)

PDF-only upload to `/api/analyze-report`; **`lastReportContext`** / **`lastReportKey`** in `sessionStorage`; chat POST with `include_report_context`, optional `report_context` / `report_key`, history trimmed to 20 turns; **`referenceRangeCellHtml`** badges `clinicasense_estimate`.

### Key source references (paths)

- Backend: `api/app.py`
- UI: `ui/static/js/app.js`, `ui/index.html`

---

## Output 2 — Setup guide

Detailed fresh-laptop instructions were written to **`SETUP.md`** at the repository root (and may be duplicated or symlinked under **`project/SETUP.md`**). See that file for Python venv, Ollama, Tesseract, `.env`, run scripts, verification, and troubleshooting.

---

## Output 3 — Mermaid UML diagram sources

Paste into GitHub Markdown, Mermaid-capable editors, or [mermaid.live](https://mermaid.live).

### 3.1 System overview

```mermaid
flowchart TB
  subgraph User["User / browser"]
    UI["SPA (ui/index.html + static JS/CSS)"]
  end

  subgraph ClinicaSense["ClinicaSense (Flask)"]
    APP["api/app.py — Flask app"]
    OCR["Text extraction\nPyMuPDF + Tesseract"]
    ORCH["LLM orchestration\nLLM_PRIORITY: Ollama → Gemini"]
    CACHE["Disk cache\napi/responses/*.json"]
  end

  subgraph External["External / optional"]
    OLL["Ollama\n(local HTTP)"]
    GEM["Google Gemini API"]
  end

  UI -->|HTTP| APP
  APP --> OCR
  APP --> ORCH
  APP --> CACHE
  ORCH --> OLL
  ORCH --> GEM
```

### 3.2 Report analysis sequence

```mermaid
sequenceDiagram
  autonumber
  actor U as User
  participant UI as Browser UI
  participant API as Flask /api/analyze-report
  participant Cache as api/responses/*.json
  participant PDF as PyMuPDF + Tesseract
  participant LLM as LLM backends (order in LLM_PRIORITY)

  U->>UI: Select PDF, Analyze
  UI->>API: POST multipart file

  API->>Cache: Lookup by sanitized filename
  alt Cache hit
    Cache-->>API: Cached JSON
    API-->>UI: summary, abnormalities, tests, ...
  else Cache miss
    API->>PDF: extract_text_from_upload
    PDF-->>API: OCR / embedded text
    alt No text
      API-->>UI: 422 + error hint (e.g. Tesseract)
    else Has text
      loop Each backend in LLM_PRIORITY
        API->>LLM: Structured JSON prompt + OCR
        alt Success
          LLM-->>API: JSON (summary, abnormalities, tests)
        else Fail
          LLM-->>API: error (try next)
        end
      end
      alt All backends failed
        API-->>UI: 502 + errors
      else One succeeded
        API->>Cache: Write analysis JSON
        API-->>UI: analysis + report_key
      end
    end
  end
```

### 3.3 Chat sequence

```mermaid
sequenceDiagram
  autonumber
  actor U as User
  participant UI as Browser UI
  participant API as Flask /api/chat
  participant Cache as api/responses/*.json
  participant LLM as LLM backends

  U->>UI: Type message, optional checkbox "about report"
  UI->>API: POST JSON: message, history, include_report_context, report_context / report_key

  alt include_report_context and snapshot missing
    API->>Cache: Load by report_key if present
    Cache-->>API: disk snapshot (optional)
  end

  API->>API: _sanitize_report_context (size limits)
  alt Report context included
    API->>API: Prepend bootstrap user+model turns (JSON analysis in thread)
  end
  API->>API: Append history (last 20) + new user message

  loop Each backend in LLM_PRIORITY
    API->>LLM: Chat (system instruction + contents)
    alt Success
      LLM-->>API: reply text
    else Fail
      LLM-->>API: error (try next)
    end
  end

  alt All failed
    API-->>UI: 502
  else OK
    API-->>UI: reply, llm, llm_model
    UI->>UI: Append to chatHistory (client-side)
  end
```

### 3.4 Deployment-style diagram

```mermaid
flowchart LR
  subgraph machine["Developer laptop / server"]
    subgraph process["Python process"]
      Flask["Flask :5000"]
    end
    Venv["api/.venv"]
    Files["api/responses/"]
    Tes["tesseract binary"]
    Flask --- Venv
    Flask --> Files
    Flask --> Tes
  end

  subgraph local["Local services"]
    OllamaSvc["Ollama :11434"]
  end

  subgraph cloud["Internet"]
    Gemini["generativelanguage / Gemini"]
  end

  Browser["Browser"] --> Flask
  Flask --> OllamaSvc
  Flask --> Gemini
```

### 3.5 Backend structure (conceptual class diagram)

```mermaid
classDiagram
  class FlaskApp {
    +routes
    index()
    health()
    analyze_report()
    chat()
  }

  class TextExtraction {
    extract_text_from_pdf(bytes)
    extract_text_from_upload(file)
    ocr_image(PIL.Image)
  }

  class LLMBackends {
    _llm_priority()
    _analyze_try_ollama()
    _analyze_try_gemini()
    _chat_try_ollama()
    _chat_try_gemini()
  }

  class ReportCache {
    _report_cache_key(filename)
    _read_cached_analysis(key)
    _response_cache_path(key)
  }

  class ContextSanitize {
    _sanitize_report_context(dict)
    _normalize_test_rows(tests)
    _report_bootstrap_contents(dict)
  }

  FlaskApp --> TextExtraction : uses
  FlaskApp --> LLMBackends : uses
  FlaskApp --> ReportCache : uses
  FlaskApp --> ContextSanitize : chat path
```

### 3.6 Report session state diagram

```mermaid
stateDiagram-v2
  [*] --> NoReport: Open app
  NoReport --> Analyzing: Upload PDF + Analyze
  Analyzing --> NoReport: Error / no text
  Analyzing --> ReportReady: Success
  ReportReady --> ReportReady: Re-analyze same name may hit disk cache
  ReportReady --> Chatting: Send chat (optional report checkbox)
  Chatting --> Chatting: More messages
  Note right of ReportReady: sessionStorage: report_key + report_context
  Note right of ReportReady: Server: api/responses/{key}.json
```

---

## Output 4 — Detailed descriptions of the UML diagrams

### 4.1 System overview (flowchart)

**Purpose:** One picture of what exists and how pieces connect, without timing.

- **User / browser:** SPA under `ui/`; all interaction is HTTP to Flask.
- **Flask hub (`api/app.py`):** Serves UI, `/api/health`, `/api/analyze-report`, `/api/chat`.
- **Text extraction:** PyMuPDF for embedded text; rasterize + Tesseract when a page has no text (scans).
- **LLM orchestration:** `LLM_PRIORITY` orders Ollama vs Gemini; first success wins.
- **Disk cache:** `api/responses/*.json` keyed by sanitized filename.
- **External:** Ollama (typically localhost:11434), Gemini (HTTPS with API key).

### 4.2 Report analysis sequence

**Purpose:** Time-ordered steps from Analyze click to UI result or error.

- POST multipart `file` → cache lookup by `report_key`.
- **Cache hit:** return JSON immediately (no PDF/LLM).
- **Miss:** `extract_text_from_upload` → optional 422 if no text → loop backends → normalize tests → write cache → JSON response.
- **502** if every backend fails.

### 4.3 Chat sequence

**Purpose:** Follow-ups; general vs report-grounded chat.

- Body: `message`, `history`, `include_report_context`, optional `report_context` / `report_key`.
- May load disk cache by `report_key` if snapshot missing.
- `_sanitize_report_context` caps payload size.
- Bootstrap user+model turns embed “REPORT ANALYSIS” JSON for grounded mode.
- Last 20 history items; append current message; same LLM priority loop as analyze.
- Reply returned; client updates `chatHistory` (no server chat DB).

### 4.4 Deployment diagram

- Single Python process (Flask, port from `PORT`).
- Depends on `api/.venv`, `api/responses/`, Tesseract on PATH.
- Ollama separate process; Gemini outbound only.

### 4.5 Backend “class” diagram

**Purpose:** Conceptual grouping inside `app.py` (not separate Java-style classes).

- **FlaskApp:** routes.
- **TextExtraction:** PDF/OCR pipeline.
- **LLMBackends:** priority + try-* helpers.
- **ReportCache:** keys and file paths.
- **ContextSanitize:** sanitize, normalize, bootstrap.

### 4.6 State diagram

- **NoReport → Analyzing → ReportReady** or error.
- **ReportReady:** `sessionStorage` + optional server cache; same filename can re-hit cache.
- **Chatting:** optional checkbox per request for report context.

### How the diagrams fit together

| Diagram    | Answers |
|-----------|---------|
| Overview  | Big boxes and stores |
| Analyze seq | Upload PDF step-by-step |
| Chat seq  | Prompt assembly and failover |
| Deployment | Local vs cloud processes |
| Backend classes | Where logic lives in `app.py` |
| State     | Session lifecycle |

---

*Generated for ClinicaSense documentation; align paths with your repo if `SETUP.md` lives only under `project/`.*
