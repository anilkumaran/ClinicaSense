"""
ClinicaSense — Flask API for report OCR + LLM analysis and health chatbot.
Serves the SPA from ../ui and JSON endpoints under /api/*.

Backend order is configured with LLM_PRIORITY (default: ollama,gemini). Each backend uses its model env vars
(GEMINI_MODEL, OLLAMA_MODEL). Add new names to _KNOWN_LLM_BACKENDS and branch logic when extending.
"""

from __future__ import annotations

import io
import json
import os
import re

import fitz  # PyMuPDF
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from PIL import Image
import pytesseract

_API_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_API_DIR)
_UI_DIR = os.path.join(_ROOT, "ui")
_RESPONSES_DIR = os.path.join(_API_DIR, "responses")

# Local secrets live next to the backend (optional fallback: repo-root .env)
load_dotenv(os.path.join(_API_DIR, ".env"))
load_dotenv(os.path.join(_ROOT, ".env"))

app = Flask(
    __name__,
    static_folder=os.path.join(_UI_DIR, "static"),
    static_url_path="/static",
    template_folder=_UI_DIR,
)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB uploads
# Avoid stale HTML/CSS/JS when iterating on the UI (browser aggressive caching).
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0


@app.after_request
def _no_store_for_ui_assets(response):
    path = request.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


# Same default as AdPulseAI services/llm_service.py (GEMINI_MODEL_NAME)
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

OLLAMA_HOST = (os.environ.get("OLLAMA_HOST") or "").strip() or None
OLLAMA_TIMEOUT_SEC = float(os.environ.get("OLLAMA_TIMEOUT_SEC", "180"))

# Extensible: add keys here and handle them in _run_analyze_backends / _run_chat_backends.
_KNOWN_LLM_BACKENDS = frozenset({"ollama", "gemini"})


def _llm_priority() -> list[str]:
    """Order in which to try LLM backends (from LLM_PRIORITY). Default: Ollama first, then Gemini."""
    raw = (os.environ.get("LLM_PRIORITY") or "ollama,gemini").strip().lower()
    order: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        p = part.strip().lower()
        if p in _KNOWN_LLM_BACKENDS and p not in seen:
            order.append(p)
            seen.add(p)
    return order if order else ["ollama", "gemini"]


def _ollama_auto_fallback_enabled() -> bool:
    """Deprecated for ordering: use LLM_PRIORITY. Kept for health / backward compat."""
    raw = (os.environ.get("OLLAMA_AUTO_FALLBACK", "1") or "").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _ollama_model_name() -> str:
    return (os.environ.get("OLLAMA_MODEL") or "llama3.2").strip()


def _ollama_enabled() -> bool:
    """When False, skip Ollama entirely (OLLAMA_ENABLED=0)."""
    raw = (os.environ.get("OLLAMA_ENABLED") or "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


_gemini_client: genai.Client | None = None

REPORT_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "abnormalities": {"type": "array", "items": {"type": "string"}},
        "tests": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "test_name": {"type": "string"},
                    "result": {"type": "string"},
                    "reference_range": {"type": "string"},
                    "reference_range_source": {
                        "type": "string",
                        "enum": ["report", "clinicasense_estimate"],
                    },
                },
                "required": ["test_name", "result", "reference_range"],
            },
        },
    },
    "required": ["summary", "abnormalities", "tests"],
}

MEDICAL_CHAT_SYSTEM_BASE = """You are ClinicaSense, a calm, clear medical information assistant.
You explain concepts in plain language suitable for a general audience.
You are not a substitute for a licensed clinician; always encourage users to seek professional care for diagnosis, treatment, or emergencies.
If asked about emergencies or severe symptoms, advise calling local emergency services immediately.
Stay factual, avoid definitive diagnoses from limited information, and cite uncertainty when appropriate.
For general medical questions (symptoms, conditions, definitions) with no personal lab data in this thread, answer from general medical knowledge only. Do not invent or interpret lab values the user did not provide in this conversation."""

