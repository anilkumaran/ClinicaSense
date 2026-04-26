(function () {
  const dropZone = document.getElementById("dropZone");
  const fileInput = document.getElementById("fileInput");
  const browseBtn = document.getElementById("browseBtn");
  const fileName = document.getElementById("fileName");
  const analyzeBtn = document.getElementById("analyzeBtn");
  const reportLoading = document.getElementById("reportLoading");
  const reportPlaceholder = document.getElementById("reportPlaceholder");
  const reportError = document.getElementById("reportError");
  const reportContent = document.getElementById("reportContent");
  const summaryText = document.getElementById("summaryText");
  const abnormalitiesBlock = document.getElementById("abnormalitiesBlock");
  const abnormalitiesList = document.getElementById("abnormalitiesList");
  const testsTableBody = document.querySelector("#testsTable tbody");
  const ocrPreview = document.getElementById("ocrPreview");

  const chatWindow = document.getElementById("chatWindow");
  const chatForm = document.getElementById("chatForm");
  const chatInput = document.getElementById("chatInput");
  const chatSendBtn = document.getElementById("chatSendBtn");
  const chatError = document.getElementById("chatError");
  const chatLoadingBar = document.getElementById("chatLoadingBar");
  const chatReportHint = document.getElementById("chatReportHint");
  const chatAboutReport = document.getElementById("chatAboutReport");

  const SS_KEY_CTX = "clinicasense_report_context";
  const SS_KEY_RK = "clinicasense_report_key";

  let selectedFile = null;
  /** @type {{ role: string, content: string }[]} */
  let chatHistory = [];
  /** @type {object | null} Snapshot from last successful report analysis for chat follow-ups */
  let lastReportContext = null;
  /** @type {string | null} Sanitized filename key; server can reload analysis from api/responses/{key}.json */
  let lastReportKey = null;

  function persistReportSession() {
    try {
      if (lastReportKey && lastReportContext) {
        sessionStorage.setItem(SS_KEY_RK, lastReportKey);
        sessionStorage.setItem(SS_KEY_CTX, JSON.stringify(lastReportContext));
      }
    } catch (_e) {
      /* ignore quota / private mode */
    }
  }

  function restoreReportSession() {
    try {
      const rk = sessionStorage.getItem(SS_KEY_RK);
      const raw = sessionStorage.getItem(SS_KEY_CTX);
      if (rk && raw) {
        lastReportKey = rk;
        lastReportContext = JSON.parse(raw);
        syncReportChatHint();
      }
    } catch (_e) {
      lastReportKey = null;
      lastReportContext = null;
    }
  }

  restoreReportSession();

  function setReportLoading(on) {
    reportLoading.classList.toggle("d-none", !on);
    analyzeBtn.disabled = on || !selectedFile;
  }

  function showReportError(msg) {
    reportError.textContent = msg;
    reportError.classList.remove("d-none");
    reportContent.classList.add("d-none");
    reportPlaceholder.classList.add("d-none");
  }

  function clearReportError() {
    reportError.classList.add("d-none");
    reportError.textContent = "";
  }

  function setSelectedFile(file) {
    selectedFile = file || null;
    fileName.textContent = file ? file.name : "No file selected";
    analyzeBtn.disabled = !selectedFile;
  }

  browseBtn.addEventListener("click", () => fileInput.click());

  fileInput.addEventListener("change", (e) => {
    const f = e.target.files && e.target.files[0];
    setSelectedFile(f || null);
  });

  ["dragenter", "dragover"].forEach((ev) => {
    dropZone.addEventListener(ev, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach((ev) => {
    dropZone.addEventListener(ev, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.remove("dragover");
    });
  });

  dropZone.addEventListener("drop", (e) => {
    const f = e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) setSelectedFile(f);
  });

  analyzeBtn.addEventListener("click", async () => {
    if (!selectedFile) return;
    clearReportError();
    setReportLoading(true);
    reportPlaceholder.classList.add("d-none");

    const fd = new FormData();
    fd.append("file", selectedFile);

    try {
      const res = await fetch("/api/analyze-report", {
        method: "POST",
        body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showReportError(data.error || `Request failed (${res.status})`);
        return;
      }

      summaryText.textContent = data.summary || "";
      abnormalitiesList.innerHTML = "";
      const abs = Array.isArray(data.abnormalities) ? data.abnormalities : [];
      if (abs.length) {
        abnormalitiesBlock.classList.remove("d-none");
        abs.forEach((item) => {
          const li = document.createElement("li");
          li.textContent = item;
          abnormalitiesList.appendChild(li);
        });
      } else {
        abnormalitiesBlock.classList.add("d-none");
      }

      testsTableBody.innerHTML = "";
      const tests = Array.isArray(data.tests) ? data.tests : [];
      if (!tests.length) {
        const tr = document.createElement("tr");
        tr.innerHTML =
          '<td colspan="3" class="text-muted small">No structured rows returned—check summary or OCR quality.</td>';
        testsTableBody.appendChild(tr);
      } else {
        tests.forEach((t) => {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td>${escapeHtml(t.test_name || "")}</td>
            <td>${escapeHtml(t.result || "")}</td>
            <td>${escapeHtml(t.reference_range || "")}</td>`;
          testsTableBody.appendChild(tr);
        });
      }

      ocrPreview.textContent = (data.ocr_preview || "").slice(0, 500);
      reportContent.classList.remove("d-none");

      lastReportKey = data.report_key || null;
      lastReportContext = {
        summary: data.summary || "",
        abnormalities: Array.isArray(data.abnormalities) ? data.abnormalities : [],
        tests: Array.isArray(data.tests) ? data.tests : [],
        ocr_preview: (data.ocr_preview || "").slice(0, 8000),
        source: data.source || "",
      };
      persistReportSession();
      syncReportChatHint();
    } catch (err) {
      showReportError(err.message || "Network error");
    } finally {
      setReportLoading(false);
    }
  });

  function syncReportChatHint() {
    if (!chatReportHint) return;
    if (lastReportContext || lastReportKey) {
      chatReportHint.classList.remove("d-none");
      chatReportHint.textContent =
        "For general topics, leave the checkbox off. Check it only when your message is about the report you analyzed.";
    } else {
      chatReportHint.classList.add("d-none");
    }
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function appendBubble(role, content) {
    const wrap = document.createElement("div");
    wrap.className = `chat-bubble ${role === "user" ? "user" : "model"}`;
    const meta = document.createElement("div");
    meta.className = "chat-meta";
    meta.textContent = role === "user" ? "You" : "ClinicaSense";
    const body = document.createElement("div");
    body.className = "bubble-body";
    body.textContent = content;
    wrap.appendChild(meta);
    wrap.appendChild(body);
    chatWindow.appendChild(wrap);
    chatWindow.scrollTop = chatWindow.scrollHeight;
  }

  chatForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = chatInput.value.trim();
    if (!text) return;

    chatError.classList.add("d-none");
    chatError.textContent = "";
    appendBubble("user", text);
    chatInput.value = "";
    chatSendBtn.disabled = true;
    chatLoadingBar.classList.remove("d-none");

    const includeReport = !!(chatAboutReport && chatAboutReport.checked);
    const payload = {
      message: text,
      history: chatHistory,
      include_report_context: includeReport,
    };
    if (includeReport) {
      if (lastReportKey) payload.report_key = lastReportKey;
      if (lastReportContext) payload.report_context = lastReportContext;
    }

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        chatError.textContent = data.error || `Chat failed (${res.status})`;
        chatError.classList.remove("d-none");
        return;
      }
      const reply = data.reply || "";
      chatHistory.push({ role: "user", content: text });
      chatHistory.push({ role: "model", content: reply });
      if (chatHistory.length > 20) chatHistory = chatHistory.slice(-20);
      appendBubble("model", reply);
    } catch (err) {
      chatError.textContent = err.message || "Network error";
      chatError.classList.remove("d-none");
    } finally {
      chatSendBtn.disabled = false;
      chatLoadingBar.classList.add("d-none");
    }
  });
})();
