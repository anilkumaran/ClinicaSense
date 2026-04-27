# Gamma Prompt — ClinicaSense Project PPT (self-contained)

You are Gamma. Generate an **8-slide** project presentation in **16:9**.

## Visual style (match the provided sample deck look)
Recreate the look of a modern “Healthcare GenAI | Project Presentation” deck:
- Clean, professional healthcare + AI aesthetic
- Consistent typography hierarchy (bold headings, lighter body)
- Subtle gradients / tinted section backgrounds (blue/green/orange accents)
- Rounded cards, light shadows, generous whitespace
- Minimal, consistent icon style (flat / simple)
- Keep slides uncluttered: **max 4–5 bullets** per slide

If you cannot reference the sample deck directly, approximate it using:
- Primary accent: **Medical blue** (#0d6efd-ish)
- Secondary accent: **Calm green** (#198754-ish)
- Third accent: **Soft orange** (#ffc107-ish)
- Background: very light gray/white with subtle gradient

## Important constraints
- ClinicaSense currently supports **PDF uploads** (images are a future feature).
- Local-first: default LLM order is **Ollama → Gemini** via `LLM_PRIORITY=ollama,gemini` (Gemini is optional/conditional).
- Avoid medical claims. Use “education/assistive” language.

## Title slide
- **Title:** ClinicaSense — AI‑Powered, Local‑First Lab Report Assistant
- **Subtitle:** Turn lab report PDFs into plain‑language summaries + structured values, then ask grounded follow‑up questions
- **Prepared By:**  
  - Sharanya B (25000I0011)  
  - Sabitha G (25000I0052)
- **Project Guide:** Saloni F

## Slides (generate all content) — match these exact section titles

### 1) Title (cover)
Use a strong hero layout with a subtle medical/AI background pattern and the title/subtitle/meta.

### 2) Abstract
Bullets (keep tight, like the sample):
- AI improves patient care and clinical decision-making
- Integrated system analyzes **lab report PDFs** and powers an intelligent chatbot
- Leverages NLP, Large Language Models (LLMs), and semantic retrieval to ground answers
- Delivers patient-friendly, jargon-free explanations

Add a “Core Components” row with 4 labeled icons:
**PDF Text Extraction** • **NLP** • **LLMs** • **Semantic Retrieval**

Quote at bottom:
“Transforming passive reports into active, understandable guidance.”

### 3) Introduction
Bullets:
- AI is transforming healthcare systems globally, yet patients face a literacy gap
- Most individuals struggle to interpret complex medical reports and terminology
- Our solution combines automated report analysis with a conversational AI chatbot
- Provides instant, simplified explanations and contextual answers

Add a small callout line (like sample):
**Report + Chatbot** — Unified architecture for end-to-end patient support.

### 4) Literature Review
Two-column layout, matching the sample:

**📊 Existing Landscape**
- AI widely used in diagnostics (imaging, pathology)
- Chatbots deployed for symptom checking and triage
- Gap: many systems operate in silos — separate analysis and conversation
- Limited patient-centric integration for report comprehension

**✨ Proposed Innovation (ClinicaSense)**
- Integrated pipeline combining document intelligence + LLM chat
- Retrieval grounding: follow-up chat uses the extracted report JSON when enabled
- Improves trustworthiness with provenance labeling (report vs estimate for ranges)

Quote:
“Few integrated solutions exist — we bridge the gap.”

### 5) Methodology
Three blocks (like sample): **📄 Report Analysis**, **💬 Chatbot Engine**, **🖥 Interface**

**📄 Report Analysis**
- PDF text extraction (embedded text when available; OCR only if needed)
- Produces structured JSON: summary, follow-ups, extracted values table
- Expands common abbreviations in patient-facing summary (e.g., WBC, HbA1c)

**💬 Chatbot Engine**
- Local-first LLM routing via `LLM_PRIORITY` (default Ollama → Gemini)
- Report-grounded follow-ups via “About my analyzed report” toggle
- Clear labeling when a “typical” reference range is estimated (vs from report)

**🖥 Interface**
- Flask-based web application with integrated report + chat UI
- Frontend: HTML/CSS/JS; backend: Python
- Include a UI visual: a clean “app screenshot-style” mock showing:
  1) PDF upload + Analyze button
  2) Results summary + extracted values table
  3) Chat with report-follow-up toggle

### 6) Experimental Study
Present as a small evaluation plan/pilot (do NOT fabricate real numbers if not provided):

**📋 Evaluation Setup**
- Dataset: sample de-identified PDFs (lab reports)
- Metrics: readability/understanding (user study), response time, usability (SUS-style)
- Compare: baseline “manual reading” vs ClinicaSense summary + grounded chat

**🔬 Methodology**
- Blind review by a small mixed group (students + laypersons)
- Check correctness against the report text and reference ranges shown
- Measure consistency of structured extraction (tests table) across reruns

Tech stack line (small): Ollama • Gemini (optional) • PDF extraction/OCR • Flask

### 7) Key Results
If you have real numbers, include them; otherwise show “Pilot targets” (clearly labeled).

Suggested layout:
- 3 KPI cards (Accuracy / Grounded Q&A / Avg response time)
- 1 line of user feedback bullets (e.g., “improved understanding”, “less anxiety”)

Important: label numbers as **Pilot targets** if not measured.

### 8) Conclusion & Future Work
**✅ Impact**
- Improves accessibility and health literacy with patient-friendly explanations
- Seamless combination of report analysis + chat reduces confusion and follow-up burden
- Enhances understanding without replacing clinical consultation

**🚀 Future Roadmap**
- Image upload support (future feature)
- Multilingual support
- EHR integration (FHIR/HL7)
- Explainable AI / clinical validation tooling

Footer (small):
Prepared By: Sharanya B (25000I0011), Sabitha G (25000I0052) • Project Guide: Saloni F