MEDICAL_CHAT_REPORT_SUFFIX = """
When this thread includes a user message with ---- REPORT ANALYSIS ---- JSON from the user's ClinicaSense upload (and the following model acknowledgment), the user chose to ask about that report. Then you MUST use that JSON for questions about their results, "above", "this report", or their overall picture—never claim the report was not received. Stay within that JSON plus general medical education; do not invent numbers beyond it.
Each test row may include reference_range_source: use "report" ranges as from their lab; treat "clinicasense_estimate" as approximate typical intervals added when the lab omitted a range—not a substitute for their lab's printed reference."""

CHAT_OUTPUT_STYLE = """
How to write every reply (important for readability):
- Use a warm, conversational tone. Start with a short direct answer to what they asked.
- Use short paragraphs (at most about four sentences each), separated by a blank line.
- When you have several points, use simple bullet lines starting with "- " (one idea per line).
- Explain any medical term in plain English the first time you use it.
- Avoid dense walls of text, tables, or HTML; plain text only. No markdown headings like ###."""


def _chat_system_instruction(*, include_report_context: bool) -> str:
    core = MEDICAL_CHAT_SYSTEM_BASE.strip()
    if include_report_context:
        core += "\n" + MEDICAL_CHAT_REPORT_SUFFIX.strip()
    return core + "\n" + CHAT_OUTPUT_STYLE.strip()

REPORT_CONTEXT_MAX_SUMMARY = 24_000
REPORT_CONTEXT_MAX_OCR = 8_000
REPORT_CONTEXT_MAX_ABNORMALITIES = 40
REPORT_CONTEXT_MAX_TESTS = 150
REPORT_CONTEXT_MAX_STRING = 2_000


def _normalize_test_rows(tests: object) -> list[dict]:
    """Ensure each test row includes reference_range_source: report | clinicasense_estimate."""
    if not isinstance(tests, list):
        return []
    out: list[dict] = []
    for t in tests[:REPORT_CONTEXT_MAX_TESTS]:
        if not isinstance(t, dict):
            continue
        test_name = str(t.get("test_name", ""))[:REPORT_CONTEXT_MAX_STRING]
        result = str(t.get("result", ""))[:REPORT_CONTEXT_MAX_STRING]
        reference_range = str(t.get("reference_range", ""))[:REPORT_CONTEXT_MAX_STRING]
        raw_src = t.get("reference_range_source")
        if isinstance(raw_src, str) and raw_src.strip().lower() == "clinicasense_estimate":
            source = "clinicasense_estimate"
        else:
            source = "report"
        out.append(
            {
                "test_name": test_name,
                "result": result,
                "reference_range": reference_range,
                "reference_range_source": source,
            }
        )
    return out


def _sanitize_report_context(raw: object) -> dict | None:
    """Validate optional client-provided report snapshot for chat; return None if empty/invalid."""
    if not isinstance(raw, dict):
        return None
    summary = raw.get("summary")
    if not isinstance(summary, str):
        summary = ""
    summary = summary[:REPORT_CONTEXT_MAX_SUMMARY]

    ab = raw.get("abnormalities")
    if not isinstance(ab, list):
        ab = []
    out_ab: list[str] = []
    for x in ab[:REPORT_CONTEXT_MAX_ABNORMALITIES]:
        if isinstance(x, str) and x.strip():
            out_ab.append(x.strip()[:REPORT_CONTEXT_MAX_STRING])

    tests = raw.get("tests")
    out_tests = _normalize_test_rows(tests if isinstance(tests, list) else [])

    ocr = raw.get("ocr_preview")
    if not isinstance(ocr, str):
        ocr = ""
    ocr = ocr[:REPORT_CONTEXT_MAX_OCR]

    source = raw.get("source")
    if not isinstance(source, str):
        source = ""
    source = source[:64]

    if not summary.strip() and not out_ab and not out_tests and not ocr.strip():
        return None

    return {
        "summary": summary.strip(),
        "abnormalities": out_ab,
        "tests": out_tests,
        "ocr_preview": ocr.strip(),
        "source": source.strip(),
    }


def _include_report_context_in_chat(body: dict) -> bool:
    """Client must opt in so general questions are not answered with lab-report data."""
    v = body.get("include_report_context")
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return False


