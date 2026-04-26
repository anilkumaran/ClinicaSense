"""
ClinicaSense — Flask API for report OCR + Gemini analysis and health chatbot.
Serves the SPA from ../ui and JSON endpoints under /api/*.

Gemini: same stack as AdPulseAI — `google-genai` + default model `gemini-2.5-flash`.
If Gemini errors or `GEMINI_API_KEY` is missing, falls back to local Ollama when enabled (see `OLLAMA_AUTO_FALLBACK`).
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

# Same default as AdPulseAI services/llm_service.py (GEMINI_MODEL_NAME)
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

OLLAMA_HOST = (os.environ.get("OLLAMA_HOST") or "").strip() or None
OLLAMA_TIMEOUT_SEC = float(os.environ.get("OLLAMA_TIMEOUT_SEC", "180"))


def _ollama_auto_fallback_enabled() -> bool:
    """When True (default), try Ollama after Gemini fails using OLLAMA_MODEL or llama3.2."""
    raw = (os.environ.get("OLLAMA_AUTO_FALLBACK", "1") or "").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _ollama_model_name() -> str:
    return (os.environ.get("OLLAMA_MODEL") or "llama3.2").strip()


def _ollama_should_try() -> bool:
    if _ollama_auto_fallback_enabled():
        return True
    return bool((os.environ.get("OLLAMA_MODEL") or "").strip())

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
When this thread includes a user message with ---- REPORT ANALYSIS ---- JSON from the user's ClinicaSense upload (and the following model acknowledgment), the user chose to ask about that report. Then you MUST use that JSON for questions about their results, "above", "this report", or their overall picture—never claim the report was not received. Stay within that JSON plus general medical education; do not invent numbers beyond it."""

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
    if not isinstance(tests, list):
        tests = []
    out_tests: list[dict] = []
    for t in tests[:REPORT_CONTEXT_MAX_TESTS]:
        if not isinstance(t, dict):
            continue
        out_tests.append(
            {
                "test_name": str(t.get("test_name", ""))[:REPORT_CONTEXT_MAX_STRING],
                "result": str(t.get("result", ""))[:REPORT_CONTEXT_MAX_STRING],
                "reference_range": str(t.get("reference_range", ""))[:REPORT_CONTEXT_MAX_STRING],
            }
        )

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