def _report_cache_key(filename: str) -> str:
    base = os.path.basename((filename or "").strip()) or "report"
    base = re.sub(r"[^a-zA-Z0-9._-]+", "_", base).strip("._") or "report"
    return base.lower()[:180]


def _ensure_responses_dir() -> None:
    os.makedirs(_RESPONSES_DIR, exist_ok=True)


def _response_cache_path(report_key: str) -> str:
    safe = _report_cache_key(report_key)
    return os.path.join(_RESPONSES_DIR, f"{safe}.json")


def _read_cached_analysis(report_key: str) -> dict | None:
    path = _response_cache_path(report_key)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fp:
            data = json.load(fp)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def _report_bootstrap_contents(report_context: dict) -> list[types.Content]:
    """User+model turns so Gemini sees the report in proper chat alternation (re-prepended each request)."""
    block = json.dumps(report_context, ensure_ascii=False, indent=2)
    user_text = (
        "The user ran ClinicaSense on an uploaded lab report. Below is the JSON analysis returned by ClinicaSense "
        "(summary, possible abnormalities, and structured test rows). They will ask follow-up questions that may "
        "say things like 'from above report' without repeating the data.\n\n"
        f"---- REPORT ANALYSIS ----\n{block}\n---- END ----"
    )
    model_text = (
        "I have read the ClinicaSense analysis JSON above. I will use it only for questions that relate to that "
        "report or its values, together with general medical information when helpful. I will not say the report "
        "was missing while this JSON is in the thread."
    )
    return [
        types.Content(role="user", parts=[types.Part.from_text(text=user_text)]),
        types.Content(role="model", parts=[types.Part.from_text(text=model_text)]),
    ]


REPORT_ANALYSIS_PROMPT = """You receive raw OCR text extracted from a medical lab or imaging report (may contain noise or incomplete lines).

Return JSON matching the provided schema (response format is enforced).

Abbreviations and names (apply everywhere below):
- Lab reports use many abbreviations (e.g. WBC, RBC, Hgb, PLT, ALT, AST, TSH, HbA1c, eGFR, INR). Whenever you mention a test or concept that has a common abbreviation, include BOTH the readable name and the abbreviation in the same phrase.
- Preferred patterns (pick one per mention): "white blood cells (WBC)", "WBC — white blood cell count", or "hemoglobin (Hgb)". Use the abbreviation that appears in the OCR when possible, but always add the expanded plain-language name if the OCR is abbreviation-only.
- For panel or section titles in the summary (e.g. CBC, BMP, CMP, LFTs), spell them out once nearby: e.g. "complete blood count (CBC)".

Field "summary" (string, patient-facing):
- Write as if speaking to the person who had the test: warm, calm, plain English (about 8th–10th grade reading level).
- Open with one or two sentences on what kind of report this is and the big picture in everyday words.
- Then 2–3 short paragraphs with a blank line between each (use real line breaks in the summary string so it is easy to read on screen).
- In each paragraph, keep sentences fairly short. Follow the abbreviation rules above so no unexplained letter codes remain.
- If the extracted values appear to fall within the stated reference ranges and nothing concerning stands out, say so clearly in plain language (e.g. that things look normal or reassuring on this read-through). This is not a diagnosis—still encourage follow-up with their clinician.
- If something is uncertain or OCR is noisy, say so honestly. End with a gentle reminder to discuss with their clinician for decisions.
- Do not use markdown (#, **, tables); plain sentences only inside the JSON string.

Field "abnormalities": short bullet-style strings (each one line, easy to read)—only items that may be outside typical ranges, borderline in a way that matters, or worth asking a doctor about.
- Use [] when everything appears within the reported reference ranges and there is no specific concern to flag. Do not invent problems when values look in range.
- Each non-empty line should name the test with abbreviation + expansion when applicable (e.g. "Alanine aminotransferase (ALT) appears above the stated reference range.").

Field "tests": each row has test_name, result, reference_range, and reference_range_source.
- For "test_name", always use a string that includes the full common name and the usual abbreviation when one exists, in this shape: "Full name (ABBREV)" (example: "Thyroid-stimulating hormone (TSH)"). If the OCR shows only an obscure abbreviation you can expand, use "ABBREV — full name". If no standard abbreviation exists, use the clearest full name only.
- For "reference_range": use the lab's printed range when it appears in the OCR for that row (units included when known). Use "" only if there is truly no range and you cannot responsibly estimate.
- For "reference_range_source":
  * Use "report" when the reference_range text is taken from (or clearly implied only by) the OCR/lab report.
  * Use "clinicasense_estimate" when you supply a typical adult reference interval because the report omitted it or OCR lost it. Base estimates on common laboratory medicine references; state units; keep the string concise. These are educational approximations—real labs and populations vary.
- Every row MUST set reference_range_source correctly. Never label a guessed range as "report".

Rules:
- If OCR is too garbled to trust, say that clearly in summary, use [] for abnormalities and tests.
- Do not invent patient result values; "result" must reflect numbers or text that reasonably appear in the OCR for that test. Supplying a missing reference interval is allowed when marked with reference_range_source "clinicasense_estimate"."""


def get_gemini_client() -> genai.Client:
    global _gemini_client
    if _gemini_client is None:
        api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        _gemini_client = genai.Client(api_key=api_key)
    return _gemini_client


def _gemini_configured() -> bool:
    return bool((os.environ.get("GEMINI_API_KEY") or "").strip())


def _ollama_client():
    from ollama import Client

    if OLLAMA_HOST:
        return Client(host=OLLAMA_HOST, timeout=OLLAMA_TIMEOUT_SEC)
    return Client(timeout=OLLAMA_TIMEOUT_SEC)


def _ollama_analyze_report(ocr_text: str) -> tuple[dict, str]:
    """Run report analysis via Ollama generate (JSON). Raises on failure."""
    from ollama import ResponseError

    prompt = (
        f"{REPORT_ANALYSIS_PROMPT}\n\n--- OCR START ---\n{ocr_text}\n--- OCR END ---\n\n"
        "Respond with ONLY a single JSON object (no markdown fences, no commentary). "
        'Keys: "summary" (string), "abnormalities" (array of strings), "tests" (array of '
        'objects with "test_name", "result", "reference_range", "reference_range_source" '
        '("report" or "clinicasense_estimate") strings).'
    )
    client = _ollama_client()
    try:
        resp = client.generate(
            model=_ollama_model_name(),
            prompt=prompt,
            stream=False,
            format="json",
            options={"temperature": 0.2},
        )
    except TypeError:
        resp = client.generate(
            model=_ollama_model_name(),
            prompt=prompt,
            stream=False,
            options={"temperature": 0.2},
        )
    except ResponseError as exc:
        err = exc.error if isinstance(exc.error, str) else str(exc.error)
        raise RuntimeError(f"Ollama: {err}") from exc
    except ConnectionError as exc:
        raise RuntimeError(
            f"Cannot reach Ollama at {OLLAMA_HOST or '127.0.0.1:11434'}. Run `ollama serve` and `ollama pull {_ollama_model_name()}`."
        ) from exc

    raw = (getattr(resp, "response", None) or getattr(resp, "text", None) or "").strip()
    payload = parse_json_response(raw)
    return payload, raw


def _genai_contents_to_ollama_messages(
    contents: list[types.Content],
    system_instruction: str,
) -> list[dict]:
    msgs: list[dict] = []
    if system_instruction.strip():
        msgs.append({"role": "system", "content": system_instruction.strip()})
    for c in contents:
        parts_text: list[str] = []
        for p in c.parts or []:
            t = getattr(p, "text", None)
            if t:
                parts_text.append(t)
        body = "".join(parts_text).strip()
        if not body:
            continue
        role = c.role or "user"
        ollama_role = "assistant" if role == "model" else "user"
        msgs.append({"role": ollama_role, "content": body})
    return msgs