Field "summary" (string, patient-facing):
- Write as if speaking to the person who had the test: warm, calm, plain English (about 8th–10th grade reading level).
- Open with one or two sentences on what kind of report this is and the big picture in everyday words.
- Then 2–3 short paragraphs with a blank line between each (use real line breaks in the summary string so it is easy to read on screen).
- In each paragraph, keep sentences fairly short. Avoid lab jargon unless you briefly explain it in parentheses.
- If something is uncertain or OCR is noisy, say so honestly. End with a gentle reminder to discuss with their clinician for decisions.
- Do not use markdown (#, **, tables); plain sentences only inside the JSON string.

Field "abnormalities": short bullet-style strings (each one line, easy to read)—only what may be outside typical ranges or worth asking a doctor about; use [] if none are clear.

Field "tests": rows with test_name, result, reference_range (use "" for reference_range when not in the text). Use clear, human-readable test names.

Rules:
- If OCR is too garbled to trust, say that clearly in summary, use [] for abnormalities and tests.
- Do not invent numbers; only use values that reasonably appear in the OCR text."""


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
        'objects with "test_name", "result", "reference_range" strings).'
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

    try:
        img = Image.open(io.BytesIO(raw))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        return ocr_image(img), "image"
    except Exception:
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
            "model": GEMINI_MODEL,
            "gemini_configured": _gemini_configured(),
            "ollama_auto_fallback": _ollama_auto_fallback_enabled(),
            "ollama_model": _ollama_model_name() if _ollama_should_try() else None,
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
    llm: str = "gemini",
) -> dict:
    return {
        "summary": summary,
        "abnormalities": abnormalities,
        "tests": tests,
        "ocr_preview": ocr_preview,
        "source": source,
        "report_key": report_key,
        "cached": cached,
        "llm": llm,
    }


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
            llm_cached = cached.get("llm") if isinstance(cached.get("llm"), str) else "gemini"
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
        return jsonify(
            {
                "error": "No text could be extracted. Try a clearer scan or a PDF with selectable text.",
                "ocr_preview": "",
                "source": source,
            }
        ), 422

    preview = ocr_text.strip()[:2000]
    raw = ""
    payload: dict | None = None
    gemini_error: BaseException | None = None
    ollama_error: BaseException | None = None
    llm_backend = "gemini"

    if _gemini_configured():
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
            payload = parse_json_response(raw)
        except json.JSONDecodeError as exc:
            gemini_error = exc
            payload = None
        except (genai_errors.ClientError, genai_errors.ServerError) as exc:
            gemini_error = exc
            payload = None
        except Exception as exc:  # noqa: BLE001
            gemini_error = exc
            payload = None

    if payload is None and _ollama_should_try():
        try:
            payload, raw = _ollama_analyze_report(ocr_text)
            llm_backend = "ollama"
            gemini_error = None
        except Exception as exc:  # noqa: BLE001
            ollama_error = exc
            payload = None

    if payload is None:
        if isinstance(gemini_error, json.JSONDecodeError):
            return jsonify(
                {
                    "error": "The model returned invalid JSON. Try again or use a clearer document.",
                    "ocr_preview": preview,
                    "raw_model_output": (raw or "")[:8000],
                }
            ), 502
        errs: list[str] = []
        if gemini_error is not None:
            if isinstance(gemini_error, (genai_errors.ClientError, genai_errors.ServerError)):
                errs.append(_gemini_error_message(gemini_error))
            else:
                errs.append(str(gemini_error))
        if ollama_error is not None:
            errs.append(f"Ollama ({_ollama_model_name()}): {ollama_error!s}")
        if not errs:
            errs.append(
                "No LLM available. Set GEMINI_API_KEY for Gemini, or install Ollama, run `ollama serve`, "
                f"`ollama pull {_ollama_model_name()}`, and keep OLLAMA_AUTO_FALLBACK=1 (default) or set OLLAMA_MODEL."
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
    gemini_error: BaseException | None = None
    ollama_error: BaseException | None = None
    llm_used = "gemini"

    if _gemini_configured():
        try:
            client = get_gemini_client()
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=_chat_system_instruction(include_report_context=include_report),
                ),
            )
            reply = (response.text or "").strip() or None
        except (genai_errors.ClientError, genai_errors.ServerError) as exc:
            gemini_error = exc
        except Exception as exc:  # noqa: BLE001
            gemini_error = exc

    if not reply and _ollama_should_try():
        try:
            reply = _ollama_chat_reply(
                contents,
                _chat_system_instruction(include_report_context=include_report),
            ).strip() or None
            llm_used = "ollama"
        except Exception as exc:  # noqa: BLE001
            ollama_error = exc

    if not reply:
        errs: list[str] = []
        if gemini_error is not None:
            if isinstance(gemini_error, (genai_errors.ClientError, genai_errors.ServerError)):
                errs.append(_gemini_error_message(gemini_error))
            else:
                errs.append(str(gemini_error))
        if ollama_error is not None:
            errs.append(f"Ollama ({_ollama_model_name()}): {ollama_error!s}")
        if not errs:
            errs.append(
                "No LLM for chat. Set GEMINI_API_KEY, or run `ollama serve` with `ollama pull "
                f"{_ollama_model_name()}` (auto-fallback is on by default)."
            )
        return jsonify({"error": " ".join(errs)}), 502

    return jsonify({"reply": reply, "llm": llm_used})


_ensure_responses_dir()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