def _ollama_chat_reply(contents: list[types.Content], system_instruction: str) -> str:
    from ollama import ResponseError

    messages = _genai_contents_to_ollama_messages(contents, system_instruction)
    client = _ollama_client()
    try:
        resp = client.chat(model=_ollama_model_name(), messages=messages)
    except ResponseError as exc:
        err = exc.error if isinstance(exc.error, str) else str(exc.error)
        raise RuntimeError(f"Ollama: {err}") from exc
    except ConnectionError as exc:
        raise RuntimeError(
            f"Cannot reach Ollama at {OLLAMA_HOST or '127.0.0.1:11434'}. Run `ollama serve` and `ollama pull {_ollama_model_name()}`."
        ) from exc
    return (resp.message.content or "").strip()


def ocr_image(image: Image.Image) -> str:
    return pytesseract.image_to_string(image) or ""


def extract_text_from_pdf(data: bytes) -> str:
    """Prefer embedded text; fall back to rendering pages and OCR."""
    doc = fitz.open(stream=data, filetype="pdf")
    parts: list[str] = []
    try:
        for page in doc:
            text = page.get_text("text") or ""
            if text.strip():
                parts.append(text.strip())
            else:
                pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                parts.append(ocr_image(img))
    finally:
        doc.close()
    return "\n\n".join(parts)


def extract_text_from_upload(file_storage) -> tuple[str, str]:
    """Returns (extracted_text, source_label)."""
    raw = file_storage.read()
    if not raw:
        return "", "empty"

    name = (file_storage.filename or "").lower()
    mime = (file_storage.mimetype or "").lower()

    if name.endswith(".pdf") or "pdf" in mime:
        return extract_text_from_pdf(raw), "pdf"

    # Images are intentionally disabled for now (future feature).
    return "", "image_future"

    try:
        img = Image.open(io.BytesIO(raw))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        try:
            return ocr_image(img), "image"
        except Exception as exc:  # noqa: BLE001
            # Common local setup issue: tesseract binary not installed / not on PATH.
            if exc.__class__.__name__ == "TesseractNotFoundError":
                return "", "tesseract_missing"
            app.logger.warning("OCR failed for image upload (%s): %s", name or mime or "image", exc)
            return "", "ocr_error"
    except Exception as exc:  # noqa: BLE001
        app.logger.warning("Unsupported upload (name=%s mime=%s): %s", name, mime, exc)
        return "", "unsupported"


def parse_json_response(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def _gemini_error_message(exc: BaseException) -> str:
    detail = str(exc)
    low = detail.lower()
    if isinstance(exc, genai_errors.ClientError):
        if "429" in detail or "resource_exhausted" in low or "spending cap" in low or "quota" in low:
            return (
                "Google Gemini returned 429 (quota / billing limit). This is usually not a bad API key—it means "
                "your Google AI project hit a usage or monthly spend cap.\n\n"
                "What to do: open https://ai.studio/spend and raise the spend cap or wait until your quota resets. "
                "For new analyses, ClinicaSense can still use a saved file under api/responses/ if you analyzed "
                "that filename before.\n\n"
                f"Technical detail: {detail}"
            )
        return (
            "Gemini rejected this request (check API key, model access, and quotas). "
            f"Details: {detail}"
        )
    if isinstance(exc, genai_errors.ServerError):
        return f"Gemini is temporarily unavailable. Try again shortly. Details: {detail}"
    return detail


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html")


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify(
        {
            "status": "ok",
            "llm_priority": _llm_priority(),
            "gemini_model": GEMINI_MODEL,
            "gemini_configured": _gemini_configured(),
            "ollama_model": _ollama_model_name(),
            "ollama_enabled": _ollama_enabled(),
            "ollama_auto_fallback": _ollama_auto_fallback_enabled(),
        }
    )


def _analysis_response_payload(
    *,
    summary: str,
    abnormalities: list,
    tests: list,
    ocr_preview: str,
    source: str,
    report_key: str,
    cached: bool,
    llm: str = "ollama",
) -> dict:
    llm_model = GEMINI_MODEL if llm == "gemini" else _ollama_model_name()
    return {
        "summary": summary,
        "abnormalities": abnormalities,
        "tests": tests,
        "ocr_preview": ocr_preview,
        "source": source,
        "report_key": report_key,
        "cached": cached,
        "llm": llm,
        "llm_model": llm_model,
    }


def _analyze_try_gemini(ocr_text: str) -> tuple[dict | None, str, BaseException | None]:
    raw = ""
    try:
        client = get_gemini_client()
        user_content = f"{REPORT_ANALYSIS_PROMPT}\n\n--- OCR START ---\n{ocr_text}\n--- OCR END ---"
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=user_content,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_json_schema=REPORT_JSON_SCHEMA,
            ),
        )
        raw = (response.text or "").strip()
        return parse_json_response(raw), raw, None
    except json.JSONDecodeError as exc:
        return None, raw, exc
    except (genai_errors.ClientError, genai_errors.ServerError) as exc:
        return None, raw, exc
    except Exception as exc:  # noqa: BLE001
        return None, raw, exc


def _analyze_try_ollama(ocr_text: str) -> tuple[dict | None, str, BaseException | None]:
    try:
        payload, raw = _ollama_analyze_report(ocr_text)
        return payload, raw, None
    except Exception as exc:  # noqa: BLE001
        return None, "", exc


@app.route("/api/analyze-report", methods=["POST"])
def analyze_report():
    if "file" not in request.files:
        return jsonify({"error": "No file part named 'file'."}), 400
    f = request.files["file"]
    if not f or f.filename == "":
        return jsonify({"error": "No file selected."}), 400

    report_key = _report_cache_key(f.filename)
    cache_path = _response_cache_path(report_key)
    if os.path.isfile(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as fp:
                cached = json.load(fp)
        except (OSError, json.JSONDecodeError):
            cached = None
        if isinstance(cached, dict):
            summary = cached.get("summary") or ""
            abnormalities = cached.get("abnormalities") or []
            if isinstance(abnormalities, str):
                abnormalities = [abnormalities] if abnormalities.strip() else []
            if not isinstance(abnormalities, list):
                abnormalities = []
            tests = cached.get("tests") or []
            if not isinstance(tests, list):
                tests = []
            preview = cached.get("ocr_preview") or ""
            if not isinstance(preview, str):
                preview = ""
            src = cached.get("source") or ""
            if not isinstance(src, str):
                src = ""
            rk = cached.get("report_key") or report_key
            if not isinstance(rk, str):
                rk = report_key
            llm_cached = cached.get("llm") if isinstance(cached.get("llm"), str) else "ollama"
            tests = _normalize_test_rows(tests)
            app.logger.info(
                "analyze-report: served from cache report_key=%s stored_llm=%s",
                _report_cache_key(rk),
                llm_cached,
            )
            return jsonify(
                _analysis_response_payload(
                    summary=summary,
                    abnormalities=abnormalities,
                    tests=tests,
                    ocr_preview=preview,
                    source=src,
                    report_key=_report_cache_key(rk),
                    cached=True,
                    llm=llm_cached,
                )
            )

    try:
        f.stream.seek(0)
    except OSError:
        pass

    try:
        ocr_text, source = extract_text_from_upload(f)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"Could not read file: {exc!s}"}), 400

    if not ocr_text.strip():
        app.logger.warning(
            "analyze-report: no extracted text (source=%s name=%s mime=%s)",
            source,
            getattr(f, "filename", None),
            getattr(f, "mimetype", None),
        )
        if source == "unsupported":
            msg = (
                "This file type could not be read as a PDF or image. Try uploading a PNG/JPG, or a PDF. "
                "Some formats like HEIC may not be supported by your local image libraries."
            )
        elif source == "image_future":
            msg = "Image upload is a planned future feature. For now, please upload a PDF."
        elif source == "tesseract_missing":
            msg = (
                "OCR is not available because the Tesseract binary was not found on this machine. "
                "Install it and try again (macOS: `brew install tesseract`)."
            )
        elif source == "image":
            msg = (
                "No text could be extracted from this image. Make sure Tesseract is installed and available on your "
                "system (macOS: `brew install tesseract`), and try a clearer image (higher resolution, good contrast, "
                "no blur)."
            )
        elif source == "ocr_error":
            msg = (
                "OCR failed on this image. Ensure Tesseract is installed (macOS: `brew install tesseract`) and try a "
                "clearer PNG/JPG. If the issue persists, try a different image export (some PNGs can be malformed)."
            )
        elif source == "pdf":
            msg = (
                "No text could be extracted from this PDF. If it's a scanned PDF, try a clearer scan or ensure OCR "
                "is enabled (Tesseract must be installed for scanned PDFs)."
            )
        else:
            msg = "No text could be extracted. Try a clearer scan or a PDF with selectable text."
        return jsonify(
            {
                "error": msg,
                "ocr_preview": "",
                "source": source,
            }
        ), 422

    preview = ocr_text.strip()[:2000]
    raw = ""
    payload: dict | None = None
    llm_backend = "gemini"
    errors_by_backend: dict[str, BaseException] = {}
    json_decode_err: json.JSONDecodeError | None = None

    for backend in _llm_priority():
        if backend == "ollama":
            if not _ollama_enabled():
                continue
            pl, rw, err = _analyze_try_ollama(ocr_text)
            if err is None and pl is not None:
                payload, raw, llm_backend = pl, rw, "ollama"
                app.logger.info(
                    "analyze-report: response from Ollama model=%s report_key=%s",
                    _ollama_model_name(),
                    report_key,
                )
                break
            if err is not None:
                errors_by_backend["ollama"] = err
                app.logger.warning("analyze-report: Ollama failed (%s)", err)
        elif backend == "gemini":
            if not _gemini_configured():
                continue
            pl, rw, err = _analyze_try_gemini(ocr_text)
            if err is not None and isinstance(err, json.JSONDecodeError):
                json_decode_err = err
            if err is None and pl is not None:
                payload, raw, llm_backend = pl, rw, "gemini"
                app.logger.info(
                    "analyze-report: response from Gemini model=%s report_key=%s",
                    GEMINI_MODEL,
                    report_key,
                )
                break
            if err is not None:
                errors_by_backend["gemini"] = err
                app.logger.warning("analyze-report: Gemini failed (%s)", err)

    if payload is None:
        if json_decode_err is not None:
            return jsonify(
                {
                    "error": "The model returned invalid JSON. Try again or use a clearer document.",
                    "ocr_preview": preview,
                    "raw_model_output": (raw or "")[:8000],
                }
            ), 502
        errs: list[str] = []
        if "gemini" in errors_by_backend:
            ge = errors_by_backend["gemini"]
            if isinstance(ge, (genai_errors.ClientError, genai_errors.ServerError)):
                errs.append(_gemini_error_message(ge))
            else:
                errs.append(str(ge))
        if "ollama" in errors_by_backend:
            errs.append(f"Ollama ({_ollama_model_name()}): {errors_by_backend['ollama']!s}")
        if not errs:
            errs.append(
                "No LLM available. Set LLM_PRIORITY (e.g. ollama,gemini), run `ollama serve` and "
                f"`ollama pull {_ollama_model_name()}`, and/or set GEMINI_API_KEY."
            )
        return jsonify({"error": " ".join(errs), "ocr_preview": preview}), 502

    # Normalize shape
    summary = payload.get("summary") or ""
    abnormalities = payload.get("abnormalities") or []
    if isinstance(abnormalities, str):
        abnormalities = [abnormalities] if abnormalities.strip() else []
    tests = payload.get("tests") or []
    if not isinstance(tests, list):
        tests = []
    tests = _normalize_test_rows(tests)

    out = _analysis_response_payload(
        summary=summary,
        abnormalities=abnormalities,
        tests=tests,
        ocr_preview=preview,
        source=source,
        report_key=report_key,
        cached=False,
        llm=llm_backend,
    )
    try:
        _ensure_responses_dir()
        with open(cache_path, "w", encoding="utf-8") as fp:
            json.dump(out, fp, ensure_ascii=False, indent=2)
        app.logger.info("Saved report cache to %s", cache_path)
    except OSError as exc:
        # Still return the analysis to the client; cache is best-effort.
        app.logger.warning("Could not write report cache %s: %s", cache_path, exc)

    return jsonify(out)


def _chat_try_gemini(
    contents: list[types.Content],
    *,
    include_report_context: bool,
) -> tuple[str | None, BaseException | None]:
    try:
        client = get_gemini_client()
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=_chat_system_instruction(include_report_context=include_report_context),
            ),
        )
        return (response.text or "").strip() or None, None
    except (genai_errors.ClientError, genai_errors.ServerError) as exc:
        return None, exc
    except Exception as exc:  # noqa: BLE001
        return None, exc


def _chat_try_ollama(
    contents: list[types.Content],
    *,
    include_report_context: bool,
) -> tuple[str | None, BaseException | None]:
    try:
        reply = _ollama_chat_reply(
            contents,
            _chat_system_instruction(include_report_context=include_report_context),
        ).strip() or None
        return reply, None
    except Exception as exc:  # noqa: BLE001
        return None, exc


@app.route("/api/chat", methods=["POST"])
def chat():
    body = request.get_json(silent=True) or {}
    message = (body.get("message") or "").strip()
    if not message:
        return jsonify({"error": "message is required"}), 400

    history = body.get("history") or []
    if not isinstance(history, list):
        history = []

    include_report = _include_report_context_in_chat(body)
    report_context = None
    if include_report:
        report_context = _sanitize_report_context(body.get("report_context"))
        if report_context is None:
            rk = body.get("report_key")
            if isinstance(rk, str) and rk.strip():
                disk = _read_cached_analysis(rk.strip())
                if disk:
                    report_context = _sanitize_report_context(disk)

    contents: list[types.Content] = []
    if report_context:
        contents.extend(_report_bootstrap_contents(report_context))

    for item in history[-20:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = (item.get("content") or "").strip()
        if not content or role not in ("user", "model"):
            continue
        contents.append(
            types.Content(
                role=role,
                parts=[types.Part.from_text(text=content)],
            )
        )
    contents.append(
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=message)],
        )
    )

    reply: str | None = None
    llm_used = "gemini"
    errors_by_backend: dict[str, BaseException] = {}

    for backend in _llm_priority():
        if backend == "ollama":
            if not _ollama_enabled():
                continue
            rep, err = _chat_try_ollama(contents, include_report_context=include_report)
            if err is None and rep:
                reply = rep
                llm_used = "ollama"
                break
            if err is not None:
                errors_by_backend["ollama"] = err
                app.logger.warning("chat: Ollama failed (%s)", err)
        elif backend == "gemini":
            if not _gemini_configured():
                continue
            rep, err = _chat_try_gemini(contents, include_report_context=include_report)
            if err is None and rep:
                reply = rep
                llm_used = "gemini"
                break
            if err is not None:
                errors_by_backend["gemini"] = err
                app.logger.warning("chat: Gemini failed (%s)", err)

    if not reply:
        errs: list[str] = []
        if "gemini" in errors_by_backend:
            ge = errors_by_backend["gemini"]
            if isinstance(ge, (genai_errors.ClientError, genai_errors.ServerError)):
                errs.append(_gemini_error_message(ge))
            else:
                errs.append(str(ge))
        if "ollama" in errors_by_backend:
            errs.append(f"Ollama ({_ollama_model_name()}): {errors_by_backend['ollama']!s}")
        if not errs:
            errs.append(
                "No LLM for chat. Set LLM_PRIORITY (e.g. ollama,gemini), GEMINI_API_KEY, and/or run `ollama serve` "
                f"with `ollama pull {_ollama_model_name()}`."
            )
        return jsonify({"error": " ".join(errs)}), 502

    llm_model = GEMINI_MODEL if llm_used == "gemini" else _ollama_model_name()
    app.logger.info(
        "chat: response from %s (%s) include_report_context=%s",
        llm_used,
        llm_model,
        include_report,
    )
    return jsonify({"reply": reply, "llm": llm_used, "llm_model": llm_model})


_ensure_responses_dir()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
