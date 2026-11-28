(() => {
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");
  const fileName = document.getElementById("file-name");
  const startBtn = document.getElementById("start-btn");
  const aiToggle = document.getElementById("ai");
  const modelField = document.getElementById("model-field");
  const backendField = document.getElementById("backend-field");
  const backendSelect = document.getElementById("metadata-backend");
  const modelSelect = document.getElementById("metadata-model-select");
  const modelHint = document.getElementById("model-hint");
  const thumbnailStyleSelect = document.getElementById("thumbnail-style-intent");
  const aiRuntimeStatus = document.getElementById("ai-runtime-status");
  const aiStartBtn = document.getElementById("ai-start-btn");

  const setupChip = document.getElementById("setup-chip");
  const setupChipDot = document.getElementById("setup-chip-dot");
  const setupChipText = document.getElementById("setup-chip-text");
  const setupBanner = document.getElementById("setup-banner");
  const setupBannerText = document.getElementById("setup-banner-text");
  const setupBannerBtn = document.getElementById("setup-banner-btn");
  const setupBackdrop = document.getElementById("setup-backdrop");
  const setupList = document.getElementById("setup-list");
  const setupSummary = document.getElementById("setup-summary");
  const setupNote = document.getElementById("setup-note");
  const setupProgress = document.getElementById("setup-progress");
  const setupDone = document.getElementById("setup-done");

  let modelsRequestToken = 0;
  let modelsAvailable = false;
  let pendingPull = null;

  // Local caches often hold non-chat models too (Whisper transcription models,
  // embedding/TTS models); never auto-select one of those as the metadata model.
  const NON_CHAT_MODEL_RE = /whisper|parakeet|clap|clip|embed|-vae\b|tts\b/i;
  const PREFERRED_MODEL_RE = /instruct|-it(?:[-_]|$)|chat/i;

  function pickDefaultModel(models) {
    const usable = models.filter((name) => !NON_CHAT_MODEL_RE.test(name));
    const pool = usable.length ? usable : models;
    return pool.find((name) => PREFERRED_MODEL_RE.test(name)) || pool[0];
  }

  async function refreshModels() {
    const backend = backendSelect.value;
    const token = ++modelsRequestToken;
    modelSelect.innerHTML = '<option value="">Loading models…</option>';
    modelHint.textContent = "";
    aiRuntimeStatus.textContent = "";
    aiStartBtn.hidden = true;

    let models = [];
    let error = null;
    let runtime = null;
    try {
      const response = await fetch(`/api/models?${new URLSearchParams({ backend })}`);
      const data = await response.json();
      models = data.models || [];
      error = data.error || null;
      runtime = data.runtime || null;
    } catch (err) {
      error = err.message || String(err);
    }
    if (token !== modelsRequestToken) return; // a newer request superseded this one

    modelSelect.innerHTML = "";
    modelSelect.removeAttribute("title");
    modelsAvailable = models.length > 0;
    if (models.length) {
      for (const name of models) {
        const option = document.createElement("option");
        option.value = name;
        option.textContent = name;
        option.title = name; // full name on hover, since the closed select truncates long ones
        modelSelect.appendChild(option);
      }
      modelSelect.value = pickDefaultModel(models);
      modelSelect.title = modelSelect.value;
      // "Auto" lets the server pick the best installed model for this machine.
      const auto = document.createElement("option");
      auto.value = "auto";
      auto.textContent = "Auto (best for this computer)";
      modelSelect.insertBefore(auto, modelSelect.firstChild);
      modelSelect.value = "auto";
      modelHint.textContent = `${models.length} found`;
      aiRuntimeStatus.textContent = runtime?.message || "AI runtime ready.";
    } else {
      const empty = document.createElement("option");
      empty.value = "";
      empty.textContent =
        backend === "mlx"
          ? "No models cached — will use a heuristic fallback instead"
          : error
            ? "Ollama isn't running — will use a heuristic fallback instead"
            : "No models pulled yet — will use a heuristic fallback instead";
      modelSelect.appendChild(empty);
      modelHint.textContent = error ? "not running, will fall back" : "none found, will fall back";
      aiRuntimeStatus.textContent = runtime?.message || error || "AI runtime is not ready.";
      aiStartBtn.hidden = false;
    }
    refreshSetup(backend, token);
  }

  // --- Setup: one checklist for everything the app needs -----------------
  // Each row is either done, or offers the single action that completes it.
  let setupState = null;
  let setupPoll = null;

  function setupRow({ ok, warn, title, detail, action }) {
    const li = document.createElement("li");
    li.className = `setup-row ${ok ? "is-ok" : warn ? "is-warn" : "is-todo"}`;
    const mark = document.createElement("span");
    mark.className = "setup-mark";
    mark.setAttribute("aria-hidden", "true");
    mark.textContent = ok ? "✓" : warn ? "!" : "•";
    const body = document.createElement("div");
    body.className = "setup-body";
    const h = document.createElement("div");
    h.className = "setup-title";
    h.textContent = title;
    const d = document.createElement("div");
    d.className = "setup-detail";
    d.textContent = detail;
    body.append(h, d);
    li.append(mark, body);
    if (action) li.append(action);
    return li;
  }

  function setupButton(label, onClick, { primary = false, disabled = false } = {}) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = primary ? "primary-btn small" : "ghost-btn small";
    button.textContent = label;
    button.disabled = disabled;
    button.addEventListener("click", onClick);
    return button;
  }

  function renderSetup(data) {
    setupState = data;
    const rec = data.recommendation || {};
    const backend = rec.backend || "ollama";
    const busy = data.pull?.status === "running" || data.install?.status === "running";
    setupList.innerHTML = "";

    setupList.append(setupRow({
      ok: true,
      title: "Transcription",
      detail: `Whisper runs on the ${data.transcription?.label || "CPU"}.`,
    }));
    setupList.append(setupRow({
      ok: data.ffmpeg?.available,
      warn: !data.ffmpeg?.available,
      title: "Video frames (FFmpeg)",
      detail: data.ffmpeg?.available
        ? `Ready (${data.ffmpeg.source === "bundled" ? "bundled with the app" : "installed on this computer"}).`
        : "Not found, so thumbnail frames are skipped. Re-run the launcher to reinstall dependencies.",
    }));

    if (backend === "ollama") {
      let action = null;
      if (!data.ollama_installed) {
        action = data.ollama_auto_install
          ? setupButton("Install Ollama", installOllama, { primary: true, disabled: busy })
          : Object.assign(document.createElement("a"), {
              className: "primary-btn small", href: data.install_hint.url, target: "_blank", rel: "noopener", textContent: "Download Ollama",
            });
      } else if (!data.ollama_running) {
        action = setupButton("Start", async () => { await fetch("/api/ai/start", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ backend: "ollama" }) }); refreshModels(); });
      }
      setupList.append(setupRow({
        ok: data.ollama_installed && data.ollama_running,
        title: "AI runtime (Ollama)",
        detail: !data.ollama_installed
          ? `Free, runs locally. ${data.ollama_auto_install ? "Installs in one click." : data.install_hint.text}`
          : data.ollama_running ? "Installed and running." : "Installed but not running.",
        action,
      }));
    }

    const modelReady = data.recommended_installed;
    setupList.append(setupRow({
      ok: modelReady,
      warn: !modelReady && !!data.auto_model,
      title: `AI model: ${rec.label || "recommended"}`,
      detail: modelReady
        ? `${rec.model} is installed. ${rec.reason}`
        : `${rec.model}, about ${rec.download_gb} GB. ${rec.reason}${data.auto_model ? ` Until it's downloaded, Auto uses ${data.auto_model}.` : ""}`,
      action: modelReady ? null : setupButton(`Download`, () => pullModel(rec.model), {
        primary: true,
        disabled: busy || (backend === "ollama" && !data.ollama_installed),
      }),
    }));

    const aiReady = !!data.auto_model;
    const fullyReady = aiReady && modelReady && data.ffmpeg?.available;
    setupSummary.textContent = fullyReady
      ? "All set. Everything runs on this computer and nothing is uploaded."
      : "Without the AI parts you still get a complete pack: titles, chapters and descriptions come from built-in rules instead.";

    setupChip.classList.toggle("is-ready", aiReady);
    setupChip.classList.toggle("is-todo", !aiReady);
    setupChipText.textContent = aiReady ? `AI ready · ${prettyModel(data.auto_model)}` : "Set up AI";
    const showBanner = !aiReady && aiToggle.checked;
    setupBanner.hidden = !showBanner;
    if (showBanner) setupBannerText.textContent = "Local AI isn't set up yet. You'll still get a complete pack using built-in rules.";

    const job = data.pull?.status === "running" ? data.pull : data.install?.status === "running" ? data.install : null;
    setupProgress.hidden = !job;
    if (job) {
      if (job.percent != null) setupProgress.value = job.percent;
      else setupProgress.removeAttribute("value");
      setupNote.textContent = `${job.message}${job.percent != null ? ` · ${job.percent}%` : ""}`;
      watchSetup();
    } else {
      const failed = [data.pull, data.install].find((j) => j?.status === "error");
      setupNote.textContent = failed ? failed.message : "";
    }
  }

  function prettyModel(name) {
    const tier = /31b/i.test(name) ? "31B" : /26b/i.test(name) ? "26B" : /12b/i.test(name) ? "12B" : /e4b/i.test(name) ? "E4B" : /e2b/i.test(name) ? "E2B" : null;
    if (/gemma[-_]?4/i.test(name) && tier) return `Gemma 4 ${tier}${/mlx/i.test(name) ? " (MLX)" : ""}`;
    return name.split("/").pop();
  }

  async function refreshSetup(backend = backendSelect.value, token = modelsRequestToken) {
    try {
      const response = await fetch(`/api/ai/setup?${new URLSearchParams({ backend })}`);
      const data = await response.json();
      if (token !== modelsRequestToken) return;
      renderSetup(data);
      if (data.auto_model) modelHint.textContent = `Auto = ${data.auto_model}`;
    } catch {
      setupChipText.textContent = "Setup";
    }
  }

  async function postJSON(url, body) {
    const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    return data;
  }

  async function pullModel(model) {
    try {
      await postJSON("/api/ai/pull", { backend: backendSelect.value, model });
    } catch (err) {
      setupNote.textContent = `Download failed to start (${err.message || err}).`;
    }
    refreshSetup();
  }

  async function installOllama() {
    try {
      await postJSON("/api/ai/install");
    } catch (err) {
      setupNote.textContent = `Install failed to start (${err.message || err}).`;
    }
    refreshSetup();
  }

  function watchSetup() {
    if (setupPoll) return;
    setupPoll = setInterval(async () => {
      const [pull, install] = await Promise.all([
        fetch("/api/ai/pull").then((r) => r.json()).catch(() => null),
        fetch("/api/ai/install").then((r) => r.json()).catch(() => null),
      ]);
      if (pull?.status === "running" || install?.status === "running") {
        if (setupState) renderSetup({ ...setupState, pull, install });
        return;
      }
      clearInterval(setupPoll);
      setupPoll = null;
      refreshModels();
    }, 1000);
  }

  function openSetup() {
    setupBackdrop.hidden = false;
    setupDone.focus();
    refreshSetup();
  }
  function closeSetup() {
    setupBackdrop.hidden = true;
    setupChip.focus();
  }
  setupChip.addEventListener("click", openSetup);
  setupBannerBtn.addEventListener("click", openSetup);
  setupDone.addEventListener("click", closeSetup);
  setupBackdrop.addEventListener("click", (event) => { if (event.target === setupBackdrop) closeSetup(); });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape" && !setupBackdrop.hidden) closeSetup(); });

  modelSelect.addEventListener("change", () => {
    modelSelect.title = modelSelect.value;
  });

  aiStartBtn.addEventListener("click", async () => {
    aiStartBtn.disabled = true;
    aiRuntimeStatus.textContent = "Starting AI runtime…";
    try {
      const response = await fetch("/api/ai/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ backend: backendSelect.value, model: modelSelect.value || null }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
      aiRuntimeStatus.textContent = data.message || "AI runtime start requested.";
      await refreshModels();
    } catch (err) {
      aiRuntimeStatus.textContent = `Could not start AI (${err.message || err}).`;
    } finally {
      aiStartBtn.disabled = false;
    }
  });

  const uploadPanel = document.getElementById("upload-panel");
  const sessionsPanel = document.getElementById("sessions-panel");
  const sessionList = document.getElementById("session-list");
  const progressPanel = document.getElementById("progress-panel");
  const resultsPanel = document.getElementById("results-panel");
  const errorPanel = document.getElementById("error-panel");

  const log = document.getElementById("log");
  const progressTitle = document.getElementById("progress-title");
  const resetBtn = document.getElementById("reset-btn");

  const tabsEl = document.getElementById("tabs");
  const tabsSecondaryEl = document.getElementById("tabs-secondary");
  const viewer = document.getElementById("viewer");
  const copyBtn = document.getElementById("copy-btn");
  const downloadBtn = document.getElementById("download-btn");
  const resultsPath = document.getElementById("results-path");
  const tabToolbar = document.querySelector(".tab-toolbar");
  const workflowSteps = document.getElementById("workflow-steps");
  const filesDisclosure = document.getElementById("files-disclosure");
  const packageChecklist = document.getElementById("package-checklist");
  const packagePanelCount = document.getElementById("package-panel-count");
  const reviewPackageBtn = document.getElementById("review-package-btn");
  const openFolderBtn = document.getElementById("open-folder-btn");

  const thumbnailsToggle = document.getElementById("thumbnails");
  const thumbnailStudio = document.getElementById("thumbnail-studio");
  const studioSwitcher = document.getElementById("studio-switcher");
  const studioEditor = document.getElementById("studio-editor");
  const studioProvenance = document.getElementById("studio-provenance");
  const studioDownloadAll = document.getElementById("studio-download-all");
  const studioActivity = document.getElementById("studio-activity");
  const studioActivityText = document.getElementById("studio-activity-text");
  const studioActivityTime = document.getElementById("studio-activity-time");

  const previewEditor = document.getElementById("preview-editor");
  const previewVideo = document.getElementById("preview-video");
  const cueList = document.getElementById("cue-list");
  const saveTranscriptBtn = document.getElementById("save-transcript-btn");
  const applyDictBtn = document.getElementById("apply-dict-btn");
  const editorStatus = document.getElementById("editor-status");
  const dictionaryForm = document.getElementById("dictionary-form");
  const dictWrong = document.getElementById("dict-wrong");
  const dictRight = document.getElementById("dict-right");
  const dictionaryList = document.getElementById("dictionary-list");
  const dictionaryOffer = document.getElementById("dictionary-offer");
  const dictionaryOfferText = document.getElementById("dictionary-offer-text");
  const dictionaryOfferYes = document.getElementById("dictionary-offer-yes");
  const dictionaryOfferNo = document.getElementById("dictionary-offer-no");

  const errorMessage = document.getElementById("error-message");

  let selectedFile = null;
  let currentJobId = null;
  let currentTab = null;

  const PREVIEWABLE = new Set([
    "transcript.txt",
    "captions.srt",
    "captions.vtt",
    "chapters.txt",
    "description.txt",
    "titles.txt",
    "hashtags.txt",
    "tags.txt",
    "youtube_metadata.json",
    "youtube_package.md",
  ]);

  // Shown as their own gallery tab instead of a raw text/JSON preview.
  const HIDDEN_FROM_TABS = new Set([
    "thumbnail_ideas.txt",
    "thumbnail_ideas.json",
    "thumbnail_variants.json",
  ]);
  const THUMBNAILS_TAB = "Thumbnail Studio";

  function showPanel(panel) {
    for (const el of [uploadPanel, progressPanel, resultsPanel, errorPanel]) {
      el.hidden = el !== panel;
    }
    // The session list lives alongside the upload form, not as its own exclusive panel.
    sessionsPanel.hidden = panel !== uploadPanel;
    if (panel === uploadPanel) refreshSessions();
  }

  function resetToUpload() {
    selectedFile = null;
    currentJobId = null;
    previewLoaded = false;
    previewVideo.pause();
    previewVideo.removeAttribute("src");
    previewVideo.querySelectorAll("track").forEach((el) => el.remove());
    previewVideo.load();
    fileName.textContent = "MP4, MOV, MKV, WAV — stays on this machine";
    startBtn.disabled = true;
    log.innerHTML = "";
    showPanel(uploadPanel);
  }

  function activateWorkflowStep(li) {
    const step = li.dataset.step;
    if (step === "review") selectTab(PREVIEW_TAB);
    else if (step === "thumbnail") selectTab(THUMBNAILS_TAB);
    else if (step === "package") {
      setWorkflowStep("package");
      document.getElementById("package-panel")?.scrollIntoView({ behavior: "smooth", block: "start" });
    } else if (step === "export") {
      setWorkflowStep("export");
      filesDisclosure.open = true;
      filesDisclosure.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  if (workflowSteps) {
    workflowSteps.addEventListener("click", (event) => {
      const li = event.target.closest(".workflow-step");
      if (li) activateWorkflowStep(li);
    });
    // These are <li role="button"> elements, not native <button>s, so Enter/Space
    // activation has to be wired up by hand for keyboard users.
    workflowSteps.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const li = event.target.closest(".workflow-step");
      if (!li) return;
      event.preventDefault();
      activateWorkflowStep(li);
    });
  }

  if (reviewPackageBtn) {
    reviewPackageBtn.addEventListener("click", () => {
      filesDisclosure.open = true;
      setWorkflowStep("package");
      filesDisclosure.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }

  if (openFolderBtn) {
    openFolderBtn.addEventListener("click", async () => {
      // Browsers can't reveal a local folder from a web page — the closest useful
      // action here is putting the output path on the clipboard for the user to paste.
      try {
        await navigator.clipboard.writeText(resultsPath.dataset.path || resultsPath.textContent || "");
        openFolderBtn.textContent = "Path copied";
      } catch {
        openFolderBtn.textContent = resultsPath.dataset.path || "Copy failed";
      }
      setTimeout(() => (openFolderBtn.textContent = "Open output folder"), 2000);
    });
  }

  // --- File selection -------------------------------------------------

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      fileInput.click();
    }
  });

  ["dragenter", "dragover"].forEach((eventName) => {
    dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropzone.classList.add("drag-over");
    });
  });

  ["dragleave", "drop"].forEach((eventName) => {
    dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropzone.classList.remove("drag-over");
    });
  });

  dropzone.addEventListener("drop", (event) => {
    const file = event.dataTransfer.files?.[0];
    if (file) selectFile(file);
  });

  fileInput.addEventListener("change", () => {
    const file = fileInput.files?.[0];
    if (file) selectFile(file);
  });

  function selectFile(file) {
    selectedFile = file;
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    fileName.textContent = `${file.name} — ${sizeMb} MB`;
    startBtn.disabled = false;
  }

  function applyAiEnabledState() {
    const enabled = aiToggle.checked;
    for (const field of [modelField, backendField]) field.style.opacity = enabled ? "1" : "0.4";
    modelSelect.disabled = !enabled;
    backendSelect.disabled = !enabled;
    if (!enabled) setupBanner.hidden = true;
    else if (setupState) renderSetup(setupState);
  }

  aiToggle.addEventListener("change", () => {
    applyAiEnabledState();
    if (aiToggle.checked) refreshModels();
  });
  backendSelect.addEventListener("change", refreshModels);
  applyAiEnabledState();
  refreshModels();

  document.getElementById("output-root").addEventListener("change", refreshSessions);
  refreshSessions();

  // --- Job submission ---------------------------------------------------

  startBtn.addEventListener("click", async () => {
    if (!selectedFile) return;
    // Only block if models exist but none is selected (shouldn't normally happen, since one is
    // auto-selected). If no local runtime/model is available at all, let it through — the backend
    // degrades to the same heuristic fallback the CLI uses without Ollama/MLX running.
    if (aiToggle.checked && modelsAvailable && !modelSelect.value) {
      showError(`No model selected for ${backendSelect.value}. Pick a model, or turn off "AI chapters & metadata".`);
      return;
    }

    const form = new FormData();
    form.append("video", selectedFile);
    form.append("output_root", document.getElementById("output-root").value.trim() || "youtube-ready-output");
    form.append("quality", document.getElementById("quality").value);
    form.append("language", document.getElementById("language").value.trim());
    form.append("translate", document.getElementById("translate").checked);
    form.append("ai", aiToggle.checked);
    form.append("metadata_model", modelSelect.value);
    form.append("metadata_backend", backendSelect.value);
    form.append("context", document.getElementById("context").value.trim());
    form.append("thumbnails", false);
    form.append("thumbnail_review", false);
    form.append("thumbnail_style_intent", thumbnailStyleSelect?.value || "balanced");

    log.innerHTML = "";
    progressTitle.textContent = "Uploading video…";
    resetBtn.hidden = true;
    showPanel(progressPanel);

    try {
      const response = await fetch("/api/jobs", { method: "POST", body: form });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `Upload failed (${response.status})`);
      }
      const data = await response.json();
      currentJobId = data.job_id;
      progressTitle.textContent = "Processing your video…";
      listenForProgress(currentJobId);
    } catch (err) {
      showError(err.message || String(err));
    }
  });

  function addLogLine(message) {
    for (const li of log.querySelectorAll("li.current")) li.classList.remove("current");
    const li = document.createElement("li");
    li.className = "current";
    li.textContent = message;
    log.appendChild(li);
    log.scrollTop = log.scrollHeight;
  }

  function listenForProgress(jobId) {
    const source = new EventSource(`/api/jobs/${jobId}/events`);
    source.onmessage = (event) => {
      const payload = JSON.parse(event.data);
      if (payload.type === "progress") {
        addLogLine(payload.message);
      } else if (payload.type === "ai_status") {
        currentAiRuntime = payload.runtime || null;
        addLogLine(payload.runtime?.message || "AI runtime checked.");
      } else if (payload.type === "thumbnail_plan") {
        addLogLine("Thumbnail plan ready. Add supporting assets or continue rendering.");
        isAwaitingRender = true;
        showResults(payload.output_dir, payload.files, payload.thumbnails, payload.thumbnail_variants, payload.ai_runtime);
      } else if (payload.type === "done") {
        source.close();
        isAwaitingRender = false;
        showResults(payload.output_dir, payload.files, payload.thumbnails, payload.thumbnail_variants, payload.ai_runtime);
      } else if (payload.type === "error") {
        source.close();
        showError(payload.message);
      }
    };
    source.onerror = () => {
      source.close();
      fetch(`/api/jobs/${jobId}`)
        .then((r) => r.json())
        .then((data) => {
          if (data.status === "done") {
            isAwaitingRender = false;
            showResults(data.output_dir, data.files, data.thumbnails, data.thumbnail_variants, data.ai_runtime);
          }
          else if (data.status === "error") showError(data.error || "Connection lost.");
          else showError("Lost connection to the server.");
        })
        .catch(() => showError("Lost connection to the server."));
    };
  }

  function showError(message) {
    errorMessage.textContent = message;
    showPanel(errorPanel);
  }

  // --- Previous sessions ----------------------------------------------

  function currentOutputRoot() {
    return document.getElementById("output-root").value.trim() || "youtube-ready-output";
  }

  function formatSessionDate(epochSeconds) {
    try {
      return new Date(epochSeconds * 1000).toLocaleString();
    } catch {
      return "";
    }
  }

  async function refreshSessions() {
    let sessionsData = [];
    try {
      const response = await fetch(`/api/sessions?${new URLSearchParams({ output_root: currentOutputRoot() })}`);
      const data = await response.json();
      sessionsData = data.sessions || [];
    } catch {
      sessionsData = [];
    }

    sessionsPanel.hidden = uploadPanel.hidden || sessionsData.length === 0;
    sessionList.innerHTML = "";
    if (!sessionsData.length) return;

    for (const session of sessionsData) {
      const li = document.createElement("li");
      li.className = "session-row";

      const info = document.createElement("div");
      info.className = "session-info";
      const title = document.createElement("div");
      title.className = "session-title";
      title.textContent = session.title;
      title.title = session.title; // full name on hover/long-press, since the row truncates it
      const meta = document.createElement("div");
      meta.className = "hint";
      meta.textContent = formatSessionDate(session.created);
      info.appendChild(title);
      info.appendChild(meta);

      const actions = document.createElement("div");
      actions.className = "session-actions";

      const reopenBtn = document.createElement("button");
      reopenBtn.className = "ghost-btn small";
      reopenBtn.textContent = "Reopen";
      // Every row repeats "Reopen"/"Delete" — disambiguate for screen reader users
      // tabbing through a list of otherwise-identical button names.
      reopenBtn.setAttribute("aria-label", `Reopen "${session.title}"`);
      reopenBtn.addEventListener("click", () => reopenSession(session.name));

      const deleteBtn = document.createElement("button");
      deleteBtn.className = "ghost-btn small danger";
      deleteBtn.textContent = "Delete";
      deleteBtn.setAttribute("aria-label", `Delete "${session.title}"`);
      deleteBtn.addEventListener("click", () => removeSession(session.name));

      actions.appendChild(reopenBtn);
      actions.appendChild(deleteBtn);

      li.appendChild(info);
      li.appendChild(actions);
      sessionList.appendChild(li);
    }
  }

  async function reopenSession(name) {
    try {
      const response = await fetch(
        `/api/sessions/${encodeURIComponent(name)}/load?${new URLSearchParams({ output_root: currentOutputRoot() })}`,
        { method: "POST" }
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `Could not reopen this session (${response.status})`);
      }
      const data = await response.json();
      currentJobId = data.id;
      isAwaitingRender = data.status === "waiting_for_thumbnail_assets";
      showResults(data.output_dir, data.files, data.thumbnails, data.thumbnail_variants, data.ai_runtime);
    } catch (err) {
      showError(err.message || String(err));
    }
  }

  async function removeSession(name) {
    const confirmed = await openConfirmDialog({
      title: "Delete this session?",
      message: "This deletes the session's publishing pack. This can't be undone.",
      confirmLabel: "Delete",
      danger: true,
    });
    if (!confirmed) return;
    try {
      const response = await fetch(
        `/api/sessions/${encodeURIComponent(name)}?${new URLSearchParams({ output_root: currentOutputRoot() })}`,
        { method: "DELETE" }
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `Could not delete this session (${response.status})`);
      }
      refreshSessions();
    } catch (err) {
      showError(err.message || String(err));
    }
  }

  // --- Results ------------------------------------------------------

  const PREVIEW_TAB = "Preview & edit subtitles";

  let currentThumbnails = null;
  let currentThumbnailVariants = null;
  let currentAiRuntime = null;
  // True only while the backend job is in "waiting_for_thumbnail_assets" (after
  // a "thumbnail_plan" SSE event, a manual "Generate thumbnail plans", or
  // reopening a session whose plans were never rendered) — the only state in
  // which POST /continue is accepted. A missing rendered_filename alone isn't
  // enough: that state is what the server checks.
  let isAwaitingRender = false;
  // Title/overlay text only save on blur or Enter (see buildStudioEditor), so a
  // click on Render/Regenerate/Upload/switch-tab that fires before that blur
  // would otherwise silently discard whatever was just typed. Track the most
  // recent in-flight save here so those actions can flush it first.
  let pendingVariantSavePromise = Promise.resolve();

  async function flushPendingStudioEdits() {
    if (studioEditor && document.activeElement && studioEditor.contains(document.activeElement)) {
      document.activeElement.blur(); // synchronously fires "change" -> saveText() below
    }
    await pendingVariantSavePromise;
  }

  // Friendly labels for the bottom "Publishing package" checklist — keyed by
  // output filename so it reads as a package of deliverables, not a directory listing.
  const PACKAGE_ITEMS = [
    { match: /^titles\.txt$/, label: "Title" },
    { match: /^description\.txt$/, label: "Description" },
    { match: /^chapters\.txt$/, label: "Chapters" },
    { match: /^captions\.(srt|vtt)$/, label: "Captions" },
    { match: /^hashtags\.txt$/, label: "Hashtags" },
    { match: /^tags\.txt$/, label: "Tags" },
    { match: /^transcript\.(txt|json)$/, label: "Transcript" },
  ];

  function setWorkflowStep(step) {
    if (!workflowSteps) return;
    for (const li of workflowSteps.querySelectorAll(".workflow-step")) {
      const isActive = li.dataset.step === step;
      li.classList.toggle("active", isActive);
      // The active step is currently shown by color alone (.active); aria-current
      // gives screen reader / high-contrast users the same signal non-visually.
      if (isActive) li.setAttribute("aria-current", "step");
      else li.removeAttribute("aria-current");
    }
  }

  function renderPackageChecklist(files) {
    if (!packageChecklist) return;
    packageChecklist.innerHTML = "";
    const seen = new Set();
    const items = [];
    for (const { match, label } of PACKAGE_ITEMS) {
      if (seen.has(label)) continue;
      if (files.some((f) => match.test(f))) {
        items.push(label);
        seen.add(label);
      }
    }
    const hasThumbnail = !!(currentThumbnailVariants && currentThumbnailVariants.variants && currentThumbnailVariants.variants.some((v) => v.rendered_filename));
    items.push(hasThumbnail ? "Thumbnail" : null);
    for (const label of items) {
      if (!label) continue;
      const li = document.createElement("li");
      li.className = `package-item ${label === "Thumbnail" && !hasThumbnail ? "pending" : "ready"}`;
      li.textContent = label;
      packageChecklist.appendChild(li);
    }
    if (packagePanelCount) {
      const ready = items.filter(Boolean).length;
      packagePanelCount.textContent = `${ready} asset${ready === 1 ? "" : "s"} ready`;
    }
  }

  // Copy-ready cards for what actually goes into YouTube Studio.
  function chapterTime(seconds) {
    const s = Math.floor(seconds);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = String(s % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
  }

  function packageCard(title, text, { body, wide = false } = {}) {
    const card = document.createElement("section");
    card.className = `package-card${wide ? " wide" : ""}`;
    const head = document.createElement("div");
    head.className = "package-card-head";
    const h = document.createElement("h4");
    h.textContent = title;
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "ghost-btn small";
    copy.textContent = "Copy";
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(text);
        copy.textContent = "Copied";
      } catch {
        copy.textContent = "Copy failed";
      }
      setTimeout(() => { copy.textContent = "Copy"; }, 1500);
    });
    head.append(h, copy);
    card.append(head, body);
    return card;
  }

  async function renderPackageView(files) {
    const view = document.getElementById("package-view");
    if (!view) return;
    view.innerHTML = "";
    if (!currentJobId || !files.includes("youtube_metadata.json")) return;
    let meta;
    try {
      meta = await (await fetch(`/api/jobs/${currentJobId}/files/youtube_metadata.json`)).json();
    } catch {
      return;
    }
    const titles = (meta.titles || []).map((t) => t.title).filter(Boolean);
    if (titles.length) {
      const list = document.createElement("ol");
      list.className = "package-titles";
      for (const t of meta.titles) {
        const li = document.createElement("li");
        const strong = document.createElement("strong");
        strong.textContent = t.title;
        const why = document.createElement("span");
        why.className = "hint";
        why.textContent = t.reason || "";
        li.append(strong, why);
        list.append(li);
      }
      view.append(packageCard("Title ideas", titles[0], { body: list, wide: true }));
    }
    const chapters = (meta.chapters || []).map((c) => `${chapterTime(c.start)} ${c.title}`).join("\n");
    const description = [meta.description || "", (meta.hashtags || []).join(" "), chapters].filter(Boolean).join("\n\n");
    if (meta.description) {
      const p = document.createElement("p");
      p.className = "package-text";
      p.textContent = meta.description;
      view.append(packageCard("Description (with hashtags & chapters)", description, { body: p, wide: true }));
    }
    if (chapters) {
      const pre = document.createElement("pre");
      pre.className = "package-text package-chapters";
      pre.textContent = chapters;
      view.append(packageCard("Chapters", chapters, { body: pre }));
    } else if (meta.chapters_note) {
      const p = document.createElement("p");
      p.className = "hint";
      p.textContent = meta.chapters_note;
      view.append(packageCard("Chapters", "", { body: p }));
    }
    const chips = (items, cls) => {
      const wrap = document.createElement("div");
      wrap.className = "package-chips";
      for (const item of items) {
        const chip = document.createElement("span");
        chip.className = `package-chip ${cls}`;
        chip.textContent = item;
        wrap.append(chip);
      }
      return wrap;
    };
    if ((meta.tags || []).length || (meta.hashtags || []).length) {
      const wrap = document.createElement("div");
      wrap.append(chips(meta.hashtags || [], "hashtag"), chips(meta.tags || [], "tag"));
      view.append(packageCard("Hashtags & tags", (meta.tags || []).join(", "), { body: wrap }));
    }
    const source = document.createElement("p");
    source.className = "hint package-source";
    source.textContent = meta.source === "llm"
      ? `Written by ${meta.model} on this computer.`
      : `Written with built-in rules${meta.fallback_reason ? ` (${meta.fallback_reason})` : ""}.`;
    view.append(source);
  }

  function showResults(outputDir, files, thumbnails, thumbnailVariants, aiRuntime = null) {
    // Show the folder name; the full path is on hover and is what "Open output folder" copies.
    const folderName = String(outputDir).split(/[\\/]/).filter(Boolean).pop() || outputDir;
    resultsPath.textContent = `Saved to ${folderName}`;
    resultsPath.title = outputDir;
    resultsPath.dataset.path = outputDir;
    // The numbered workflow steps already switch between these two views,
    // so the duplicate tab bar stays hidden (selectTab still drives it).
    tabsEl.hidden = true;
    currentThumbnails = thumbnails || null;
    currentThumbnailVariants = thumbnailVariants || null;
    currentAiRuntime = aiRuntime || currentAiRuntime;
    tabsEl.innerHTML = "";
    tabsSecondaryEl.innerHTML = "";
    const visible = files.filter((f) => !HIDDEN_FROM_TABS.has(f));
    const previewable = visible.filter((f) => PREVIEWABLE.has(f));
    const rest = visible.filter((f) => !PREVIEWABLE.has(f));
    // The two workflow-stage tabs (review content, create thumbnail) stay in the
    // primary bar; every raw output file is secondary — tucked behind a disclosure
    // so the main screen reads as a workflow, not a directory listing.
    const primary = [PREVIEW_TAB, THUMBNAILS_TAB];
    const secondary = [...previewable, ...rest];

    primary.forEach((name, index) => {
      const tab = document.createElement("button");
      tab.className = "tab";
      tab.type = "button";
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", "false");
      tab.textContent = name;
      tab.addEventListener("click", () => selectTab(name));
      tabsEl.appendChild(tab);
      if (index === 0) selectTab(name);
    });
    secondary.forEach((name) => {
      const tab = document.createElement("button");
      tab.className = "tab";
      tab.type = "button";
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", "false");
      tab.textContent = name;
      tab.addEventListener("click", () => selectTab(name));
      tabsSecondaryEl.appendChild(tab);
    });

    renderPackageChecklist(visible);
    renderPackageView(visible);
    showPanel(resultsPanel);
  }

  async function selectTab(name) {
    currentTab = name;
    for (const tab of [...tabsEl.querySelectorAll(".tab"), ...tabsSecondaryEl.querySelectorAll(".tab")]) {
      const isActive = tab.textContent === name;
      tab.classList.toggle("active", isActive);
      tab.setAttribute("aria-selected", String(isActive));
    }

    const isPreview = name === PREVIEW_TAB;
    const isThumbnails = name === THUMBNAILS_TAB;
    setWorkflowStep(isThumbnails ? "thumbnail" : "review");
    previewEditor.hidden = !isPreview;
    thumbnailStudio.hidden = !isThumbnails;
    document.body.classList.toggle("studio-open", isThumbnails);
    viewer.hidden = isPreview || isThumbnails;
    tabToolbar.hidden = isPreview || isThumbnails;
    if (isPreview) {
      loadPreviewEditor();
      return;
    }
    if (isThumbnails) {
      renderThumbnailStudio();
      return;
    }

    const url = `/api/jobs/${currentJobId}/files/${encodeURIComponent(name)}`;
    downloadBtn.href = url;
    downloadBtn.setAttribute("download", name);
    viewer.textContent = "Loading…";
    try {
      const response = await fetch(url);
      const text = await response.text();
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}: ${text.slice(0, 200)}`);
      }
      viewer.textContent = text;
    } catch (err) {
      console.error("Preview failed for", name, err);
      viewer.textContent = `Could not load a preview (${err.message || err}) — use Download instead.`;
    }
  }

  // The three options are the same video packaged three ways. The backend's
  // strategy keys (search/browse/outcome) are internal names — creators see
  // what each option is *for*.
  const STRATEGY_INFO = {
    search: { name: "Explain it", purpose: "Says plainly what the video is about. Best for people searching." },
    browse: { name: "Spark curiosity", purpose: "Makes people want to know more. Best for the home feed." },
    outcome: { name: "Show the result", purpose: "Leads with the payoff or the verdict." },
  };
  // Text emphasis uses the existing persisted style values for compatibility.
  const STYLE_INFO = {
    clear: { name: "Subtle", description: "Smaller text for a quieter design." },
    balanced: { name: "Standard", description: "Balanced, readable text." },
    bold: { name: "Bold", description: "Larger text with stronger emphasis." },
  };
  const studioZoomState = {}; // variant_id -> last zoom value, so focal clicks reuse it
  let studioEmptyError = "";

  function strategyInfo(strategy) {
    return STRATEGY_INFO[strategy] || { name: strategy, purpose: "" };
  }

  function thumbUrl(filename, bust) {
    if (!filename) return "";
    const url = `/api/jobs/${currentJobId}/thumbnails/${encodeURIComponent(filename)}`;
    return bust ? `${url}?t=${Date.now()}` : url;
  }

  const ICON_PATHS = {
    close: "M6 6l12 12M18 6L6 18",
    download: "M12 4v11m0 0l-4.5-4.5M12 15l4.5-4.5M5 19.5h14",
    spark: "M12 3v4M12 17v4M3 12h4M17 12h4M6.3 6.3l2.5 2.5M15.2 15.2l2.5 2.5M6.3 17.7l2.5-2.5M15.2 8.8l2.5-2.5",
    // Editor icon set (24px grid, stroked).
    move: "M12 3v18M3 12h18M12 3L9.5 5.5M12 3l2.5 2.5M12 21l-2.5-2.5M12 21l2.5-2.5M3 12l2.5-2.5M3 12l2.5 2.5M21 12l-2.5-2.5M21 12l-2.5 2.5",
    text: "M5 7V4h14v3M12 4v16M9 20h6",
    crop: "M6 2v16h16M2 6h16v16",
    cutout: "M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12",
    shapes: "M4 13h7v7H4zM17.5 3.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7zM13 20l4-7 4 7z",
    remix: "M4 7h3l10 10h3M4 17h3l3-3M14 10l3-3h3M18 4l3 3-3 3M18 14l3 3-3 3",
    hand: "M8 13V5.5a1.5 1.5 0 0 1 3 0V12m0-6.5a1.5 1.5 0 0 1 3 0V12m0-5a1.5 1.5 0 0 1 3 0v8a6 6 0 0 1-6 6h-1a6 6 0 0 1-5-2.7L3.5 15a1.5 1.5 0 0 1 2.5-1.7L8 15",
    eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6z",
    eyeOff: "M3 3l18 18M10.6 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4M6.6 6.6A17 17 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6",
    lock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
    unlock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 7.7-1.5",
    undo: "M9 14L4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3",
    redo: "M15 14l5-5-5-5M20 9H9a5 5 0 0 0 0 10h3",
    back: "M15 18l-6-6 6-6",
    help: "M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20z",
    history: "M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 3",
    compare: "M12 3v18M4 6h5v12H4zM15 6h5v12h-5z",
    trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
    outline: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM12 7.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9z",
    shadow: "M10 4a6 6 0 1 1 0 12 6 6 0 0 1 0-12zM16.5 9.5a6 6 0 0 1-7.5 10",
    glow: "M12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
    plus: "M5 12h14M12 5v14",
    minus: "M5 12h14",
    tilt: "M5 17L19 7M5 7v10h14",
    gradient: "M4 4h16v16H4zM4 9h16M4 14h16",
    image: "M4 5h16v14H4zM8.5 10.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM20 15l-5-5L5 19",
    arrow: "M5 12h14M13 6l6 6-6 6",
    circle: "M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16z",
    square: "M5 5h14v14H5z",
    underline: "M4 18c4-2 12-3 16-4",
    layout: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
    edit: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4",
    close2: "M6 6l12 12M18 6L6 18",
  };

  // Icon-only button with an accessible name and a tooltip that names its shortcut.
  function iconButton(name, label, onClick, shortcut) {
    const button = el("button", "studio-icon-btn");
    button.type = "button";
    button.append(icon(name));
    button.setAttribute("aria-label", label);
    button.title = shortcut ? `${label} (${shortcut})` : label;
    button.addEventListener("click", onClick);
    return button;
  }

  function icon(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.classList.add("icon");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", ICON_PATHS[name]);
    svg.appendChild(path);
    return svg;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function ghostButton(label, onClick, title) {
    const btn = el("button", "ghost-btn small", label);
    btn.type = "button";
    if (title) btn.title = title;
    btn.addEventListener("click", onClick);
    return btn;
  }

  // Which of the 3 options the single big editor is showing; persists across
  // re-renders (every edit re-renders) so saving doesn't snap back to option 1.
  let activeStudioVariantId = null;
  let activeStudioPanel = "picture";
  let studioPanelJobId = null;
  const studioDisclosureState = new Map();
  const studioLayerSelection = new Map();
  const studioCanvasViews = new Map();
  let studioCropMode = false;
  let studioSafeZones = true;
  let studioCompare = false;
  const studioToolbarActions = document.querySelector(".studio-toolbar-actions");
  let studioLastEditPanel = "picture";
  // Where YouTube draws the video-length badge (matches .studio-safe-zone in CSS).
  const SAFE_ZONE = {x: .898, y: .895, width: .09, height: .08};
  let studioShortcutTarget = null;
  function setStudioCropMode(on) {
    studioCropMode = on;
    renderThumbnailStudio();
    document.querySelector(".studio-preview")?.focus({preventScroll: true});
  }

  function rememberStudioDisclosures() {
    studioEditor.querySelectorAll("details").forEach(details => {
      const summary = details.querySelector("summary");
      if (summary) studioDisclosureState.set(`${currentJobId}:${studioEditor.dataset.variantId}:${summary.textContent}`, details.open);
    });
  }

  function restoreStudioDisclosures() {
    studioEditor.querySelectorAll("details").forEach(details => {
      const summary = details.querySelector("summary");
      if (!summary || details.dataset.selectedLayer) return;
      const key = `${currentJobId}:${activeStudioVariantId}:${summary.textContent}`;
      if (studioDisclosureState.has(key)) details.open = studioDisclosureState.get(key);
    });
  }

  function studioDisclosure(title, content, className = "") {
    const details = el("details", `studio-disclosure ${className}`);
    details.appendChild(el("summary", null, title));
    if (content) details.appendChild(content);
    return details;
  }

  function describeProvenance(pkg) {
    if (pkg.fallback_reason) {
      const runtime = currentAiRuntime?.message ? ` (${currentAiRuntime.message})` : "";
      return `Ideas from built-in rules — the local AI model wasn't available${runtime}.`;
    }
    if (pkg.source === "llm" && pkg.model) return `Ideas by ${pkg.model}, running on this computer.`;
    return "Ideas from built-in rules.";
  }

  function renderThumbnailStudio() {
    studioShortcutTarget = null;
    const focusedId = studioEditor.contains(document.activeElement) ? document.activeElement.id : null;
    if (studioPanelJobId === currentJobId) rememberStudioDisclosures();
    if (studioPanelJobId !== currentJobId) { activeStudioPanel = "picture"; studioPanelJobId = currentJobId; }
    studioSwitcher.innerHTML = "";
    studioEditor.innerHTML = "";
    const pkg = currentThumbnailVariants;
    const root = document.getElementById("thumbnail-studio");
    const expand = studioToolbarActions.querySelector("#studio-expand");
    const setExpanded = enabled => {
      root.classList.toggle("studio-expanded", enabled);
      expand.setAttribute("aria-pressed", String(enabled));
      expand.textContent = enabled ? "Close expanded workspace" : "Expand workspace";
    };
    expand.onclick = () => setExpanded(!root.classList.contains("studio-expanded"));
    root.onkeydown = event => {
      if (event.key === "Escape" && root.classList.contains("studio-expanded") && !document.querySelector("dialog[open]")) {
        setExpanded(false);
        expand.focus({preventScroll: true});
      }
    };
    const tools = document.getElementById("studio-tools");
    tools.replaceChildren();
    tools.hidden = !pkg?.variants?.length;
    tools.append(studioToolbarActions);
    if (!pkg || !pkg.variants || !pkg.variants.length) {
      studioProvenance.textContent = "";
      studioDownloadAll.hidden = true;
      studioSwitcher.hidden = true;
      studioEditor.classList.add("is-empty");
      studioEditor.appendChild(buildStudioEmptyState());
      return;
    }
    studioSwitcher.hidden = false;
    studioEditor.classList.remove("is-empty");
    const needsRender = isAwaitingRender && pkg.variants.some((v) => !v.rendered_filename);

    studioProvenance.textContent = describeProvenance(pkg);
    studioProvenance.title = pkg.fallback_reason || "";
    studioDownloadAll.hidden = needsRender || !pkg.variants.some((v) => v.rendered_filename);
    studioDownloadAll.href = `/api/jobs/${currentJobId}/thumbnail-variants/download-all`;
    studioDownloadAll.setAttribute("download", "thumbnails.zip");

    if (!pkg.variants.some((v) => v.variant_id === activeStudioVariantId)) {
      activeStudioVariantId = pkg.variants[0].variant_id;
    }
    studioSwitcher.setAttribute("role", "tablist");
    studioSwitcher.setAttribute("aria-label", "Thumbnail options");
    pkg.variants.forEach((variant, index) => studioSwitcher.appendChild(buildOptionTile(variant, index, pkg.variants)));

    const activeVariant = pkg.variants.find((v) => v.variant_id === activeStudioVariantId);
    tools.appendChild(buildCompositionToolbar(activeVariant, pkg));
    root.classList.add("studio-shell");
    const back = iconButton("back", "Back to the publishing pack", () => selectTab(PREVIEW_TAB));
    back.id = "studio-back";
    back.append(el("span", null, "Pack"));
    tools.prepend(back);
    tools.append(studioSwitcher);
    const compare = ghostButton(studioCompare ? "Back to editor" : "Compare all 3", () => {
      studioCompare = !studioCompare;
      renderThumbnailStudio();
    }, "See the three options side by side at full and feed size");
    compare.id = "studio-compare-toggle";
    compare.setAttribute("aria-pressed", String(studioCompare));
    tools.appendChild(compare);
    // One row: idea actions on the left, workspace/download on the right.
    const history = iconButton("history", "History", event => toggleHistoryPopover(event.currentTarget));
    history.id = "studio-history-btn";
    const help = iconButton("help", "Keyboard shortcuts", () => toggleShortcutSheet(), "?");
    help.id = "studio-help-btn";
    tools.append(el("span", "studio-tools-spacer"), history, help, studioToolbarActions); // moves it to the end
    studioEditor.dataset.variantId = activeVariant.variant_id;
    if (studioCompare) {
      studioEditor.appendChild(buildCompareView(pkg));
      return;
    }
    studioEditor.appendChild(buildStudioEditor(activeVariant, pkg.frames || [], needsRender));
    showFirstRunTip();
    restoreStudioDisclosures();
    if (focusedId) document.getElementById(focusedId)?.focus({ preventScroll: true });
  }

  document.addEventListener("keydown", event => {
    if (thumbnailStudio && !thumbnailStudio.hidden) handleStudioShortcut(event);
  });


  // Automatic checks with a one-click fix each. Client checks cover what can be
  // judged from the layout alone; server design_checks add rendered-text facts.
  function studioScoreChecks(variant) {
    const design = variant.design;
    const text = (variant.overlay_text || "").trim();
    const words = text ? text.split(/\s+/).length : 0;
    const serverIssue = key => (variant.design_checks || []).find(check => check.key === key && check.status === "review");
    const checks = [];
    checks.push(!text
      ? {key: "words", ok: false, label: "No headline", fix: "Add text", action: "add-text"}
      : {key: "words", ok: words <= 4, label: words <= 4 ? `${words} word${words === 1 ? "" : "s"}` : `${words} words — aim for 4 or fewer`,
         fix: "Shorter ideas", action: "shorten"});
    if (text && design) {
      checks.push(serverIssue("legibility")
        ? {key: "size", ok: false, label: "Text may be small in the feed", fix: "Bigger text", action: "bigger"}
        : {key: "size", ok: true, label: "Text size"});
      checks.push(serverIssue("overflow")
        ? {key: "fit", ok: false, label: "Text overflows its box", fix: "Fit text", action: "fit"}
        : {key: "fit", ok: true, label: "Text fits"});
      checks.push(serverIssue("placement")
        ? {key: "placement", ok: false, label: "Text covers the subject", fix: "Auto-place", action: "autoplace"}
        : {key: "placement", ok: true, label: "Subject clear"});
    }
    if (text && variant.title) {
      // Overlay text should add to the title (a number, stake or verdict), not restate it.
      const stop = new Set(["the", "a", "an", "is", "this", "of", "to", "in", "on", "and", "for", "with", "it", "my", "i", "you"]);
      const tokens = value => value.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/).filter(word => word && !stop.has(word));
      const titleWords = new Set(tokens(variant.title));
      const overlayWords = tokens(text);
      const repeated = overlayWords.length && overlayWords.filter(word => titleWords.has(word)).length / overlayWords.length >= .75;
      checks.push(repeated
        ? {key: "fresh", ok: false, label: "Text repeats the title", fix: "Other text", action: "shorten"}
        : {key: "fresh", ok: true, label: "Text adds to the title"});
    }
    if (design) {
      const visible = (design.layers || []).filter(layer => layer.visible && !["arrow", "circle", "box", "underline"].includes(layer.role));
      const area = layer => layer.bounds.width * layer.bounds.height;
      checks.push(visible.length > 2
        ? {key: "focal", ok: false, label: `${visible.length} images compete for attention`, fix: "Keep the 2 biggest", action: "focal",
           targets: visible.sort((a, b) => area(b) - area(a)).slice(2).map(layer => layer.layer_id)}
        : {key: "focal", ok: true, label: "One clear focal point"});
      // Pixel-accurate: the renderer measures what is actually drawn under the
      // duration badge and supplies the move that clears it.
      const timestamp = (variant.design_checks || []).find(check => check.key === "timestamp");
      checks.push(timestamp?.fixes && Object.keys(timestamp.fixes).length
        ? {key: "safe", ok: false, label: "Something sits under the timestamp", fix: "Move clear", action: "safe", fixes: timestamp.fixes}
        : {key: "safe", ok: true, label: "Timestamp corner clear"});
    }
    return checks;
  }

  async function applyScoreFix(variant, check, status) {
    await flushPendingStudioEdits();
    const design = variant.design;
    const key = `${currentJobId}:${variant.variant_id}`;
    if (check.action === "add-text" || check.action === "shorten") {
      studioLayerSelection.set(key, "headline");
      activeStudioPanel = "text";
      if (check.action === "shorten") return suggestOverlayIdeas(variant.variant_id, status);
      renderThumbnailStudio();
      return document.getElementById(`studio-overlay-${variant.variant_id}`)?.focus();
    }
    if (check.action === "bigger") {
      return saveVariantEdit(variant.variant_id, {design: {...design, text_scale: Math.min(1.5, Math.round(((design.text_scale || 1) + .15) * 100) / 100)}}, status);
    }
    if (check.action === "fit") {
      const b = design.text_bounds;
      const width = Math.min(1 - b.x, b.width * 1.2), height = Math.min(1 - b.y, b.height * 1.25);
      const grown = {...b, width, height};
      const unchanged = width === b.width && height === b.height;
      return saveVariantEdit(variant.variant_id, {design: unchanged
        ? {...design, text_scale: Math.max(.6, (design.text_scale || 1) - .1)}
        : {...design, text_bounds: grown}}, status);
    }
    if (check.action === "focal") {
      return saveVariantEdit(variant.variant_id, {design: {...design, layers: design.layers.map(layer =>
        check.targets.includes(layer.layer_id) ? {...layer, visible: false} : layer)}}, status);
    }
    if (check.action === "autoplace") return saveVariantEdit(variant.variant_id, {design: {...design, auto_text_placement: true}}, status);
    if (check.action === "safe") {
      const next = {...design};
      if (check.fixes.headline) Object.assign(next, {text_bounds: check.fixes.headline, auto_text_placement: false});
      next.layers = design.layers.map(layer => check.fixes[layer.layer_id] ? {...layer, bounds: check.fixes[layer.layer_id]} : layer);
      return saveVariantEdit(variant.variant_id, {design: next}, status);
    }
  }

  function buildScoreStrip(variant, status) {
    const checks = studioScoreChecks(variant);
    const strip = el("div", "studio-score");
    strip.setAttribute("aria-label", "Automatic layout checks");
    const failing = checks.filter(check => !check.ok);
    const passing = checks.filter(check => check.ok);
    const item = check => {
      const node = el("span", `studio-score-item ${check.ok ? "ok" : "warn"}`);
      node.dataset.check = check.key;
      node.append(el("span", "studio-score-mark", check.ok ? "✓" : "!"), document.createTextNode(` ${check.label}`));
      if (!check.ok && check.fix) {
        const fix = ghostButton(check.fix, () => applyScoreFix(variant, check, status));
        fix.classList.add("studio-score-fix");
        fix.id = `studio-fix-${check.key}`;
        node.append(fix);
      }
      return node;
    };
    failing.forEach(check => strip.append(item(check)));
    // Passing checks stay out of the way: one summary pill that expands on click.
    const passed = el("details", "studio-score-passed");
    const summary = el("summary", null, failing.length ? `✓ ${passing.length} OK` : `✓ All ${checks.length} layout checks pass`);
    summary.title = "Readability checks only — they cannot predict clicks.";
    passed.append(summary);
    const list = el("div", "studio-score-list");
    passing.forEach(check => list.append(item(check)));
    passed.append(list);
    if (passing.length) strip.append(passed);
    return strip;
  }

  // One-click variations that keep the creator's other choices.
  function buildRemixBar(variant, frames, status) {
    const bar = el("div", "studio-remix");
    bar.append(el("span", "studio-remix-label", "Try"));
    const presets = variant.available_presets || [];
    if (variant.design && presets.length > 1) {
      const next = presets[(presets.indexOf(variant.design.preset) + 1) % presets.length];
      const swap = ghostButton("Swap layout", async () => {
        await flushPendingStudioEdits();
        saveVariantEdit(variant.variant_id, {preset: next}, status);
      }, `Try the ${DESIGN_PRESETS[next] || next} layout with the same picture and text`);
      swap.id = "studio-remix-layout";
      bar.append(swap);
    }
    const usable = frames.filter(frame => !frame.is_duplicate && frame.filename);
    if (usable.length > 1 && variant.frame_timestamp != null) {
      const index = usable.findIndex(frame => frame.filename === variant.frame_filename);
      const next = usable[(index + 1) % usable.length];
      const frame = ghostButton("Another frame", async () => {
        await flushPendingStudioEdits();
        saveVariantEdit(variant.variant_id, {frame_filename: next.filename}, status);
      }, `Use the moment at ${formatDuration(next.timestamp)} for this option only`);
      frame.id = "studio-remix-frame";
      bar.append(frame);
    }
    const options = (variant.overlay_options || []).filter(option => option !== variant.overlay_text);
    const headline = ghostButton("Another headline", async () => {
      await flushPendingStudioEdits();
      if (options.length) saveVariantEdit(variant.variant_id, {overlay_text: options[0]}, status);
      else suggestOverlayIdeas(variant.variant_id, status);
    }, options.length ? `Use “${options[0]}”` : "Ask for new headline ideas");
    headline.id = "studio-remix-headline";
    bar.append(headline);
    bar.append(el("span", "studio-remix-sep", ""), el("span", "studio-remix-label", "Add"));
    for (const [kind, label] of [["arrow", "Arrow"], ["circle", "Circle"], ["box", "Box"], ["underline", "Underline"]]) {
      const button = ghostButton(label, () => studioRequest(variant.variant_id, "elements", {kind}, status),
        `Add a ${kind} in the accent colour as a new layer`);
      button.id = `studio-insert-${kind}`;
      button.disabled = !variant.design || variant.design.layers.length >= 8;
      bar.append(button);
    }
    const groups = [];
    for (const node of [...bar.childNodes]) {
      if (node.classList?.contains("studio-remix-sep")) continue;
      if (node.classList?.contains("studio-remix-label")) groups.push(el("div", "studio-btn-group"));
      groups[groups.length - 1].append(node);
    }
    bar.replaceChildren(...groups);
    return bar;
  }

  function buildCompareView(pkg) {
    const grid = el("div", "studio-compare");
    pkg.variants.forEach((variant, index) => {
      const card = el("article", "studio-compare-card");
      const name = `${index + 1}. ${DESIGN_PRESETS[variant.design?.preset] || variant.design?.concept || variant.strategy}`;
      card.append(el("h3", null, name));
      const src = thumbUrl(variant.rendered_filename, true) || (variant.frame_filename ? thumbUrl(variant.frame_filename, true) : "");
      if (src) {
        const big = el("img", "studio-compare-full");
        big.src = src;
        big.alt = `Option ${name}`;
        const small = el("img", "studio-compare-small");
        small.src = variant.rendered_filename ? thumbUrl(variant.rendered_filename.replace(/\.jpg$/i, "-168.jpg"), true) : src;
        small.onerror = () => { small.onerror = null; small.src = src; };
        small.alt = `Option ${name} at feed size`;
        small.width = 168;
        card.append(big, small);
      } else {
        card.append(el("p", "hint", "Not built yet."));
      }
      if (variant.overlay_text) card.append(el("p", "studio-compare-text", `“${variant.overlay_text}”`));
      const checks = studioScoreChecks(variant);
      card.append(el("p", "hint", `${checks.filter(check => check.ok).length}/${checks.length} checks passed`));
      const edit = ghostButton("Edit this one", () => {
        activeStudioVariantId = variant.variant_id;
        studioCompare = false;
        renderThumbnailStudio();
      });
      edit.id = `studio-compare-edit-${variant.variant_id}`;
      card.append(edit);
      grid.append(card);
    });
    return grid;
  }

  // ---- Tool rail (left): one active tool, like any image editor ----
  let studioHand = false;
  const RAIL_TOOLS = [
    ["move", "move", "Move / select", "V"], ["text", "text", "Text", "T"], ["crop", "crop", "Crop the picture", "C"],
    ["cutout", "cutout", "Cutout", "W"], ["shapes", "shapes", "Shapes", "U"], ["remix", "remix", "Remix", "R"],
    ["hand", "hand", "Hand (pan when zoomed)", "H"],
  ];
  function activeRailTool() {
    if (studioHand) return "hand";
    if (studioCropMode) return "crop";
    if (activeStudioPanel === "cutout") return "cutout";
    if (activeStudioPanel === "text") return "text";
    return "move";
  }
  function useRailTool(tool, variant) {
    const key = `${currentJobId}:${variant.variant_id}`;
    if (tool === "shapes" || tool === "remix") {
      const pop = document.getElementById(`studio-rail-pop-${tool}`);
      const open = pop?.hidden;
      document.querySelectorAll(".studio-rail-pop").forEach(item => { item.hidden = true; });
      if (pop) pop.hidden = !open;
      return;
    }
    studioHand = tool === "hand" ? !studioHand : false;
    if (tool !== "crop" && studioCropMode) studioCropMode = false;
    if (tool === "crop") { setStudioCropMode(!studioCropMode); return; }
    if (tool === "text") { studioLayerSelection.set(key, "headline"); activeStudioPanel = "text"; }
    if (tool === "cutout") activeStudioPanel = "cutout";
    if (tool === "move" && !["picture", "photo", "text", "layers"].includes(activeStudioPanel)) activeStudioPanel = studioLastEditPanel || "picture";
    renderThumbnailStudio();
    if (tool === "text" && !variant.overlay_text) document.getElementById(`studio-overlay-${variant.variant_id}`)?.focus();
  }
  function buildToolRail(variant, frames, status) {
    const rail = el("nav", "studio-rail");
    rail.setAttribute("aria-label", "Tools");
    const active = activeRailTool();
    const remix = buildRemixBar(variant, frames, status);
    const [tryGroup, addGroup] = [...remix.children];
    for (const [tool, iconName, label, shortcut] of RAIL_TOOLS) {
      const wrap = el("div", "studio-rail-item");
      const button = iconButton(iconName, label, () => useRailTool(tool, variant), shortcut);
      button.id = tool === "crop" ? "studio-crop-toggle" : `studio-tool-${tool}`;
      button.setAttribute("aria-pressed", String(active === tool));
      if (tool === "crop" && !variant.frame_filename) button.disabled = true;
      wrap.append(button);
      if (tool === "shapes" || tool === "remix") {
        const pop = el("div", "studio-rail-pop");
        pop.id = `studio-rail-pop-${tool}`;
        pop.hidden = true;
        pop.append(tool === "shapes" ? addGroup : tryGroup);
        wrap.append(pop);
      }
      rail.append(wrap);
    }
    return rail;
  }
  document.addEventListener("click", event => {
    if (!event.target.closest?.(".studio-rail-item, .studio-history-pop")) {
      document.querySelectorAll(".studio-rail-pop, .studio-history-pop").forEach(item => { item.hidden = true; });
    }
  });

  // Hand tool: drag the canvas around when zoomed in.
  document.addEventListener("pointerdown", event => {
    const surface = event.target.closest?.(".studio-canvas-surface");
    if (!studioHand || !surface) return;
    event.preventDefault();
    event.stopPropagation();
    const start = {x: event.clientX, y: event.clientY, left: surface.scrollLeft, top: surface.scrollTop};
    const move = moveEvent => {
      surface.scrollLeft = start.left - (moveEvent.clientX - start.x);
      surface.scrollTop = start.top - (moveEvent.clientY - start.y);
    };
    const up = () => { document.removeEventListener("pointermove", move); document.removeEventListener("pointerup", up); };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
  }, true);
  document.addEventListener("click", event => {
    if (studioHand && event.target.closest?.(".studio-canvas-surface")) { event.stopPropagation(); event.preventDefault(); }
  }, true);

  function handleStudioShortcut(event) {
    const target = studioShortcutTarget;
    if (!target || document.querySelector("dialog[open]")) return false;
    const typing = event.target.closest?.("input, textarea, select, [contenteditable=true]");
    const mod = event.metaKey || event.ctrlKey;
    const key = event.key.toLowerCase();
    const run = action => { event.preventDefault(); event.stopPropagation(); action(); return true; };
    if (mod && key === "z" && !typing) return run(() => stepHistory(target.variantId, event.shiftKey ? "redo" : "undo"));
    if (mod && key === "y" && !typing) return run(() => stepHistory(target.variantId, "redo"));
    if (typing || mod || event.altKey) return false;
    if (event.key === "?") return run(() => toggleShortcutSheet());
    const railKey = {v: "move", t: "text", c: "crop", w: "cutout", u: "shapes", r: "remix", h: "hand"}[event.key.toLowerCase()];
    const railVariant = currentThumbnailVariants?.variants.find(item => item.variant_id === target.variantId);
    if (railKey && railVariant && !event.shiftKey) return run(() => useRailTool(railKey, railVariant));
    if (event.key === "\\" && !event.repeat) return run(() => showOriginal(true));
    if (event.key === "Escape" && document.querySelector(".studio-shortcuts:not([hidden])")) return run(() => toggleShortcutSheet(false));
    if (event.key === "Escape" && studioCropMode) return run(() => setStudioCropMode(false));
    if (event.key === "Escape" && target.hasSelection()) return run(target.deselect);
    if ((event.key === "Delete" || event.key === "Backspace") && target.hide) return run(target.hide);
    if (event.key === "Enter" && target.editText && !event.target.closest?.("button, a")) return run(target.editText);
    if (event.key === "]" && target.reorder) return run(() => target.reorder(1));
    if (event.key === "[" && target.reorder) return run(() => target.reorder(-1));
    const direction = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
    if (direction && target.nudge && !event.target.closest?.(".studio-transform-box, .studio-preview.is-cropping, [role=tab]")) {
      const step = event.shiftKey ? .05 : .01;
      return run(() => target.nudge(direction[0] * step, direction[1] * step));
    }
    return false;
  }

  function buildStudioEmptyState() {
    const wrap = el("div", "studio-empty");
    wrap.appendChild(el("h3", null, "Create thumbnail ideas"));
    wrap.appendChild(
      el(
        "p",
        null,
        "Finds strong moments, plans three different pictures for one title, and lets you compose the result using real photos and product images."
      )
    );
    wrap.appendChild(el("p", "hint", "Uses ffmpeg and your local AI model, so it can take a few minutes. Progress shows here."));
    const btn = el("button", "primary-btn studio-empty-cta", "Create 3 thumbnail ideas");
    btn.type = "button";
    btn.id = "studio-generate-thumbnails";
    btn.addEventListener("click", generateThumbnailPlans);
    wrap.appendChild(btn);
    if (studioEmptyError) {
      const error = el("p", "studio-error", studioEmptyError);
      error.setAttribute("role", "alert");
      wrap.appendChild(error);
    }
    return wrap;
  }

  function buildOptionTile(variant, index, all) {
    const info = strategyInfo(variant.strategy);
    const isActive = variant.variant_id === activeStudioVariantId;
    const tile = el("button", "studio-option");
    tile.type = "button";
    tile.id = `studio-option-${variant.variant_id}`;
    tile.classList.toggle("active", isActive);
    tile.setAttribute("role", "tab");
    tile.setAttribute("aria-selected", String(isActive));
    tile.tabIndex = isActive ? 0 : -1;

    const media = el("span", "studio-option-media");
    const src = variant.rendered_filename
      ? thumbUrl(variant.rendered_filename, true)
      : variant.frame_filename
        ? thumbUrl(variant.frame_filename)
        : "";
    if (src) {
      const img = document.createElement("img");
      img.src = src;
      img.alt = "";
      media.appendChild(img);
    }
    tile.appendChild(media);

    const body = el("span", "studio-option-body");
    body.appendChild(el("span", "studio-option-name", `${index + 1}. ${DESIGN_PRESETS[variant.design?.preset] || variant.design?.concept || info.name}`));
    tile.title = `${index + 1}. ${DESIGN_PRESETS[variant.design?.preset] || variant.design?.concept || info.name}`;
    body.appendChild(el("span", "studio-option-purpose", isActive ? "Selected · edit below" : "Select to edit"));
    tile.title = variant.design?.hypothesis || info.purpose;
    tile.appendChild(body);

    if (variant.warnings && variant.warnings.length) {
      const count = variant.warnings.length;
      tile.appendChild(el("span", "studio-option-flag", `${count} ${count === 1 ? "thing" : "things"} to check`));
    }

    tile.addEventListener("click", async () => {
      await flushPendingStudioEdits();
      activeStudioVariantId = variant.variant_id;
      renderThumbnailStudio();
      document.getElementById(`studio-option-${variant.variant_id}`)?.focus();
    });
    // Standard tablist keyboard model: arrows move between options.
    tile.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      event.preventDefault();
      const step = event.key === "ArrowRight" ? 1 : -1;
      const next = all[(index + step + all.length) % all.length];
      document.getElementById(`studio-option-${next.variant_id}`)?.click();
    });
    return tile;
  }

  // A quality signal is "good" when it clears the readiness bar; anything else
  // (fair/poor/unknown) is flagged so the user knows where to look.
  function isSignalGood(value) {
    return value === "good" || value === "excellent" || value === "high";
  }

  function buildRecommendationChecklist(variant) {
    const assessment = variant.assessment || {};
    const values = [
      ["A person is clearly visible", assessment.person_visibility],
      ["The product is visible", assessment.product_visibility],
      ["The picture is sharp and well lit", assessment.frame_quality],
      ["The main subject is big and clear", assessment.subject_clarity],
      ["There's room for text", assessment.text_readability_potential],
    ].filter(([, value]) => value);
    if (!values.length) return null;
    const list = el("ul", "recommendation-checklist");
    for (const [label, value] of values) {
      const good = isSignalGood(value);
      const li = el("li", good ? "good" : "warn");
      li.appendChild(el("span", "check-mark", good ? "Yes" : "Weak"));
      li.appendChild(document.createTextNode(` ${label}`));
      list.appendChild(li);
    }
    return list;
  }

  function buildCanvasLayers(variant, visual, inspector, status) {
    const design = variant.design;
    if (!design) return;
    const key = `${currentJobId}:${variant.variant_id}`;
    const layers = design.layers || [];
    const toolbar = el("div", "studio-canvas-layers");
    toolbar.append(el("strong", null, "Layers"));
    const list = el("ul", "studio-layer-list");
    list.setAttribute("aria-label", "Layers, top to bottom");
    toolbar.append(list);
    const selectLayer = async (id, panel, focusLayer = false) => {
      await flushPendingStudioEdits();
      studioLayerSelection.set(key, id);
      activeStudioPanel = panel;
      renderThumbnailStudio();
      if (focusLayer) document.getElementById("studio-layer-select-" + id)?.focus({preventScroll: true});
    };
    const saveLayers = next => saveVariantEdit(variant.variant_id, {design: {...variant.design, layers: next}}, status);
    const layerName = layer => layer.name || (layer.role === "scene" ? "Photo" : layer.role.charAt(0).toUpperCase() + layer.role.slice(1));
    const layerThumb = (id, imageLayer) => {
      const thumb = el("span", "studio-layer-thumb");
      const source = imageLayer ? (imageLayer.source_key === "frame" ? variant.frame_filename : `assets/${imageLayer.source_key}`)
        : id === "background" ? variant.frame_filename : null;
      if (source) {
        const image = el("img");
        image.src = thumbUrl(source);
        image.alt = "";
        image.loading = "lazy";
        thumb.append(image);
      } else {
        thumb.append(icon(id === "headline" ? "text" : "image"));
      }
      return thumb;
    };
    let dragged = null;
    const select = (id, label, panel, imageLayer) => {
      const row = el("li", "studio-layer-row");
      const selected = studioLayerSelection.get(key) === id;
      row.classList.toggle("selected", selected);
      const button = el("button", "studio-layer-name");
      button.type = "button";
      button.id = `studio-layer-select-${id}`;
      button.setAttribute("aria-pressed", String(selected));
      button.append(layerThumb(id, imageLayer), el("span", "studio-layer-label", label));
      button.addEventListener("click", () => selectLayer(id, panel, true));
      row.append(button);
      if (imageLayer) {
        row.classList.toggle("is-hidden", !imageLayer.visible);
        row.classList.toggle("is-locked", !!imageLayer.locked);
        // Effect badges, like layer-style icons in an image editor.
        const badges = el("span", "studio-layer-badges");
        for (const [flag, name] of [["cutout", "cutout"], ["outline", "outline"], ["shadow", "shadow"], ["glow", "glow"]]) {
          if (imageLayer[flag]) { const badge = icon(name); badge.setAttribute("aria-label", flag); badges.append(badge); }
        }
        row.append(badges);
        // Double-click the name to rename the layer.
        button.addEventListener("dblclick", event => {
          event.preventDefault();
          const input = el("input", "studio-layer-rename");
          input.value = imageLayer.name || label;
          input.maxLength = 40;
          input.setAttribute("aria-label", "Layer name");
          button.querySelector(".studio-layer-label").replaceWith(input);
          input.focus();
          input.select?.();
          let done = false;
          const finish = save => {
            if (done) return;
            done = true;
            const value = input.value.trim();
            if (save && value !== (imageLayer.name || label)) {
              saveLayers(variant.design.layers.map(item => item.layer_id === id ? {...item, name: value} : item));
            } else renderThumbnailStudio();
          };
          input.addEventListener("keydown", keyEvent => {
            keyEvent.stopPropagation();
            if (keyEvent.key === "Enter") finish(true);
            if (keyEvent.key === "Escape") finish(false);
          });
          input.addEventListener("blur", () => finish(true));
          input.addEventListener("click", clickEvent => clickEvent.stopPropagation());
        });
        const eye = iconButton(imageLayer.visible ? "eye" : "eyeOff", `${imageLayer.visible ? "Hide" : "Show"} ${label}`,
          () => saveLayers(variant.design.layers.map(item => item.layer_id === id ? {...item, visible: !item.visible} : item)), "Delete hides");
        const lock = iconButton(imageLayer.locked ? "lock" : "unlock", `${imageLayer.locked ? "Unlock" : "Lock"} ${label}`,
          () => saveLayers(variant.design.layers.map(item => item.layer_id === id ? {...item, locked: !item.locked} : item)));
        eye.classList.add("studio-layer-tool");
        lock.classList.add("studio-layer-tool");
        lock.classList.toggle("on", !!imageLayer.locked);
        row.append(eye, lock);
        // Drag to reorder (the list is top-to-bottom; layers are back-to-front).
        row.draggable = true;
        row.addEventListener("dragstart", event => { dragged = id; event.dataTransfer?.setData("text/plain", id); row.classList.add("dragging"); });
        row.addEventListener("dragend", () => { dragged = null; row.classList.remove("dragging"); });
        row.addEventListener("dragover", event => { if (dragged && dragged !== id) { event.preventDefault(); row.classList.add("drop-target"); } });
        row.addEventListener("dragleave", () => row.classList.remove("drop-target"));
        row.addEventListener("drop", event => {
          event.preventDefault();
          row.classList.remove("drop-target");
          if (!dragged || dragged === id) return;
          const next = variant.design.layers.filter(item => item.layer_id !== dragged);
          const moving = variant.design.layers.find(item => item.layer_id === dragged);
          next.splice(next.findIndex(item => item.layer_id === id) + 1, 0, moving);  // dropped above `id` in the list
          saveLayers(next);
        });
      }
      list.append(row);
    };
    select("headline", variant.overlay_text ? "Headline" : "Add headline", "text");
    for (const layer of [...layers].reverse()) {
      select(layer.layer_id, layerName(layer), "layers", layer);
    }
    select("background", "Background", "picture");
    select("photo", "Picture & nearby frames…", "photo");
    list.lastElementChild.classList.add("studio-layer-action");
    inspector.append(toolbar);
    const savedSelection = studioLayerSelection.get(key);
    const selection = ["headline", "background", "photo"].includes(savedSelection)
      || layers.some(item => item.layer_id === savedSelection) ? savedSelection : null;
    if (!selection) studioLayerSelection.delete(key);
    const isText = selection === "headline";
    const layer = layers.find(item => item.layer_id === selection && item.visible);
    const bounds = isText ? (variant.overlay_text ? design.text_bounds : null) : layer?.bounds;
    const canvas = visual.querySelector(".studio-preview");
    if (canvas) {
      const contains = (rect, x, y) => rect && x >= rect.x && x <= rect.x + rect.width
        && y >= rect.y && y <= rect.y + rect.height;
      canvas.addEventListener("click", event => {
        if (studioCropMode || event.target.closest(".studio-transform-box")) return;
        const rect = canvas.getBoundingClientRect();
        const x = (event.clientX - rect.left) / rect.width;
        const y = (event.clientY - rect.top) / rect.height;
        if (variant.overlay_text && contains(variant.design.text_bounds, x, y)) {
          event.stopImmediatePropagation();
          selectLayer("headline", "text");
          return;
        }
        const hit = [...variant.design.layers].reverse().find(item => item.visible && !item.locked && contains(item.bounds, x, y));
        if (hit) {
          event.stopImmediatePropagation();
          selectLayer(hit.layer_id, "layers");
          return;
        }
        if (!studioCropMode && studioLayerSelection.has(key)) {
          event.stopImmediatePropagation();
          studioLayerSelection.delete(key);
          renderThumbnailStudio();
        }
      }, true);
      canvas.addEventListener("dblclick", event => {
        if (!canvas.dataset.canCrop) return;
        event.preventDefault();
        setStudioCropMode(true);
      });
    }
    if (canvas && studioSafeZones) {
      const zone = el("div", "studio-safe-zone");
      zone.setAttribute("aria-hidden", "true");
      zone.append(el("span", null, "12:34"));
      canvas.append(zone);
    }
    studioShortcutTarget = {
      variantId: variant.variant_id,
      deselect: () => { studioLayerSelection.delete(key); renderThumbnailStudio(); },
      hasSelection: () => !!selection,
      hide: layer ? () => saveLayers(variant.design.layers.map(item => item.layer_id === layer.layer_id ? {...item, visible: false} : item)) : null,
      reorder: layer ? delta => {
        const current = variant.design.layers;
        const index = current.findIndex(item => item.layer_id === layer.layer_id);
        if (index < 0 || index + delta < 0 || index + delta >= current.length) return;
        const next = [...current];
        const [moving] = next.splice(index, 1);
        next.splice(index + delta, 0, moving);
        return saveLayers(next);
      } : null,
      nudge: null,
    };
    if (!bounds || !canvas || layer?.locked) return;
    const box = el("div", "studio-transform-box");
    box.classList.toggle("is-text", isText);
    const move = el("button", "studio-transform-move", "Move");
    const resize = el("button", "studio-transform-resize studio-handle", "");
    move.type = resize.type = "button";
    move.setAttribute("aria-label", "Move selected layer (arrow keys)");
    resize.setAttribute("aria-label", "Resize selected layer (arrow keys)");
    resize.dataset.dir = "se";
    box.append(move, resize);
    for (const dir of ["n", "s", "e", "w", "ne", "nw", "sw"]) {
      const handle = el("span", "studio-handle");
      handle.dataset.dir = dir;
      handle.setAttribute("aria-hidden", "true");
      box.append(handle);
    }
    // Rotation handle: drag around the box centre. Image layers turn up to ±45°,
    // the headline (a tilt) up to ±15°.
    const rotateHandle = el("span", "studio-rotate-handle");
    rotateHandle.setAttribute("aria-hidden", "true");
    rotateHandle.title = "Drag to rotate (Shift snaps to 5°)";
    box.append(rotateHandle);
    const rotationLimit = isText ? 15 : 45;
    const currentRotation = () => isText ? (variant.design.text_rotation || 0)
      : (variant.design.layers.find(item => item.layer_id === selection)?.rotation || 0);
    const showRotation = degrees => { box.style.transform = degrees ? `rotate(${-degrees}deg)` : ""; };
    showRotation(currentRotation());
    let spin;
    rotateHandle.addEventListener("pointerdown", event => {
      event.stopPropagation();
      event.preventDefault();
      const rect = box.getBoundingClientRect();
      spin = {cx: rect.left + rect.width / 2, cy: rect.top + rect.height / 2, value: currentRotation()};
      rotateHandle.setPointerCapture?.(event.pointerId);
    });
    rotateHandle.addEventListener("pointermove", event => {
      if (!spin) return;
      let degrees = -(Math.atan2(event.clientY - spin.cy, event.clientX - spin.cx) * 180 / Math.PI + 90);
      if (degrees < -180) degrees += 360;
      degrees = Math.max(-rotationLimit, Math.min(rotationLimit, Math.round(degrees / (event.shiftKey ? 5 : 1)) * (event.shiftKey ? 5 : 1)));
      spin.value = degrees;
      showRotation(degrees);
    });
    rotateHandle.addEventListener("pointerup", () => {
      if (!spin) return;
      const degrees = spin.value;
      spin = undefined;
      if (degrees === currentRotation()) return;
      saveVariantEdit(variant.variant_id, {design: isText ? {...variant.design, text_rotation: degrees}
        : {...variant.design, layers: variant.design.layers.map(item => item.layer_id === selection ? {...item, rotation: degrees} : item)}}, status);
    });
    const guides = el("div", "studio-guides");
    guides.setAttribute("aria-hidden", "true");
    canvas.append(guides);
    canvas.setAttribute("role", "group");
    canvas.setAttribute("aria-label", "Thumbnail canvas with selected layer");
    canvas.append(box);
    const live = el("canvas", "studio-live-composite");
    live.width = 1280;
    live.height = 720;
    live.hidden = true;
    live.setAttribute("aria-hidden", "true");
    canvas.prepend(live);
    let plates, atlas, loadedFrom;
    async function loadPlates() {
      const filename = variant.rendered_filename;
      if (!filename || filename === loadedFrom) return;
      const suffix = extension => thumbUrl(filename.replace(/\.jpg$/i, extension), true);
      try {
        const response = await fetch(suffix(".layers.json"));
        if (!response.ok) return;
        const order = await response.json();
        const image = new Image();
        image.src = suffix(".layers.png");
        await image.decode();
        plates = order;
        atlas = image;
        loadedFrom = filename;
        live.hidden = true; // the fresh server render is now current
      } catch {
        // Older previews gain editable artwork on their next render.
      }
    }
    function drawTransform(start, rect) {
      if (!atlas || !plates.includes(selection)) return;
      const context = live.getContext("2d");
      context.clearRect(0, 0, 1280, 720);
      plates.forEach((key, index) => {
        context.save();
        if (key === selection) {
          context.translate(rect.x * 1280, rect.y * 720);
          context.scale(rect.width / start.width, rect.height / start.height);
          context.translate(-start.x * 1280, -start.y * 720);
        }
        context.drawImage(atlas, 0, index * 720, 1280, 720, 0, 0, 1280, 720);
        context.restore();
      });
      live.hidden = false;
    }
    canvas.addEventListener("studio-preview-updated", () => {
      loadedFrom = undefined;
      loadPlates();
    });
    loadPlates();
    canvas.addEventListener("studio-preview-updated", () => paint(currentBounds()));
    // Floating toolbar above the selection: the few actions you reach for most.
    const float = el("div", "studio-float");
    float.setAttribute("role", "toolbar");
    float.setAttribute("aria-label", isText ? "Headline quick actions" : "Layer quick actions");
    const designSave = changes => saveVariantEdit(variant.variant_id, {design: {...variant.design, ...changes}}, status);
    const layerSave = changes => saveLayers(variant.design.layers.map(item => item.layer_id === selection ? {...item, ...changes} : item));
    const toggleButton = (iconName, label, on, change, id) => {
      const button = iconButton(iconName, label, change);
      button.id = id;
      button.setAttribute("aria-pressed", String(!!on));
      return button;
    };
    if (isText) {
      const d = variant.design;
      float.append(
        iconButton("edit", "Edit text", () => openInlineText(), "Enter"),
        iconButton("minus", "Smaller text", () => designSave({text_scale: Math.max(.6, Math.round(((d.text_scale || 1) - .1) * 100) / 100)})),
        iconButton("plus", "Bigger text", () => designSave({text_scale: Math.min(1.5, Math.round(((d.text_scale || 1) + .1) * 100) / 100)})),
        toggleButton("gradient", "Gradient on highlighted words", d.text_gradient, () => designSave({text_gradient: !d.text_gradient}), "studio-float-gradient"),
        toggleButton("shadow", "Drop shadow", d.text_shadow, () => designSave({text_shadow: !d.text_shadow}), "studio-float-text-shadow"),
        toggleButton("square", "Colour blocks", d.text_style === "banner", () => designSave({text_style: d.text_style === "banner" ? "outline" : "banner"}), "studio-float-banner"),
        toggleButton("tilt", "Tilt", !!d.text_rotation, () => designSave({text_rotation: d.text_rotation ? 0 : -4}), "studio-float-tilt"));
    } else if (layer) {
      float.append(
        iconButton("cutout", layer.cutout ? "Cutout tools" : "Cut out this layer", () => {
          activeStudioPanel = "cutout";
          renderThumbnailStudio();
        }, "W"),
        toggleButton("outline", "Outline", layer.outline, () => layerSave({outline: !layer.outline}), "studio-float-outline"),
        toggleButton("shadow", "Shadow", layer.shadow, () => layerSave({shadow: !layer.shadow}), "studio-float-shadow"),
        toggleButton("glow", "Glow", layer.glow, () => layerSave({glow: !layer.glow}), "studio-float-glow"),
        iconButton("lock", "Lock layer", () => layerSave({locked: true})),
        iconButton("eyeOff", "Hide layer", () => layerSave({visible: false}), "Delete"));
    }
    if (float.childElementCount) canvas.append(float);
    const paint = rect => {
      Object.assign(box.style, {left: `${rect.x * 100}%`, top: `${rect.y * 100}%`,
        width: `${rect.width * 100}%`, height: `${rect.height * 100}%`});
      // Sit above the selection, or below it when it touches the top edge.
      const below = rect.y < .14;
      Object.assign(float.style, {left: `${Math.min(rect.x, .62) * 100}%`,
        top: below ? `${(rect.y + rect.height) * 100}%` : `${rect.y * 100}%`});
      float.classList.toggle("below", below);
    };
    paint(bounds);
    const commit = async rect => {
      const updated = isText ? {...variant.design, text_bounds: rect, auto_text_placement: false}
        : {...variant.design, layers: variant.design.layers.map(item => item.layer_id === selection ? {...item, bounds: rect, backdrop_bounds: item.backdrop_bounds || (item.cutout ? item.bounds : null)} : item)};
      // Keep the locally composited frame on screen until the new render arrives,
      // so the layer never snaps back to its old position mid-save.
      await saveVariantEdit(variant.variant_id, {design: updated}, status);
    };
    let nudgeTimer, nudgeRect;
    const commitSoon = rect => {
      nudgeRect = rect;
      clearTimeout(nudgeTimer);
      nudgeTimer = setTimeout(() => commit(nudgeRect), 350);
    };
    const savedBounds = () => isText ? variant.design.text_bounds
      : variant.design.layers.find(item => item.layer_id === selection).bounds;
    const currentBounds = () => nudgeRect || savedBounds();
    const nudge = (dx, dy, resizing = false) => {
      const rect = transform(currentBounds(), dx, dy, resizing);
      drawTransform(savedBounds(), rect);
      paint(rect);
      syncTextFields(rect);
      commitSoon(rect);
    };
    studioShortcutTarget.nudge = nudge;
    const syncTextFields = rect => {
      if (!isText) return;
      for (const input of studioEditor.querySelectorAll("[data-text-bound]")) {
        input.value = String(Math.round(rect[input.dataset.textBound] * 1000) / 10);
      }
      const auto = studioEditor.querySelector("[data-text-auto-placement]");
      if (auto) auto.checked = false;
    };
    if (isText) {
      canvas.addEventListener("studio-text-position", event => {
        const {rect, save} = event.detail;
        drawTransform(currentBounds(), rect);
        paint(rect);
        if (save) commit(rect);
      });
    }

    const MIN_SIZE = .02;
    const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
    // dir: "move" or any of n/s/e/w/ne/nw/se/sw. Shift keeps the aspect ratio on
    // corners, Alt resizes from the centre — the conventions of every canvas editor.
    const transform = (start, dx, dy, dir = "move", {aspect = false, center = false} = {}) => {
      if (dir === true) dir = "se";
      if (dir === false) dir = "move";
      if (dir === "move") {
        return {...start, x: clamp(start.x + dx, 0, 1 - start.width), y: clamp(start.y + dy, 0, 1 - start.height)};
      }
      let l = start.x, t = start.y, r = start.x + start.width, b = start.y + start.height;
      if (dir.includes("e")) { r += dx; if (center) l -= dx; }
      if (dir.includes("w")) { l += dx; if (center) r -= dx; }
      if (dir.includes("s")) { b += dy; if (center) t -= dy; }
      if (dir.includes("n")) { t += dy; if (center) b -= dy; }
      if (aspect && dir.length === 2) {
        const ratio = start.width / start.height;
        let w = r - l, h = b - t;
        if (Math.abs(w / start.width) > Math.abs(h / start.height)) h = w / ratio; else w = h * ratio;
        if (center) {
          const cx = start.x + start.width / 2, cy = start.y + start.height / 2;
          l = cx - w / 2; r = cx + w / 2; t = cy - h / 2; b = cy + h / 2;
        } else {
          if (dir.includes("w")) l = r - w; else r = l + w;
          if (dir.includes("n")) t = b - h; else b = t + h;
        }
      }
      l = clamp(l, 0, 1); r = clamp(r, 0, 1); t = clamp(t, 0, 1); b = clamp(b, 0, 1);
      if (r - l < MIN_SIZE) { if (dir.includes("w")) l = r - MIN_SIZE; else r = l + MIN_SIZE; }
      if (b - t < MIN_SIZE) { if (dir.includes("n")) t = b - MIN_SIZE; else b = t + MIN_SIZE; }
      return {x: clamp(l, 0, 1 - MIN_SIZE), y: clamp(t, 0, 1 - MIN_SIZE), width: r - l, height: b - t};
    };

    // Snapping: canvas edges/centre and the edges/centres of every other element.
    const SNAP = .012;
    const snapTargets = () => {
      const xs = [0, .5, 1], ys = [0, .5, 1];
      const others = variant.design.layers.filter(item => item.visible && item.layer_id !== selection).map(item => item.bounds);
      if (!isText && variant.overlay_text && variant.design.text_bounds) others.push(variant.design.text_bounds);
      for (const o of others) {
        xs.push(o.x, o.x + o.width / 2, o.x + o.width);
        ys.push(o.y, o.y + o.height / 2, o.y + o.height);
      }
      return {xs, ys};
    };
    const nearest = (values, targets) => {
      let best = null;
      for (const value of values) {
        for (const target of targets) {
          const delta = target - value;
          if (Math.abs(delta) <= SNAP && (!best || Math.abs(delta) < Math.abs(best.delta))) best = {delta, target};
        }
      }
      return best;
    };
    const snap = (rect, dir) => {
      const {xs, ys} = snapTargets();
      const lines = {x: [], y: []};
      const out = {...rect};
      if (dir === "move") {
        const bx = nearest([out.x, out.x + out.width / 2, out.x + out.width], xs);
        if (bx) { out.x = clamp(out.x + bx.delta, 0, 1 - out.width); lines.x.push(bx.target); }
        const by = nearest([out.y, out.y + out.height / 2, out.y + out.height], ys);
        if (by) { out.y = clamp(out.y + by.delta, 0, 1 - out.height); lines.y.push(by.target); }
      } else {
        if (dir.includes("e")) { const m = nearest([out.x + out.width], xs); if (m) { out.width += m.delta; lines.x.push(m.target); } }
        if (dir.includes("w")) { const m = nearest([out.x], xs); if (m) { out.x += m.delta; out.width -= m.delta; lines.x.push(m.target); } }
        if (dir.includes("s")) { const m = nearest([out.y + out.height], ys); if (m) { out.height += m.delta; lines.y.push(m.target); } }
        if (dir.includes("n")) { const m = nearest([out.y], ys); if (m) { out.y += m.delta; out.height -= m.delta; lines.y.push(m.target); } }
        if (out.width < MIN_SIZE || out.height < MIN_SIZE || out.x + out.width > 1.00001 || out.y + out.height > 1.00001) {
          return {rect, lines: {x: [], y: []}};
        }
      }
      return {rect: out, lines};
    };
    const showGuides = (lines = {x: [], y: []}) => {
      guides.replaceChildren(
        ...lines.x.map(value => { const line = el("span", "studio-guide studio-guide-x"); line.style.left = `${value * 100}%`; return line; }),
        ...lines.y.map(value => { const line = el("span", "studio-guide studio-guide-y"); line.style.top = `${value * 100}%`; return line; }));
    };

    const openInlineText = () => openInlineTextEditor(variant, canvas, currentBounds(), status);
    if (isText) studioShortcutTarget.editText = openInlineText;
    box.addEventListener("dblclick", event => {
      event.stopPropagation();
      if (isText) openInlineText();
    });

    for (const [handle, resizing] of [[move, false], [resize, true]]) {
      handle.addEventListener("click", event => event.stopPropagation());
      handle.addEventListener("keydown", event => {
        event.stopPropagation();
        if (event.key === "Enter" && isText && !resizing) { event.preventDefault(); openInlineText(); return; }
        const direction = {ArrowLeft: [-1,0], ArrowRight: [1,0], ArrowUp: [0,-1], ArrowDown: [0,1]}[event.key];
        if (!direction) return;
        event.preventDefault();
        const step = event.shiftKey ? .05 : .01;
        nudge(direction[0]*step, direction[1]*step, resizing);
      });
    }
    // One pointer handler on the box: the body moves, the eight handles resize.
    let drag;
    box.addEventListener("click", event => event.stopPropagation());
    box.addEventListener("pointerdown", event => {
      if (event.button !== 0 || event.target === rotateHandle) return;
      event.stopPropagation();
      event.preventDefault();
      const dir = event.target.closest(".studio-handle")?.dataset.dir || "move";
      const start = currentBounds();
      drag = {x: event.clientX, y: event.clientY, start, rect: start, dir, moved: false, size: canvas.getBoundingClientRect()};
      box.setPointerCapture?.(event.pointerId);
    });
    box.addEventListener("pointermove", event => {
      if (!drag) return;
      const {start, size, dir} = drag;
      if (!drag.moved && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 3) return;
      drag.moved = true;
      float.hidden = true;
      const dx = (event.clientX - drag.x) / size.width, dy = (event.clientY - drag.y) / size.height;
      let rect = transform(start, dx, dy, dir, {aspect: event.shiftKey, center: event.altKey});
      let lines;
      // Hold ⌘/Ctrl to place freely without snapping.
      if (!(event.metaKey || event.ctrlKey)) ({rect, lines} = snap(rect, dir));
      drag.rect = rect;
      showGuides(lines);
      paint(rect);
      drawTransform(start, rect);
      syncTextFields(rect);
    });
    box.addEventListener("pointerup", () => {
      if (!drag) return;
      showGuides();
      const {moved, rect, start, dir} = drag;
      drag = undefined;
      float.hidden = false;
      if (moved && rect !== start) commit(rect);
      else if (!moved && isText && dir === "move") openInlineText();
    });
    box.addEventListener("pointercancel", () => {
      if (drag) {
        paint(drag.start);
        syncTextFields(drag.start);
      }
      showGuides();
      live.hidden = true;
      drag = undefined;
    });
  }

  // Type straight onto the canvas: an editable box over the headline's area.
  // Enter or clicking away saves, Esc cancels (the renderer wraps lines itself).
  function openInlineTextEditor(variant, canvas, rect, status) {
    if (canvas.querySelector(".studio-inline-text")) return;
    const editor = el("div", "studio-inline-text");
    editor.contentEditable = "true";
    editor.setAttribute("contenteditable", "true");
    editor.setAttribute("role", "textbox");
    editor.setAttribute("aria-label", "Headline text");
    editor.textContent = variant.overlay_text || "";
    const width = canvas.getBoundingClientRect().width || 1280;
    const fontSize = Math.max(12, Math.min(124 * (variant.design?.text_scale || 1), 90) * width / 1280);
    Object.assign(editor.style, {left: `${rect.x * 100}%`, top: `${rect.y * 100}%`, width: `${rect.width * 100}%`,
      minHeight: `${rect.height * 100}%`, fontSize: `${fontSize}px`, textAlign: variant.design?.text_align || "left",
      color: variant.design?.text_color || "#fff"});
    if (variant.design?.text_case === "uppercase") editor.style.textTransform = "uppercase";
    canvas.append(editor);
    let done = false;
    const finish = save => {
      if (done) return;
      done = true;
      const value = editor.textContent.replace(/\s+/g, " ").trim();
      editor.remove();
      if (save && value !== (variant.overlay_text || "")) {
        pendingVariantSavePromise = saveVariantEdit(variant.variant_id, {overlay_text: value}, status);
      }
    };
    editor.addEventListener("pointerdown", event => event.stopPropagation());
    editor.addEventListener("click", event => event.stopPropagation());
    editor.addEventListener("keydown", event => {
      event.stopPropagation();
      if (event.key === "Enter") { event.preventDefault(); finish(true); }
      if (event.key === "Escape") { event.preventDefault(); finish(false); }
    });
    editor.addEventListener("blur", () => finish(true));
    editor.focus();
    try {
      const range = document.createRange();
      range.selectNodeContents(editor);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    } catch {
      // Selecting the existing text is a convenience only.
    }
  }

  function buildStudioEditor(variant, frames, needsRender = false) {
    const editor = document.createDocumentFragment();
    const status = el("span", "studio-status");
    status.setAttribute("aria-live", "polite");
    const visual = el("div", "studio-editor-visual");
    const caption = el("div", "studio-preview-heading");
    if (needsRender) caption.append(el("span", "studio-preview-state", "Draft · build to see your changes"));
    const viewKey = currentJobId + ":" + variant.variant_id;
    const canvas = el("div", "studio-canvas-surface");
    canvas.classList.toggle("is-hand", studioHand);
    const preview = buildPreview(variant, needsRender, status);
    const zoom = studioSelect("Canvas zoom", [["100", "Fit"], ["125", "125%"], ["150", "150%"], ["200", "200%"]], studioCanvasViews.get(viewKey) || "100");
    const applyZoom = () => {
      const scale = zoom.value || "100";
      // "Fit" is handled by CSS (largest 16:9 that fits the space); zoom levels
      // enlarge from there and the canvas scrolls (pan with the Hand tool).
      preview.style.width = scale === "100" ? "" : `calc(var(--fit-width) * ${Number(scale) / 100})`;
      canvas.classList.toggle("is-zoomed", scale !== "100");
      studioCanvasViews.set(viewKey, scale);
    };
    zoom.addEventListener("change", applyZoom);
    applyZoom();
    const history = el("div", "studio-history");
    const undo = iconButton("undo", "Undo", () => stepHistory(variant.variant_id, "undo"), "⌘Z");
    const redo = iconButton("redo", "Redo", () => stepHistory(variant.variant_id, "redo"), "⇧⌘Z");
    undo.id = "studio-undo";
    redo.id = "studio-redo";
    undo.disabled = !historyStack(studioUndo, variant.variant_id).length;
    redo.disabled = !historyStack(studioRedo, variant.variant_id).length;
    history.append(undo, redo);
    const safe = iconButton("compare", "Show the corner YouTube covers with the video length",
      () => { studioSafeZones = !studioSafeZones; renderThumbnailStudio(); });
    safe.append(el("span", null, "Safe zones"));
    safe.id = "studio-safe-toggle";
    safe.setAttribute("aria-pressed", String(studioSafeZones));
    history.append(safe);

    const group = (...nodes) => { const box = el("div", "studio-btn-group"); box.append(...nodes.filter(Boolean)); return box; };
    history.replaceChildren(group(undo, redo), group(history.querySelector("#studio-crop-toggle"), safe));
    caption.append(history, status, zoom);
    canvas.append(preview);
    const below = el("div", "studio-below-canvas");
    below.append(buildScoreStrip(variant, status));
    visual.append(caption, canvas, below);
    const fields = el("aside", "studio-editor-fields");
    fields.setAttribute("aria-label", "Layers and properties");
    // Inspector tabs: Edit (layers + selected item), Layout, Cutout, Check.
    const editPanels = ["picture", "photo", "text", "layers"];
    const inEdit = editPanels.includes(activeStudioPanel);
    const commands = el("div", "studio-inspector-tabs");
    commands.setAttribute("role", "toolbar");
    commands.setAttribute("aria-label", "Inspector");
    for (const [key, label] of [["edit", "Edit"], ["style", "Layout"], ["finish", "Check"]]) {
      const count = key === "finish" ? studioIssues(variant).length : 0;
      const button = ghostButton(count ? label + " (" + count + ")" : label, async () => {
        await flushPendingStudioEdits();
        activeStudioPanel = key === "edit" ? (studioLastEditPanel || "picture") : key;
        if (key !== "cutout" && key !== "edit") studioLayerSelection.delete(viewKey);
        renderThumbnailStudio();
        document.getElementById("studio-command-" + key)?.focus({preventScroll: true});
      });
      button.id = "studio-command-" + key;
      button.setAttribute("aria-pressed", String(key === "edit" ? inEdit : activeStudioPanel === key));
      commands.append(button);
    }
    fields.append(commands);
    if (inEdit) studioLastEditPanel = activeStudioPanel;
    buildCanvasLayers(variant, visual, fields, status);
    fields.querySelector(".studio-canvas-layers").hidden = !inEdit;
    const selectedId = studioLayerSelection.get(viewKey);
    const selectedLayer = variant.design?.layers?.find(layer => layer.layer_id === selectedId);
    const selectedName = selectedId === "headline" ? "Headline" : selectedId === "photo" ? "Photo"
      : selectedId === "background" ? "Background" : selectedLayer ? (selectedLayer.role === "scene" ? "Photo" : selectedLayer.role) : "";
    if (inEdit) {
      const fallback = {picture: "Background", photo: "Picture", text: "Headline"}[activeStudioPanel] || "";
      fields.appendChild(el("h3", "studio-properties-heading", selectedName || fallback));
    }
    editor.append(visual);

    const panel = el("div", "studio-tool-panel");
    const tool = activeStudioPanel;
    panel.id = "studio-panel-" + tool;
    if (tool === "picture") {
      panel.append(buildImageAdjustments(variant, status, "background"));
    } else if (tool === "photo") {
      panel.append(buildBackgroundSection(variant, frames, status), buildImageAdjustments(variant, status, "photo"),
        buildExtraImagesSection(variant, status), buildCompositionControls(variant, status, "add-image"));
      if (variant.frame_filename && !variant.design?.layers.length) {
        panel.append(ghostButton("Edit photo as a movable layer", async () => {
          studioLayerSelection.set(viewKey, "main-photo");
          activeStudioPanel = "layers";
          await studioRequest(variant.variant_id, "refine", {action: "edit_main_photo"}, status);
        }));
      }
    } else if (tool === "text") {
      panel.append(buildTextSection(variant, status), buildTextAppearance(variant, status), buildTextEffects(variant, status));
    } else if (tool === "style") {
      panel.append(buildCompositionControls(variant, status, "templates"), buildStyleReferenceSection(variant, status));
    } else if (tool === "cutout") {
      panel.append(buildCutoutPanel(variant, viewKey, status));
    } else if (tool === "layers") {
      // Effects -> transform -> colour & light -> source & crop: most-used first.
      const selected = variant.design?.layers.find(layer => layer.layer_id === studioLayerSelection.get(viewKey));
      if (selected) panel.append(buildLayerEffects(variant, selected, status), buildImageAdjustments(variant, status, selected.layer_id));
      panel.append(buildCompositionControls(variant, status, "layers"));
    } else if (tool === "finish") {
      panel.append(buildTitleSection(variant, status), buildDesignReview(variant), buildFeedbackDisclosure(variant, status), buildVersionHistory(variant, status));
    }
    fields.append(panel);
    fields.appendChild(buildActionBar(variant, needsRender, status));
    editor.appendChild(fields);
    editor.prepend(buildToolRail(variant, frames, status, viewKey));
    return editor;
  }

  function buildPreview(variant, needsRender, status) {
    const wrap = el("div", "studio-preview-wrap");
    const preview = el("div", "studio-preview");
    preview.tabIndex = 0;
    preview.setAttribute("role", "button");
    preview.setAttribute(
      "aria-label",
      "Thumbnail preview. Click a spot to keep it in the centre, or use the arrow keys to move the crop."
    );
    const img = document.createElement("img");
    // Rendered files keep the same name across edits, so bust the cache or the
    // browser keeps showing the image from before the edit.
    const previewSource = thumbUrl(variant.rendered_filename, true) || (variant.frame_filename ? thumbUrl(variant.frame_filename, true) : "");
    if (previewSource) img.src = previewSource;
    else {
      img.hidden = true;
      preview.appendChild(el("div", "studio-preview-empty", "Choose a video frame or add your own photo in Picture."));
    }
    img.alt = variant.rendered_filename
      ? `Rendered thumbnail with the text “${variant.overlay_text || ""}”`
      : "Background picture for this thumbnail (not rendered yet)";
    preview.appendChild(img);
    if (!variant.rendered_filename) {
      preview.appendChild(el("span", "studio-preview-badge", needsRender ? "Draft — text appears when you render" : "Not rendered"));
    }
    wrap.appendChild(preview);
    const canReframe = !!variant.frame_filename && (!variant.design || (variant.design.background_mode !== "solid" && !variant.design.layers?.some(layer => layer.visible)));
    if (!canReframe) {
      preview.setAttribute("role", "img"); preview.tabIndex = -1;
      preview.setAttribute("aria-label", "Finished composition preview");
      wrap.appendChild(el("p", "hint", variant.design?.layers?.length
        ? "Click an image to select it, then drag to move or resize."
        : "Choose the source picture in the Picture tab."));
      return wrap;
    }
    preview.dataset.canCrop = "1";
    if (!studioCropMode) {
      preview.setAttribute("role", "img");
      preview.tabIndex = -1;
      preview.setAttribute("aria-label", "Thumbnail canvas. Click text to select it; double-click the picture to crop.");
      return wrap;
    }
    preview.classList.add("is-cropping");

    const zoomRow = el("div", "studio-zoom");
    const zoomFieldId = `studio-zoom-${variant.variant_id}`;
    const zoomLabel = el("label", null, "Zoom");
    zoomLabel.htmlFor = zoomFieldId;
    const zoomInput = document.createElement("input");
    zoomInput.type = "range";
    zoomInput.id = zoomFieldId;
    // The backend's "zoom" is the fraction of the frame kept (1 = whole frame),
    // so invert it for the slider: right = closer in, like every zoom control.
    zoomInput.min = "0";
    zoomInput.max = "0.7";
    zoomInput.step = "0.05";
    const keptFraction = studioZoomState[variant.variant_id] ?? 1;
    zoomInput.value = String(Math.round((1 - keptFraction) * 100) / 100);
    const zoomValue = el("span", "studio-zoom-value");
    const paintZoomValue = () => (zoomValue.textContent = `${Math.round(100 / (1 - Number(zoomInput.value)))}%`);
    paintZoomValue();
    zoomInput.addEventListener("input", paintZoomValue);
    bindLiveAdjustment(zoomInput, async () => {
      const kept = Math.round((1 - Number(zoomInput.value)) * 100) / 100;
      studioZoomState[variant.variant_id] = kept;
      await saveVariantEdit(
        variant.variant_id,
        { focal_x: variant.focal_x, focal_y: variant.focal_y, zoom: kept },
        status
      );
    });
    zoomRow.appendChild(zoomLabel);
    zoomRow.appendChild(zoomInput);
    zoomRow.appendChild(zoomValue);
    wrap.appendChild(zoomRow);
    wrap.appendChild(el("p", "hint studio-crop-hint", "Crop mode: click what should stay in the centre. Press Esc or Done when finished."));

    const setFocus = async (focalX, focalY) => {
      // At 100% the crop already fills the frame, so re-centring has no visible
      // effect — zoom in slightly the first time so a click always does something.
      const kept = studioZoomState[variant.variant_id] ?? 0.85;
      studioZoomState[variant.variant_id] = kept;
      await saveVariantEdit(
        variant.variant_id,
        { focal_x: Math.min(Math.max(focalX, 0), 1), focal_y: Math.min(Math.max(focalY, 0), 1), zoom: kept },
        status
      );
    };
    preview.addEventListener("click", (event) => {
      const rect = img.getBoundingClientRect();
      setFocus((event.clientX - rect.left) / rect.width, (event.clientY - rect.top) / rect.height);
    });
    preview.addEventListener("keydown", (event) => {
      const moves = { ArrowLeft: [-0.05, 0], ArrowRight: [0.05, 0], ArrowUp: [0, -0.05], ArrowDown: [0, 0.05] };
      const move = moves[event.key];
      if (!move) return;
      event.preventDefault();
      setFocus((variant.focal_x ?? 0.5) + move[0], (variant.focal_y ?? 0.5) + move[1]);
    });
    return wrap;
  }

  const studioNearby = new Map();

  async function scanNearbyFrames(variant, status) {
    await flushPendingStudioEdits();
    status.textContent = "Scanning nearby frames…";
    try {
      const response = await withStudioActivity("Scanning 2 seconds either side of this frame…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variant.variant_id)}/nearby-frames`, {method: "POST"}));
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || `HTTP ${response.status}`);
      const data = await response.json();
      studioNearby.set(`${currentJobId}:${variant.variant_id}`, data.frames || []);
      renderThumbnailStudio();
      document.querySelector(".studio-nearby .best")?.scrollIntoView?.({block: "nearest", inline: "center"});
    } catch (error) {
      status.textContent = `Could not scan nearby frames (${error.message || error}).`;
    }
  }

  function buildNearbyStrip(variant, frames, status) {
    const wrap = el("div", "studio-nearby");
    wrap.append(el("p", "hint", "Moments around this frame — the best-scoring one is marked. Click one to use it."));
    const strip = el("div", "studio-nearby-strip");
    strip.setAttribute("role", "list");
    for (const frame of frames) {
      const current = frame.filename === variant.frame_filename;
      const button = el("button", `studio-nearby-frame${frame.best ? " best" : ""}${current ? " current" : ""}`);
      button.type = "button";
      button.setAttribute("role", "listitem");
      button.setAttribute("aria-pressed", String(current));
      const offset = frame.offset === 0 ? "now" : `${frame.offset > 0 ? "+" : ""}${frame.offset.toFixed(2)}s`;
      button.setAttribute("aria-label", `Use the frame at ${offset}${frame.best ? " (best score)" : ""}`);
      const image = el("img");
      image.src = thumbUrl(frame.preview_filename || frame.filename);
      image.alt = "";
      image.loading = "lazy";
      const tags = [frame.has_face ? "face" : "", frame.eyes_visible ? "eyes" : "", frame.has_smile ? "smile" : ""].filter(Boolean).join(" · ");
      button.append(image, el("span", "studio-nearby-offset", offset));
      if (frame.best) button.append(el("span", "studio-nearby-badge", "Best"));
      button.title = `${offset} · score ${Math.round(frame.score * 100)}${tags ? " · " + tags : ""}`;
      button.addEventListener("click", async () => {
        if (current) return;
        await flushPendingStudioEdits();
        try {
          const response = await withStudioActivity("Switching to that moment…", () =>
            fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variant.variant_id)}/nearby-frames/use`, {
              method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({filename: frame.filename})}));
          if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || `HTTP ${response.status}`);
          currentThumbnailVariants = await response.json();
          renderThumbnailStudio();
          flashStatus(variant.variant_id, "Switched to that moment.");
        } catch (error) {
          status.textContent = `Could not use that frame (${error.message || error}).`;
        }
      });
      strip.append(button);
    }
    wrap.append(strip);
    return wrap;
  }

  function buildBackgroundSection(variant, frames, status) {
    const section = el("section", "studio-section studio-background");
    section.appendChild(el("h3", "studio-section-heading", "Choose your picture"));

    const usable = frames.filter((frame) => !frame.is_duplicate && frame.filename);
    if (usable.length) {
      section.appendChild(el("p", "hint", "Choose a picture for all three options:"));
      const strip = el("div", "studio-frame-strip");
      strip.setAttribute("role", "list");
      for (const frame of usable) {
        const btn = el("button", "studio-frame");
        btn.type = "button";
        btn.setAttribute("role", "listitem");
        const isCurrent = variant.frame_filename === frame.filename;
        btn.classList.toggle("active", isCurrent);
        btn.setAttribute("aria-pressed", String(isCurrent));
        btn.setAttribute("aria-label", `Use the moment at ${formatDuration(frame.timestamp)}`);
        btn.title = [frame.has_face ? "Face detected" : "", frame.eyes_visible ? "Two eyes visible (approximate)" : "", frame.has_smile ? "Smile detected (approximate)" : ""].filter(Boolean).join(" · ");
        const img = document.createElement("img");
        img.src = thumbUrl(frame.preview_filename || frame.filename);
        img.alt = "";
        img.loading = "lazy";
        btn.appendChild(img);
        btn.appendChild(el("span", "studio-frame-time", formatDuration(frame.timestamp)));
        btn.addEventListener("click", () => saveVariantEdit(variant.variant_id, { frame_filename: frame.filename, apply_frame_to_all: true }, status));
        strip.appendChild(btn);
      }
      section.appendChild(strip);
    }

    const actions = el("div", "studio-actions");
    if (variant.frame_timestamp != null) {
      const scan = ghostButton("Scan ±2 seconds", () => scanNearbyFrames(variant, status),
        "Show every moment from 2 seconds before to 2 seconds after this frame, scored, so you can pick the best");
      scan.id = "studio-scan-nearby";
      actions.appendChild(scan);
      actions.appendChild(
        ghostButton(
          "Auto-pick best take",
          () => findBetterTake(variant.variant_id, status),
          "Automatically switch to a nearby frame with a sharper face, two eyes visible and a smile"
        )
      );
    }
    actions.appendChild(buildUploadLabel(variant, status, { supporting: false, label: "Use my own photo…" }));
    const nearby = studioNearby.get(`${currentJobId}:${variant.variant_id}`);
    if (nearby?.length) section.appendChild(buildNearbyStrip(variant, nearby, status));
    if (variant.frame_timestamp == null && variant.frame_filename) {
      const remove = ghostButton("Remove my photo", () =>
        removeUploadedImage(variant.variant_id, fileBasename(variant.frame_filename), "uploaded photo", status)
      );
      remove.classList.add("danger");
      remove.title = "Delete this photo and go back to a moment from the video";
      actions.appendChild(remove);
    }
    section.appendChild(actions);
    return section;
  }

  function buildActionBar(variant, needsRender, status) {
    const bar = el("div", "studio-action-bar");
    if (needsRender || !variant.rendered_filename) {
      const renderBtn = el("button", "primary-btn", "Build all 3 previews");
      renderBtn.id = "studio-continue-render"; renderBtn.type = "button";
      renderBtn.addEventListener("click", continueThumbnailRendering);
      bar.append(renderBtn, el("p", "hint", "Applies your picture, text and style choices. You can keep editing afterwards."));
    } else {
      const actions = el("div", "studio-primary-actions");
      const download = el("a", "primary-btn");
      download.append(icon("download"), document.createTextNode("Download image"));
      download.href = thumbUrl(variant.rendered_filename); download.setAttribute("download", `thumbnail-${variant.strategy}.jpg`);
      actions.append(download, ghostButton("Preview in a feed", () => openFeedPreview(variant)));
      bar.append(actions, el("p", "hint", "1280 × 720 JPEG · ready for YouTube"));
    }
    bar.appendChild(status);
    return bar;
  }

  function buildTextSection(variant, status) {
    const section = el("section", "studio-section");
    const fieldId = `studio-overlay-${variant.variant_id}`;
    const label = el("label", "studio-label", "Text on the thumbnail");
    label.htmlFor = fieldId;
    section.appendChild(label);
    const input = document.createElement("input");
    input.type = "text";
    input.id = fieldId;
    input.value = variant.overlay_text;
    input.placeholder = "No text — the picture speaks for itself";
    input.setAttribute("aria-describedby", `${fieldId}-hint`);
    section.appendChild(input);
    const hint = el("p", "hint", "A few words that add to the title rather than repeat it. Saves when you press Enter or click away.");
    hint.id = `${fieldId}-hint`;
    section.appendChild(hint);
    const words = (variant.overlay_text || "").split(/\s+/).filter(Boolean);
    if (words.length && variant.design) {
      const keyOf = word => word.toLocaleLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
      const emphasized = new Set((variant.design.text_emphasis || []).map(keyOf));
      const row = el("div", "studio-emphasis");
      row.appendChild(el("span", "studio-ideas-label", "Highlight words in the accent colour:"));
      const chips = el("div", "studio-idea-list");
      for (const word of words) {
        const k = keyOf(word);
        if (!k) continue;
        const chip = el("button", "studio-idea studio-emphasis-word", word);
        chip.type = "button";
        chip.classList.toggle("active", emphasized.has(k));
        chip.setAttribute("aria-pressed", String(emphasized.has(k)));
        chip.addEventListener("click", async () => {
          await flushPendingStudioEdits();
          const next = new Set(emphasized);
          if (next.has(k)) next.delete(k); else next.add(k);
          saveVariantEdit(variant.variant_id, {design: {...variant.design, text_emphasis: [...next]}}, status);
        });
        chips.appendChild(chip);
      }
      row.appendChild(chips);
      section.appendChild(row);
    }
    bindLiveAdjustment(input, () => {
      if (input.value !== variant.overlay_text) {
        pendingVariantSavePromise = saveVariantEdit(variant.variant_id, {overlay_text: input.value}, status);
      }
    });
    input.addEventListener("keydown", event => { if (event.key === "Enter") input.blur(); });

    const ideas = el("div", "studio-ideas");
    const options = variant.overlay_options || [];
    if (options.length) {
      ideas.appendChild(el("span", "studio-ideas-label", "Other ideas — click one to use it:"));
      const list = el("div", "studio-idea-list");
      for (const idea of options) {
        const chip = el("button", "studio-idea", idea);
        chip.type = "button";
        const isCurrent = idea === variant.overlay_text;
        chip.classList.toggle("active", isCurrent);
        chip.setAttribute("aria-pressed", String(isCurrent));
        chip.addEventListener("click", async () => {
          await flushPendingStudioEdits();
          saveVariantEdit(variant.variant_id, { overlay_text: idea }, status);
        });
        list.appendChild(chip);
      }
      ideas.appendChild(list);
    }
    const more = ghostButton(options.length ? "More ideas" : "Suggest other text", () => suggestOverlayIdeas(variant.variant_id, status));
    more.prepend(icon("spark"));
    more.classList.add("with-icon");
    ideas.appendChild(more);
    section.appendChild(ideas);

    if (variant.warnings && variant.warnings.length) {
      const box = el("div", "studio-warnings");
      box.appendChild(el("p", "studio-warnings-title", "Worth checking"));
      const list = el("ul");
      for (const warning of variant.warnings) list.appendChild(el("li", null, warning));
      box.appendChild(list);
      section.appendChild(box);
    }
    return section;
  }

  function buildStyleSection(variant, status) {
    const section = el("section", "studio-section");
    const legendId = `studio-style-legend-${variant.variant_id}`;
    const legend = el("span", "studio-label", "Text emphasis");
    legend.id = legendId;
    section.appendChild(legend);
    const options = el("div", "studio-segmented");
    // Plain toggle buttons with radiogroup semantics for screen readers.
    options.setAttribute("role", "radiogroup");
    options.setAttribute("aria-labelledby", legendId);
    const hint = el("p", "hint");
    const buttons = new Map();
    const paint = () => {
      const current = STYLE_INFO[variant.style_intent] ? variant.style_intent : "balanced";
      for (const [value, button] of buttons) {
        button.classList.toggle("active", current === value);
        button.setAttribute("aria-checked", String(current === value));
      }
      hint.textContent = STYLE_INFO[current].description;
    };
    for (const [value, info] of Object.entries(STYLE_INFO)) {
      const button = el("button", null, info.name);
      button.type = "button";
      button.setAttribute("role", "radio");
      button.addEventListener("click", async () => {
        if (variant.style_intent === value) return;
        await saveVariantEdit(variant.variant_id, {style_intent: value}, status);
        paint();
      });
      buttons.set(value, button);
      options.append(button);
    }
    paint();
    section.append(options, hint);
    return section;
  }

  function buildTitleSection(variant, status) {
    const section = el("section", "studio-section");
    const fieldId = `studio-title-${variant.variant_id}`;
    const label = el("label", "studio-label", "Video title");
    label.htmlFor = fieldId;
    section.appendChild(label);
    const input = document.createElement("input");
    input.type = "text";
    input.id = fieldId;
    input.value = variant.title;
    input.setAttribute("aria-describedby", `${fieldId}-hint`);
    section.appendChild(input);
    const hint = el("p", "hint", "This option was designed around this title. Changing it here only affects this option.");
    hint.id = `${fieldId}-hint`;
    section.appendChild(hint);
    bindAutosave(input, () => input.value !== variant.title, () => ({ title: input.value }), variant, status);
    return section;
  }

  // Text fields save on blur/Enter (not per keystroke — each save re-renders).
  function bindAutosave(input, isDirty, buildUpdate, variant, status) {
    input.addEventListener("change", () => {
      if (!isDirty()) return;
      pendingVariantSavePromise = saveVariantEdit(variant.variant_id, buildUpdate(), status);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") input.blur();
    });
  }

  function buildExtraImagesSection(variant, status) {
    const section = el("section", "studio-section");
    section.appendChild(el("h3", "studio-section-heading", "Add product or presenter photos"));
    section.appendChild(
      el(
        "p",
        "hint",
        "Optional. Add a clear product shot, presenter photo or screenshot, then add it as a layer or choose a template that uses it."
      )
    );
    const rec = variant.assessment?.recommended_uploads?.[0];
    if (rec && rec.reason) section.appendChild(el("p", "studio-suggestion", `Suggestion: ${rec.reason}`));

    const assets = (variant.source_assets?.uploaded_assets || []).filter(
      // The option's own photo is managed under "Background picture".
      (asset) => asset.role !== "reference" && asset.role !== "element" && fileBasename(asset.path) !== fileBasename(variant.frame_filename)
    );
    if (assets.length) {
      const list = el("ul", "studio-asset-list");
      for (const asset of assets) {
        const role = (asset.role || "other").replaceAll("_", " ");
        const name = asset.original_filename || "uploaded image";
        const item = el("li", "studio-asset");
        const text = el("span", "studio-asset-label");
        text.appendChild(el("span", "studio-asset-role", role));
        text.appendChild(el("span", "studio-asset-name", name));
        text.title = asset.reason || `${role}: ${name}`;
        const thumbnail = el("img", "studio-asset-thumb");
        const parts = String(asset.path || "").split(/[\\/]/);
        const parent = parts.at(-2);
        thumbnail.src = thumbUrl(`${["assets", "uploads"].includes(parent) ? `${parent}/` : ""}${fileBasename(asset.path)}`);
        thumbnail.alt = name; thumbnail.loading = "lazy";
        item.append(thumbnail, text);
        const roleSelect = studioSelect(`Use ${name} as`, [["person", "Presenter"], ["product", "Whole product"], ["detail", "Feature detail"], ["demo", "In use / demo"], ["result", "Test result"], ["screenshot", "Screenshot"], ["chart", "Chart"], ["logo", "Logo"], ["other", "Other"]], asset.role || "other");
        roleSelect.addEventListener("change", () => studioRequest(variant.variant_id, "asset-role", {
          filename: fileBasename(asset.path), role: roleSelect.value,
        }, status, "PUT"));
        item.appendChild(roleSelect);
        const remove = el("button", "studio-asset-remove");
        remove.type = "button";
        remove.appendChild(icon("close"));
        remove.setAttribute("aria-label", `Remove ${name}`);
        remove.title = "Remove this image";
        remove.addEventListener("click", () =>
          removeUploadedImage(variant.variant_id, fileBasename(asset.path), `${role} image “${name}”`, status)
        );
        item.appendChild(remove);
        list.appendChild(item);
      }
      section.appendChild(list);
    }
    const actions = el("div", "studio-actions");
    actions.appendChild(buildUploadLabel(variant, status, { supporting: true, label: "Add an image…" }));
    section.appendChild(actions);
    return section;
  }

  function buildFeedbackDisclosure(variant, status) {
    const details = el("details", "studio-details");
    details.appendChild(el("summary", null, "AI feedback (optional)"));

    const checklist = buildRecommendationChecklist(variant);
    if (checklist) details.appendChild(checklist);
    if (variant.advice || variant.assessment) details.appendChild(buildThumbnailAdvice(variant));
    const recheckPanel = buildRecheckPanel(variant);
    if (recheckPanel) details.appendChild(recheckPanel);

    const actions = el("div", "studio-actions");
    if (variant.rendered_filename) {
      actions.appendChild(
        ghostButton(
          "Ask AI to review the finished thumbnail",
          () => recheckVariant(variant.variant_id, status),
          "Needs a vision-capable model. Looks at the rendered image, text and all."
        )
      );
    }
    if (variant.edit_prompt) {
      actions.appendChild(
        ghostButton(
          "Copy a prompt for an image editor",
          async () => {
            try {
              await navigator.clipboard.writeText(variant.edit_prompt);
              status.textContent = "Prompt copied — paste it into an AI image editor.";
            } catch {
              status.textContent = "Couldn't reach the clipboard — click into the page and try again.";
            }
          },
          "Instructions you can give an AI image editor to polish this thumbnail without changing the facts"
        )
      );
    }
    if (actions.children.length) details.appendChild(actions);
    if (variant.composition) details.appendChild(buildCompositionSummary(variant.composition));
    return details;
  }

  function buildRecheckPanel(variant) {
    if (!variant.recheck) return null;
    const section = document.createElement("div");
    section.className = "studio-diagnostic studio-recheck";

    const heading = document.createElement("h3");
    heading.textContent = "AI review of the finished thumbnail";
    section.appendChild(heading);

    const badge = document.createElement("span");
    badge.className = "readiness-pill good";
    badge.textContent = "Based on the rendered image";
    section.appendChild(badge);

    appendDiagnosticList(section, "Strengths", variant.recheck.strengths || []);
    appendDiagnosticList(section, "Still weak", variant.recheck.weaknesses || []);

    if (variant.recheck.highest_value_change) {
      const best = document.createElement("p");
      best.className = "studio-best-improvement";
      best.textContent = `Best next improvement: ${variant.recheck.highest_value_change}`;
      section.appendChild(best);
    }
    return section;
  }

  // --- Studio activity indicator ---------------------------------------
  // Thumbnail-studio actions are single blocking requests that can take
  // minutes (local model load + LLM + vision calls). While one is in flight,
  // poll the job's activity endpoint so the user sees which step is running
  // and how long it's been going, instead of a static "Generating…".

  function formatDuration(seconds) {
    const s = Math.max(0, Math.floor(seconds));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  async function withStudioActivity(fallbackMessage, request) {
    const regions = [studioEditor, studioSwitcher, document.getElementById("studio-tools")].filter(Boolean);
    const inertState = regions.map(region => region.inert);
    regions.forEach(region => { region.inert = true; region.setAttribute("aria-busy", "true"); });
    const startedAt = Date.now();
    let message = fallbackMessage;
    let stepElapsed = null;
    const paint = () => {
      const total = (Date.now() - startedAt) / 1000;
      if (studioActivityText.textContent !== message) studioActivityText.textContent = message;
      const parts = [`${formatDuration(total)} elapsed`];
      if (stepElapsed !== null && stepElapsed + 1 < total) parts.push(`this step ${formatDuration(stepElapsed)}`);
      if (stepElapsed !== null && stepElapsed > 60) {
        parts.push("local models can take a few minutes — it's still working");
      }
      studioActivityTime.textContent = parts.join(" · ");
    };
    const poll = async () => {
      try {
        const response = await fetch(`/api/jobs/${currentJobId}/activity`);
        if (!response.ok) return;
        const activity = await response.json();
        if (activity.active && activity.message) {
          message = activity.message;
          stepElapsed = activity.step_elapsed;
        }
      } catch {
        // Polling is best-effort; the request itself reports real failures.
      }
    };
    studioActivity.hidden = false;
    paint();
    poll().then(paint);
    const ticker = setInterval(paint, 1000);
    const poller = setInterval(() => poll().then(paint), 1500);
    try {
      return await request();
    } finally {
      regions.forEach((region, index) => { region.inert = inertState[index]; region.removeAttribute("aria-busy"); });
      clearInterval(ticker);
      clearInterval(poller);
      studioActivity.hidden = true;
      studioActivityText.textContent = "";
      studioActivityTime.textContent = "";
    }
  }

  async function recheckVariant(variantId, status) {
    await flushPendingStudioEdits();
    status.textContent = "Asking the AI to review the thumbnail…";
    try {
      const response = await withStudioActivity("Asking the AI to review the thumbnail…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variantId)}/recheck`, {
          method: "POST",
        })
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      currentThumbnailVariants = await response.json();
      renderThumbnailStudio();
      flashStatus(variantId, "Review ready — see “AI feedback (optional)”.");
    } catch (err) {
      status.textContent = `Couldn't review the thumbnail (${err.message || err}).`;
    }
  }

  async function findBetterTake(variantId, status) {
    await flushPendingStudioEdits();
    status.textContent = "Looking for a better take nearby…";
    try {
      const response = await withStudioActivity("Looking for a better take nearby…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variantId)}/best-take`, {
          method: "POST",
        })
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      currentThumbnailVariants = await response.json();
      renderThumbnailStudio();
      flashStatus(variantId, "Switched to a better take.");
    } catch (err) {
      status.textContent = `Could not find a better take (${err.message || err}).`;
    }
  }

  function buildUploadLabel(variant, status, options = {}) {
    const uploadLabel = el("label", "ghost-btn small", options.label);
    const uploadInput = document.createElement("input");
    uploadInput.type = "file";
    uploadInput.accept = "image/*";
    uploadInput.hidden = true;
    uploadInput.addEventListener("change", () => {
      if (!uploadInput.files?.[0]) return;
      if (options.supporting) uploadSupportingAsset(variant.variant_id, uploadInput.files[0], status);
      else uploadVariantImage(variant.variant_id, uploadInput.files[0], status);
    });
    uploadLabel.appendChild(uploadInput);
    return uploadLabel;
  }

  function fileBasename(path) {
    return String(path || "").split(/[\\/]/).pop();
  }

  async function suggestOverlayIdeas(variantId, status) {
    await flushPendingStudioEdits();
    status.textContent = "Finding text ideas…";
    try {
      const response = await withStudioActivity("Finding text ideas…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variantId)}/overlay-ideas`, {
          method: "POST",
        })
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      currentThumbnailVariants = await response.json();
      renderThumbnailStudio();
      flashStatus(variantId, "New ideas below the text box.");
    } catch (err) {
      status.textContent = `Couldn't get text ideas (${err.message || err}).`;
    }
  }

  function buildThumbnailAdvice(variant) {
    const section = document.createElement("div");
    section.className = "studio-diagnostic";

    const advice = variant.advice || {};
    const assessment = variant.assessment || {};
    const overall = document.createElement("p");
    overall.textContent = advice.overall || "This package uses the available source frame and keeps the thumbnail truthful.";
    section.appendChild(overall);

    appendDiagnosticList(section, "Strengths", advice.strengths || assessment.strengths || []);
    appendDiagnosticList(section, "Could be better", advice.weaknesses || assessment.weaknesses || []);

    const best = advice.highest_value_change || assessment.highest_value_change;
    if (best) {
      const improvement = document.createElement("p");
      improvement.className = "studio-best-improvement";
      improvement.textContent = `Biggest improvement: ${best}`;
      section.appendChild(improvement);
    }
    if ((advice.strengths && advice.strengths.length) || (advice.weaknesses && advice.weaknesses.length)) {
      const critique = document.createElement("p");
      critique.className = "studio-critique-note";
      critique.textContent = "This is design feedback, not a prediction of how the video will perform.";
      section.appendChild(critique);
    }
    return section;
  }

  function buildCompositionSummary(composition) {
    const section = document.createElement("div");
    section.className = "studio-diagnostic compact";
    const heading = document.createElement("h3");
    heading.textContent = "How the AI planned the layout";
    section.appendChild(heading);
    const rows = [
      ["Main focus", composition.visual_anchor],
      ["Layout", (composition.layout || "").replaceAll("_", " ")],
      ["Crop", composition.crop_instruction],
      ["Background", (composition.background_treatment || "").replaceAll("_", " ")],
    ];
    for (const [label, value] of rows) {
      if (!value) continue;
      const row = document.createElement("p");
      row.textContent = `${label}: ${value}`;
      section.appendChild(row);
    }
    return section;
  }

  function appendDiagnosticList(section, label, items) {
    if (!items || !items.length) return;
    const title = document.createElement("h4");
    title.textContent = label;
    section.appendChild(title);
    const list = document.createElement("ul");
    for (const item of items.slice(0, 3)) {
      const li = document.createElement("li");
      li.textContent = item;
      list.appendChild(li);
    }
    section.appendChild(list);
  }

  function flashStatus(variantId, message) {
    // renderThumbnailStudio() below rebuilds every card from scratch, which replaces
    // the status <span> the caller was holding a reference to — so a message set just
    // before that rebuild is instantly wiped out before anyone sees it. Find the fresh
    // status element for this variant after the rebuild and flash the message there.
    if (studioEditor.dataset.variantId !== variantId) return; // the user switched tabs mid-request
    const freshStatus = studioEditor.querySelector(".studio-status");
    if (!freshStatus) return;
    freshStatus.textContent = message;
    if (message) setTimeout(() => (freshStatus.textContent === message ? (freshStatus.textContent = "") : null), 2000);
  }

  let studioEditQueue = Promise.resolve();

  function refreshStudioPreviewImages(variant) {
    const filename = variant.rendered_filename || variant.frame_filename;
    if (!filename) return;
    const tile = document.getElementById(`studio-option-${variant.variant_id}`);
    const tileImage = tile?.querySelector(".studio-option-media img");
    if (tileImage) tileImage.src = thumbUrl(filename, true);
    if (activeStudioVariantId !== variant.variant_id) return;
    const preview = studioEditor.querySelector(".studio-preview img");
    if (preview) {
      preview.src = thumbUrl(filename, true);
      preview.closest(".studio-preview")?.dispatchEvent(new Event("studio-preview-updated"));
    }
    for (const image of studioEditor.querySelectorAll(".studio-preview-sizes img")) {
      image.src = thumbUrl(filename.replace(/\.jpg$/i, `-${image.width}.jpg`), true);
    }
  }

  // Undo/redo: each saved edit records the inverse update (previous values of the
  // keys it changed), so undo is just another PUT. Stacks are per job+variant.
  const studioUndo = new Map();
  const studioRedo = new Map();
  const clone = value => value == null ? value : JSON.parse(JSON.stringify(value));
  function inverseUpdate(variant, updates) {
    const inverse = {};
    if (updates.design || updates.preset) inverse.design = clone(variant.design);
    for (const key of ["overlay_text", "title", "text", "style_intent"]) {
      if (key in updates) inverse[key] = clone(variant[key]);
    }
    if ("frame_filename" in updates && variant.frame_filename) {
      inverse.frame_filename = variant.frame_filename;
      if (updates.apply_frame_to_all) inverse.apply_frame_to_all = true;
    }
    if ("focal_x" in updates || "focal_y" in updates || "zoom" in updates) {
      Object.assign(inverse, {focal_x: variant.focal_x ?? .5, focal_y: variant.focal_y ?? .5,
        zoom: studioZoomState[variant.variant_id] ?? 1});
    }
    return Object.keys(inverse).length ? inverse : null;
  }
  function historyStack(map, variantId) {
    const key = `${currentJobId}:${variantId}`;
    if (!map.has(key)) map.set(key, []);
    return map.get(key);
  }
  function redoFor(variant, inverse) {
    // The redo of an undo is the inverse of the inverse: current values of the same keys.
    return inverseUpdate(variant, inverse);
  }
  // Human-readable names for history entries (kept beside the entries, so the
  // update objects sent to the server stay clean).
  const studioHistoryLabels = new WeakMap();
  function describeEdit(variant, updates) {
    if (updates.preset) return `Template: ${DESIGN_PRESETS[updates.preset] || updates.preset}`;
    if ("overlay_text" in updates) return updates.overlay_text ? `Headline “${updates.overlay_text}”` : "Remove headline";
    if ("frame_filename" in updates) return "Change picture";
    if ("focal_x" in updates || "zoom" in updates) return "Crop";
    const before = variant.design || {}, after = updates.design;
    if (!after) return "Edit";
    const layersBefore = before.layers || [], layersAfter = after.layers || [];
    if (layersAfter.length > layersBefore.length) return "Add layer";
    if (layersAfter.length < layersBefore.length) return "Delete layer";
    if (layersAfter.map(layer => layer.layer_id).join() !== layersBefore.map(layer => layer.layer_id).join()) return "Reorder layers";
    for (const [index, layer] of layersAfter.entries()) {
      const old = layersBefore[index] || {};
      const name = layer.name || (layer.role === "scene" ? "Photo" : layer.role.charAt(0).toUpperCase() + layer.role.slice(1));
      if (JSON.stringify(layer.bounds) !== JSON.stringify(old.bounds)) return `Move ${name}`;
      for (const [key, label] of [["visible", "Show/hide"], ["locked", "Lock/unlock"], ["cutout", "Cut out"], ["outline", "Outline"],
        ["shadow", "Shadow"], ["glow", "Glow"], ["opacity", "Opacity"], ["rotation", "Rotate"], ["name", "Rename"], ["adjustments", "Adjust"]]) {
        if (JSON.stringify(layer[key]) !== JSON.stringify(old[key])) return `${label} ${name}`;
      }
    }
    const changed = Object.keys(after).filter(key => JSON.stringify(after[key]) !== JSON.stringify(before[key]));
    if (changed.includes("text_bounds")) return "Move headline";
    if (changed.some(key => key.startsWith("text_"))) return "Headline style";
    if (changed.some(key => key.startsWith("outline"))) return "Outline style";
    if (changed.some(key => key.startsWith("background") || key === "blur_radius")) return "Background";
    if (changed.some(key => key.startsWith("accent"))) return "Colours";
    return "Edit";
  }

  // One-time pointer to the tool rail; remembered per browser (best effort).
  function showFirstRunTip() {
    try { if (localStorage.getItem("yr-studio-tip-seen")) return; } catch { return; }
    if (document.querySelector(".studio-tip")) return;
    const tip = el("div", "studio-tip");
    tip.setAttribute("role", "note");
    tip.append(el("strong", null, "Tools live here"),
      el("p", null, "V move · T text · C crop · W cutout · U shapes · R remix. Click anything on the canvas to select it; press ? for all shortcuts."));
    const ok = ghostButton("Got it", () => {
      tip.remove();
      try { localStorage.setItem("yr-studio-tip-seen", "1"); } catch { /* private mode */ }
    });
    tip.append(ok);
    studioEditor.querySelector(".studio-rail")?.append(tip);
  }

  function toggleHistoryPopover(anchor) {
    let pop = document.querySelector(".studio-history-pop");
    if (pop && !pop.hidden) { pop.hidden = true; return; }
    if (!pop) { pop = el("div", "studio-history-pop"); document.getElementById("thumbnail-studio").append(pop); }
    const variantId = activeStudioVariantId;
    const stack = historyStack(studioUndo, variantId);
    pop.replaceChildren(el("strong", null, "History"));
    const list = el("ol", "studio-history-list");
    const current = el("li", "current", "Now");
    list.append(current);
    [...stack].reverse().forEach((entry, index) => {
      const item = el("li");
      const button = ghostButton(studioHistoryLabels.get(entry) || "Edit", async () => {
        pop.hidden = true;
        for (let step = 0; step <= index; step++) await stepHistory(variantId, "undo");
      }, `Undo back to before this (${index + 1} step${index ? "s" : ""})`);
      item.append(button);
      list.append(item);
    });
    if (!stack.length) list.append(el("li", "hint", "No edits yet."));
    pop.append(list);
    const rect = anchor.getBoundingClientRect();
    Object.assign(pop.style, {top: `${rect.bottom + 6}px`, right: `${Math.max(8, window.innerWidth - rect.right)}px`});
    pop.hidden = false;
  }

  const SHORTCUTS = [
    ["V", "Move / select"], ["T", "Text (select the headline)"], ["C", "Crop the picture"], ["W", "Cutout tools"],
    ["U", "Shapes"], ["R", "Remix"], ["H", "Hand — pan when zoomed"], ["Enter", "Edit the selected headline"],
    ["Arrows / Shift+Arrows", "Nudge the selection"], ["[  ]", "Send backward / bring forward"], ["Delete", "Hide the selected layer"],
    ["⌘Z / ⇧⌘Z", "Undo / redo"], ["Hold \\", "Compare with the original picture"], ["Esc", "Deselect / leave crop"], ["?", "This sheet"],
  ];
  function toggleShortcutSheet(force) {
    let sheet = document.querySelector(".studio-shortcuts");
    if (!sheet) {
      sheet = el("div", "studio-shortcuts");
      sheet.setAttribute("role", "dialog");
      sheet.setAttribute("aria-label", "Keyboard shortcuts");
      const card = el("div", "studio-shortcuts-card");
      const close = iconButton("close2", "Close", () => toggleShortcutSheet(false));
      card.append(el("h3", null, "Keyboard shortcuts"), close);
      const table = el("dl");
      for (const [keys, label] of SHORTCUTS) table.append(el("dt", null, keys), el("dd", null, label));
      card.append(table);
      sheet.append(card);
      sheet.addEventListener("click", event => { if (event.target === sheet) toggleShortcutSheet(false); });
      sheet.hidden = true;
      document.getElementById("thumbnail-studio").append(sheet);
    }
    sheet.hidden = force === undefined ? !sheet.hidden : !force;
  }

  // Hold "\" to compare with the untouched source picture (Lightroom-style).
  function showOriginal(on) {
    const preview = studioEditor.querySelector(".studio-preview");
    const variant = currentThumbnailVariants?.variants.find(item => item.variant_id === activeStudioVariantId);
    preview?.querySelector(".studio-original")?.remove();
    if (!on || !preview || !variant?.frame_filename) return;
    const image = el("img", "studio-original");
    image.src = thumbUrl(variant.frame_filename);
    image.alt = "Original picture";
    preview.append(image, Object.assign(el("span", "studio-original-badge", "Original")));
  }
  document.addEventListener("keyup", event => {
    if (event.key === "\\") {
      showOriginal(false);
      studioEditor.querySelector(".studio-original-badge")?.remove();
    }
  });

  async function stepHistory(variantId, direction) {
    await flushPendingStudioEdits();
    const from = historyStack(direction === "undo" ? studioUndo : studioRedo, variantId);
    const to = historyStack(direction === "undo" ? studioRedo : studioUndo, variantId);
    const entry = from.pop();
    const variant = currentThumbnailVariants?.variants.find(item => item.variant_id === variantId);
    if (!entry || !variant) return;
    const back = redoFor(variant, entry);
    if (back) { studioHistoryLabels.set(back, studioHistoryLabels.get(entry)); to.push(back); }
    if ("zoom" in entry) studioZoomState[variantId] = entry.zoom;
    await saveVariantEdit(variantId, entry, studioEditor.querySelector(".studio-status"), {record: false});
    updateHistoryButtons(variantId);
  }
  function updateHistoryButtons(variantId) {
    const undo = document.getElementById("studio-undo");
    const redo = document.getElementById("studio-redo");
    if (undo) undo.disabled = !historyStack(studioUndo, variantId).length;
    if (redo) redo.disabled = !historyStack(studioRedo, variantId).length;
  }

  async function saveVariantEdit(variantId, updates, status, {record = true} = {}) {
    const variant = currentThumbnailVariants?.variants.find(item => item.variant_id === variantId);
    if (record && variant) {
      const inverse = inverseUpdate(variant, updates);
      if (inverse) {
        studioHistoryLabels.set(inverse, describeEdit(variant, updates));
        const stack = historyStack(studioUndo, variantId);
        stack.push(inverse);
        if (stack.length > 50) stack.shift();
        historyStack(studioRedo, variantId).length = 0;
      }
    }
    const design = variant?.design;
    const structuralKeys = ["preset", "background_mode", "cutout_frame", "subject_outline"];
    const structuralDesign = updates.design && (!design
      || structuralKeys.some(key => updates.design[key] !== design[key])
      || updates.design.layers.some((layer, index) => {
        const before = design.layers[index];
        return !before || ["layer_id", "visible", "cutout", "source_key"].some(key => layer[key] !== before[key]);
      })
      || updates.design.layers.length !== design.layers.length);
    const inPlace = !!variant?.rendered_filename && !updates.preset && !updates.frame_filename && !structuralDesign;
    if (inPlace && updates.design) Object.assign(design, updates.design);
    const jobId = currentJobId;
    const focusAfter = studioEditor.contains(document.activeElement) ? document.activeElement.id : null;
    const body = JSON.stringify(updates);
    if (status) status.textContent = "Saving…";
    studioEditor.querySelector(".studio-preview")?.classList.add("is-rendering");
    try {
      const request = () => fetch(`/api/jobs/${jobId}/thumbnail-variants/${encodeURIComponent(variantId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body,
      });
      const pending = studioEditQueue.then(async () => {
        const response = await request();
        if (!response.ok) {
          const detail = await response.json().catch(() => ({}));
          throw new Error(detail.detail || `HTTP ${response.status}`);
        }
        const result = await response.json();
        if (jobId !== currentJobId) return;
        if (inPlace) {
          const saved = result.variants.find(item => item.variant_id === variantId);
          if (saved) {
            // The renderer may adjust the design (auto-placed text, normalised
            // cutouts); take its version so the canvas box matches the image.
            if (saved.design) Object.assign(design, saved.design);
            Object.assign(variant, {...saved, design});
            refreshStudioPreviewImages(variant);
            // Panels derived from the headline (e.g. the word-highlight chips) must follow it.
            if ("overlay_text" in updates) renderThumbnailStudio();
            else studioEditor.querySelector(".studio-score")?.replaceWith(buildScoreStrip(variant, status));
          }
        } else {
          const {scrollX = 0, scrollY = 0} = window;
          currentThumbnailVariants = result;
          renderThumbnailStudio();
          if (focusAfter) document.getElementById(focusAfter)?.focus({ preventScroll: true });
          window.scrollTo?.(scrollX, scrollY);
        }
      });
      studioEditQueue = pending.catch(() => {});
      await pending.finally(() => studioEditor.querySelector(".studio-preview")?.classList.remove("is-rendering"));
      flashStatus(variantId, "Saved.");
      updateHistoryButtons(variantId);
    } catch (err) {
      if (status) status.textContent = `Could not save (${err.message || err}).`;
    }
  }

  async function regenerateVariant(variantId, status) {
    await flushPendingStudioEdits();
    status.textContent = "Asking for a new version…";
    try {
      const response = await withStudioActivity("Asking for a new version of this option…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variantId)}/regenerate`, {
          method: "POST",
        })
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      currentThumbnailVariants = await response.json();
      renderThumbnailStudio();
      flashStatus(variantId, "New version ready.");
    } catch (err) {
      status.textContent = `Could not regenerate (${err.message || err}).`;
    }
  }

  async function uploadVariantImage(variantId, file, status) {
    await flushPendingStudioEdits();
    status.textContent = "Uploading your photo…";
    const form = new FormData();
    form.append("image", file);
    try {
      const response = await withStudioActivity("Uploading your photo…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variantId)}/upload`, {
          method: "POST",
          body: form,
        })
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      currentThumbnailVariants = await response.json();
      renderThumbnailStudio();
      flashStatus(variantId, "Your photo is now the background.");
    } catch (err) {
      status.textContent = `Could not upload (${err.message || err}).`;
    }
  }

  async function uploadSupportingAsset(variantId, file, status) {
    await flushPendingStudioEdits();
    status.textContent = "Adding image…";
    const form = new FormData();
    form.append("image", file);
    try {
      const response = await withStudioActivity("Adding the image…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variantId)}/assets`, {
          method: "POST",
          body: form,
        })
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      currentThumbnailVariants = await response.json();
      renderThumbnailStudio();
      flashStatus(variantId, "Image added.");
    } catch (err) {
      status.textContent = `Couldn't add the image (${err.message || err}).`;
    }
  }

  async function removeUploadedImage(variantId, filename, description, status) {
    const confirmed = await openConfirmDialog({
      title: description === "reference" ? "Remove this style example?" : "Remove this image?",
      message: description === "reference"
        ? "Removes the example from this project. Colours and layout already applied stay in your design. Use Finish → History to restore an earlier look."
        : `This deletes the ${description} from all 3 options. Any rendered thumbnails are rebuilt without it.`,
      confirmLabel: "Remove",
      danger: true,
    });
    if (!confirmed) return;
    await flushPendingStudioEdits();
    status.textContent = "Removing…";
    try {
      const response = await withStudioActivity("Removing image…", () =>
        fetch(
          `/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variantId)}/assets/${encodeURIComponent(filename)}`,
          { method: "DELETE" }
        )
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      currentThumbnailVariants = await response.json();
      renderThumbnailStudio();
      flashStatus(variantId, "Image removed.");
    } catch (err) {
      status.textContent = `Could not remove image (${err.message || err}).`;
    }
  }

  async function continueThumbnailRendering() {
    await flushPendingStudioEdits();
    const btn = document.getElementById("studio-continue-render");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Rendering…";
    }
    try {
      const response = await withStudioActivity("Rendering thumbnails…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/continue`, { method: "POST" })
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      const data = await response.json();
      currentThumbnailVariants = data.thumbnail_variants || currentThumbnailVariants;
      isAwaitingRender = data.status === "waiting_for_thumbnail_assets";
      renderThumbnailStudio();
    } catch (err) {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Build all 3 previews";
      }
      const status = studioEditor.querySelector(".studio-status");
      if (status) status.textContent = `Couldn't render the thumbnails (${err.message || err}).`;
    }
  }

  async function generateThumbnailPlans() {
    const btn = document.getElementById("studio-generate-thumbnails");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Creating ideas…";
    }
    studioEmptyError = "";
    try {
      const response = await withStudioActivity("Creating thumbnail ideas…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/generate`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ style_intent: thumbnailStyleSelect?.value || "balanced", render: true }),
        })
      );
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      const data = await response.json();
      currentThumbnails = data.thumbnails || null;
      currentThumbnailVariants = data.thumbnail_variants || null;
      currentAiRuntime = data.ai_runtime || currentAiRuntime;
      isAwaitingRender = true;
      renderThumbnailStudio();
    } catch (err) {
      studioEmptyError = `Couldn't create thumbnail ideas (${err.message || err}). Check the video is still in the session folder, then try again.`;
      renderThumbnailStudio();
    }
  }

  async function selectVariantForTest(variantId, status) {
    const result = await openConfirmDialog({
      title: "Mark this as the thumbnail you published?",
      message:
        "Keeps a note on this computer of which option you used, so you can compare later. If you ran a YouTube “Test & Compare”, you can add the result too.",
      confirmLabel: "Save note",
      showInput: true,
      inputLabel: "Test result or note (optional)",
      placeholder: "e.g. Won Test & Compare with 54% watch time share",
    });
    if (result === null) return;
    status.textContent = "Saving…";
    try {
      const response = await fetch(
        `/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variantId)}/select`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ youtube_test_result: result || null }),
        }
      );
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      status.textContent = "Saved — marked as published.";
      setTimeout(() => (status.textContent = ""), 1500);
    } catch (err) {
      status.textContent = `Couldn't save the note (${err.message || err}).`;
    }
  }

  // --- Generic confirm/prompt dialog -------------------------------------
  // Replaces window.confirm()/prompt(): those native dialogs are the only
  // unstyled, unlabeled UI in the app, breaking the custom look everywhere
  // else and giving prompt() no room to explain what it's asking for. This
  // reuses the same focus-trap pattern as the branding modal below.

  const confirmBackdrop = document.getElementById("confirm-backdrop");
  const confirmModal = document.getElementById("confirm-modal");
  const confirmTitle = document.getElementById("confirm-title");
  const confirmMessage = document.getElementById("confirm-message");
  const confirmInputField = document.getElementById("confirm-input-field");
  const confirmInputLabel = document.getElementById("confirm-input-label");
  const confirmInput = document.getElementById("confirm-input");
  const confirmCancelBtn = document.getElementById("confirm-cancel-btn");
  const confirmOkBtn = document.getElementById("confirm-ok-btn");

  function focusableIn(container) {
    return Array.from(
      container.querySelectorAll('a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])')
    ).filter((el) => !el.disabled && el.getAttribute("aria-hidden") !== "true" && el.offsetParent !== null);
  }

  let confirmReturnFocus = null;
  let confirmResolve = null;

  function resolveConfirmDialog(value) {
    confirmBackdrop.hidden = true;
    document.removeEventListener("keydown", trapConfirmTab);
    const resolve = confirmResolve;
    confirmResolve = null;
    if (confirmReturnFocus) confirmReturnFocus.focus();
    if (resolve) resolve(value);
  }

  function trapConfirmTab(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      resolveConfirmDialog(null);
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = focusableIn(confirmModal);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  confirmCancelBtn.addEventListener("click", () => resolveConfirmDialog(null));
  confirmOkBtn.addEventListener("click", () => resolveConfirmDialog(confirmInputField.hidden ? true : confirmInput.value));
  confirmBackdrop.addEventListener("click", (event) => {
    if (event.target === confirmBackdrop) resolveConfirmDialog(null);
  });
  confirmInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      confirmOkBtn.click();
    }
  });

  // Resolves to `true`/`null` for a plain confirm, or the typed string/`null` when showInput is set.
  function openConfirmDialog({
    title,
    message,
    confirmLabel = "OK",
    cancelLabel = "Cancel",
    danger = false,
    showInput = false,
    inputLabel = "Note",
    placeholder = "",
  }) {
    return new Promise((resolve) => {
      confirmReturnFocus = document.activeElement;
      confirmResolve = resolve;
      confirmTitle.textContent = title;
      confirmMessage.textContent = message;
      confirmInputField.hidden = !showInput;
      confirmInputLabel.textContent = inputLabel;
      confirmInput.value = "";
      confirmInput.placeholder = placeholder;
      confirmOkBtn.textContent = confirmLabel;
      confirmOkBtn.className = danger ? "ghost-btn small danger" : "primary-btn small";
      confirmCancelBtn.textContent = cancelLabel;
      confirmBackdrop.hidden = false;
      document.addEventListener("keydown", trapConfirmTab);
      (showInput ? confirmInput : confirmOkBtn).focus();
    });
  }

  // --- Branding presets -------------------------------------------------

  const brandingBtn = document.getElementById("branding-btn");
  const brandingBackdrop = document.getElementById("branding-backdrop");
  const brandingModal = document.getElementById("branding-modal");
  const brandingCancel = document.getElementById("branding-cancel");
  const brandingSave = document.getElementById("branding-save");
  const brandingStatus = document.getElementById("branding-status");
  const brandChannelName = document.getElementById("brand-channel-name");
  const brandAudience = document.getElementById("brand-audience");
  const brandTone = document.getElementById("brand-tone");
  const brandPrimaryColor = document.getElementById("brand-primary-color");
  const brandAccentColor = document.getElementById("brand-accent-color");
  const brandEmphasis = document.getElementById("brand-emphasis");
  const brandTextDensity = document.getElementById("brand-text-density");
  const brandProhibited = document.getElementById("brand-prohibited");

  // Font picker: a single text input with a <datalist> of known font names (bundled
  // default + any the creator has added). Typing filters the browser's native
  // suggestion popup; picking one (or typing an exact name) selects that font.
  // Anything that doesn't match a known name falls back to the bundled default.
  const brandFontInput = document.getElementById("brand-font-input");
  const brandFontList = document.getElementById("brand-font-list");
  const brandFontUpload = document.getElementById("brand-font-upload");
  const brandFontStatus = document.getElementById("brand-font-status");

  const brandLogoUpload = document.getElementById("brand-logo-upload");
  const brandLogoStatus = document.getElementById("brand-logo-status");
  const brandLogoImg = document.getElementById("brand-logo-img");
  const brandLogoEmpty = document.getElementById("brand-logo-empty");
  const brandLogoRemove = document.getElementById("brand-logo-remove");

  let availableFonts = [];

  function fontByName(name) {
    const normalized = (name || "").trim().toLowerCase();
    return availableFonts.find((f) => f.name.toLowerCase() === normalized);
  }

  function selectedFont() {
    return fontByName(brandFontInput.value);
  }

  function updateFontStatus() {
    if (!brandFontInput.value.trim()) {
      brandFontStatus.textContent = "Using the default font.";
    } else if (selectedFont()) {
      brandFontStatus.textContent = "";
    } else {
      brandFontStatus.textContent = "No exact match — pick a suggestion from the list, or the default will be used.";
    }
  }

  function populateFontDatalist() {
    brandFontList.innerHTML = "";
    for (const font of availableFonts) {
      const option = document.createElement("option");
      option.value = font.name;
      brandFontList.appendChild(option);
    }
  }

  async function refreshFonts(selectedName) {
    try {
      const response = await fetch("/api/branding/fonts");
      const data = await response.json();
      availableFonts = data.fonts || [];
      populateFontDatalist();
      if (selectedName !== undefined) brandFontInput.value = selectedName || "";
      updateFontStatus();
    } catch (err) {
      brandFontStatus.textContent = `Could not load fonts (${err.message || err}).`;
    }
  }

  brandFontInput.addEventListener("input", updateFontStatus);

  brandFontUpload.addEventListener("change", async () => {
    const file = brandFontUpload.files?.[0];
    if (!file) return;
    brandFontStatus.textContent = "Adding font…";
    const form = new FormData();
    form.append("font", file);
    try {
      const response = await fetch("/api/branding/fonts", { method: "POST", body: form });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      const data = await response.json();
      availableFonts = data.fonts || [];
      populateFontDatalist();
      const added = availableFonts[availableFonts.length - 1];
      brandFontInput.value = added?.name || "";
      brandFontStatus.textContent = "Font added and selected.";
    } catch (err) {
      brandFontStatus.textContent = `Could not add font (${err.message || err}).`;
    }
    brandFontUpload.value = "";
  });

  function refreshLogoPreview(hasLogo) {
    if (hasLogo) {
      brandLogoImg.src = `/api/branding/logo?t=${Date.now()}`;
      brandLogoImg.alt = "Current channel logo";
      brandLogoImg.hidden = false;
      brandLogoEmpty.hidden = true;
      brandLogoRemove.hidden = false;
    } else {
      brandLogoImg.hidden = true;
      brandLogoImg.removeAttribute("src");
      brandLogoEmpty.hidden = false;
      brandLogoRemove.hidden = true;
    }
  }

  brandLogoUpload.addEventListener("change", async () => {
    const file = brandLogoUpload.files?.[0];
    if (!file) return;
    brandLogoStatus.textContent = "Uploading…";
    const form = new FormData();
    form.append("logo", file);
    try {
      const response = await fetch("/api/branding/logo", { method: "POST", body: form });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      refreshLogoPreview(true);
      brandLogoStatus.textContent = "Logo saved.";
      setTimeout(() => (brandLogoStatus.textContent = ""), 1500);
    } catch (err) {
      brandLogoStatus.textContent = `Could not upload logo (${err.message || err}).`;
    }
    brandLogoUpload.value = "";
  });

  brandLogoRemove.addEventListener("click", async () => {
    brandLogoStatus.textContent = "Removing…";
    try {
      const response = await fetch("/api/branding/logo", { method: "DELETE" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      refreshLogoPreview(false);
      brandLogoStatus.textContent = "";
    } catch (err) {
      brandLogoStatus.textContent = `Could not remove logo (${err.message || err}).`;
    }
  });

  // --- Focus trap for the branding modal ---------------------------------
  // Keeps Tab/Shift+Tab cycling within the modal while it's open, returns
  // focus to whatever opened it on close, and closes on Escape — the
  // baseline behavior expected of any modal dialog.
  let brandingReturnFocus = null;

  function trapBrandingTab(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      closeBrandingModal();
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = focusableIn(brandingModal);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function closeBrandingModal() {
    brandingBackdrop.hidden = true;
    document.removeEventListener("keydown", trapBrandingTab);
    if (brandingReturnFocus) brandingReturnFocus.focus();
  }

  async function openBrandingModal() {
    brandingReturnFocus = document.activeElement;
    brandingBackdrop.hidden = false;
    document.addEventListener("keydown", trapBrandingTab);
    brandChannelName.focus();
    brandingStatus.textContent = "Loading…";
    try {
      const response = await fetch("/api/branding");
      const profile = await response.json();
      brandChannelName.value = profile.channel_name || "";
      brandAudience.value = profile.audience || "";
      brandTone.value = profile.tone || "";
      brandPrimaryColor.value = profile.primary_color || "#111318";
      brandAccentColor.value = profile.accent_color || "#ffffff";
      brandEmphasis.value = profile.emphasis || "balanced";
      brandTextDensity.value = profile.text_density || "balanced";
      brandProhibited.value = (profile.prohibited_phrases || []).join("\n");
      refreshLogoPreview(Boolean(profile.logo_path));
      await refreshFonts(profile.font_path ? profile.font_name : "");
      brandingStatus.textContent = "";
    } catch (err) {
      brandingStatus.textContent = `Could not load branding (${err.message || err}).`;
    }
  }

  brandingBtn.addEventListener("click", openBrandingModal);
  brandingCancel.addEventListener("click", closeBrandingModal);
  brandingBackdrop.addEventListener("click", (event) => {
    if (event.target === brandingBackdrop) closeBrandingModal();
  });

  brandingSave.addEventListener("click", async () => {
    brandingStatus.textContent = "Saving…";
    const font = selectedFont();
    const profile = {
      channel_name: brandChannelName.value.trim(),
      audience: brandAudience.value.trim(),
      tone: brandTone.value.trim(),
      primary_color: brandPrimaryColor.value,
      accent_color: brandAccentColor.value,
      emphasis: brandEmphasis.value,
      text_density: brandTextDensity.value,
      font_path: font ? font.path : null,
      font_name: font ? font.name : "DejaVu Sans Bold (default)",
      prohibited_phrases: brandProhibited.value.split("\n").map((s) => s.trim()).filter(Boolean),
    };
    try {
      const response = await fetch("/api/branding", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(profile),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      brandingStatus.textContent = "Saved.";
      setTimeout(closeBrandingModal, 500);
    } catch (err) {
      brandingStatus.textContent = `Could not save (${err.message || err}).`;
    }
  });

  // --- Live preview + subtitle editor --------------------------------

  let previewLoaded = false;

  function formatTimestamp(seconds) {
    const total = Math.max(0, Math.round(seconds));
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  async function loadPreviewEditor() {
    if (previewLoaded) return; // video/track/transcript don't change while a job is open
    previewLoaded = true;

    previewVideo.querySelectorAll("track").forEach((el) => el.remove());
    previewVideo.src = `/api/jobs/${currentJobId}/video`;
    const track = document.createElement("track");
    track.kind = "subtitles";
    track.label = "Captions";
    track.srclang = "en";
    track.default = true;
    track.src = `/api/jobs/${currentJobId}/files/captions.vtt`;
    previewVideo.appendChild(track);

    editorStatus.textContent = "Loading transcript…";
    try {
      const response = await fetch(`/api/jobs/${currentJobId}/transcript`);
      const data = await response.json();
      renderCueList(data.segments || []);
      editorStatus.textContent = "";
    } catch (err) {
      editorStatus.textContent = `Could not load the transcript (${err.message || err}).`;
    }

    refreshDictionary();
  }

  function renderCueList(segments) {
    cueList.innerHTML = "";
    for (const segment of segments) {
      const li = document.createElement("li");
      li.className = "cue-row";

      const time = document.createElement("button");
      time.type = "button";
      time.className = "cue-time";
      time.textContent = formatTimestamp(segment.start);
      time.title = "Jump to this moment";
      time.setAttribute("aria-label", `Jump to ${formatTimestamp(segment.start)}`);
      time.addEventListener("click", () => {
        previewVideo.currentTime = segment.start;
        previewVideo.play();
      });

      const text = document.createElement("textarea");
      text.className = "cue-text";
      text.rows = 1;
      text.value = segment.text;
      text.dataset.start = segment.start;
      text.dataset.end = segment.end;
      text.setAttribute("aria-label", `Caption text at ${formatTimestamp(segment.start)}`);

      li.appendChild(time);
      li.appendChild(text);
      cueList.appendChild(li);
    }
  }

  function collectSegments() {
    return Array.from(cueList.querySelectorAll(".cue-text")).map((el) => ({
      start: Number(el.dataset.start),
      end: Number(el.dataset.end),
      text: el.value,
    }));
  }

  async function saveTranscript(statusVerb = "Saving…") {
    editorStatus.textContent = statusVerb;
    try {
      const response = await fetch(`/api/jobs/${currentJobId}/transcript`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ segments: collectSegments() }),
      });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || `HTTP ${response.status}`);
      }
      // Captions were re-rendered server-side from the edited text; reload the
      // <track> so the browser picks up the new cues.
      const time = previewVideo.currentTime;
      previewVideo.querySelectorAll("track").forEach((el) => {
        el.src = `/api/jobs/${currentJobId}/files/captions.vtt?t=${Date.now()}`;
      });
      previewVideo.currentTime = time;
      editorStatus.textContent = "Saved.";
      setTimeout(() => (editorStatus.textContent = ""), 1500);
      return true;
    } catch (err) {
      editorStatus.textContent = `Could not save (${err.message || err}).`;
      return false;
    }
  }

  saveTranscriptBtn.addEventListener("click", () => saveTranscript());

  // --- Exact-word, case-insensitive find & replace for a single dictionary entry ---

  function wordRegex(word) {
    const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return new RegExp(`\\b${escaped}\\b`, "gi");
  }

  function replacePreservingCase(match, replacement) {
    if (match.toUpperCase() === match && match.length > 1) return replacement.toUpperCase();
    if (match[0] === match[0].toUpperCase()) return replacement[0].toUpperCase() + replacement.slice(1);
    return replacement;
  }

  function countMatches(word) {
    const regex = wordRegex(word);
    let count = 0;
    for (const el of cueList.querySelectorAll(".cue-text")) {
      count += (el.value.match(regex) || []).length;
    }
    return count;
  }

  function replaceInCueList(wrong, right) {
    const regex = wordRegex(wrong);
    for (const el of cueList.querySelectorAll(".cue-text")) {
      el.value = el.value.replace(regex, (match) => replacePreservingCase(match, right));
    }
  }

  function offerReplacement(wrong, right) {
    const count = countMatches(wrong);
    if (!count || !cueList.children.length) {
      dictionaryOffer.hidden = true;
      return;
    }
    dictionaryOfferText.textContent = `Found ${count} match${count === 1 ? "" : "es"} of "${wrong}" in this video's subtitles — replace with "${right}"?`;
    dictionaryOffer.hidden = false;
    dictionaryOfferYes.onclick = async () => {
      replaceInCueList(wrong, right);
      dictionaryOffer.hidden = true;
      await saveTranscript("Replacing & saving…");
    };
    dictionaryOfferNo.onclick = () => {
      dictionaryOffer.hidden = true;
    };
  }

  applyDictBtn.addEventListener("click", async () => {
    editorStatus.textContent = "Applying dictionary…";
    try {
      const response = await fetch(`/api/jobs/${currentJobId}/transcript/apply-dictionary`, { method: "POST" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      renderCueList(data.segments || []);
      const time = previewVideo.currentTime;
      previewVideo.querySelectorAll("track").forEach((el) => {
        el.src = `/api/jobs/${currentJobId}/files/captions.vtt?t=${Date.now()}`;
      });
      previewVideo.currentTime = time;
      editorStatus.textContent = "Dictionary applied and saved.";
      setTimeout(() => (editorStatus.textContent = ""), 1500);
    } catch (err) {
      editorStatus.textContent = `Could not apply dictionary (${err.message || err}).`;
    }
  });

  async function refreshDictionary() {
    try {
      const response = await fetch("/api/dictionary");
      const data = await response.json();
      renderDictionary(data.corrections || {});
    } catch {
      /* dictionary is optional; ignore load failures */
    }
  }

  function renderDictionary(corrections) {
    dictionaryList.innerHTML = "";
    const entries = Object.entries(corrections).sort(([a], [b]) => a.localeCompare(b));
    if (!entries.length) {
      const li = document.createElement("li");
      li.className = "dictionary-empty";
      li.textContent = "No custom spellings yet.";
      dictionaryList.appendChild(li);
      return;
    }
    for (const [wrong, right] of entries) {
      const li = document.createElement("li");
      const label = document.createElement("span");
      label.textContent = `${wrong} → ${right}`;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "ghost-btn small";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", `Remove custom spelling "${wrong} → ${right}"`);
      remove.addEventListener("click", async () => {
        await fetch(`/api/dictionary/${encodeURIComponent(wrong)}`, { method: "DELETE" });
        refreshDictionary();
      });
      li.appendChild(label);
      li.appendChild(remove);
      dictionaryList.appendChild(li);
    }
  }

  dictionaryForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const wrong = dictWrong.value.trim();
    const right = dictRight.value.trim();
    if (!wrong || !right) return;
    const form = new FormData();
    form.append("wrong", wrong);
    form.append("right", right);
    try {
      const response = await fetch("/api/dictionary", { method: "POST", body: form });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      renderDictionary(data.corrections || {});
      dictionaryForm.reset();
      offerReplacement(wrong, right);
    } catch (err) {
      console.error("Failed to add dictionary entry", err);
    }
  });

  copyBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(viewer.textContent);
      copyBtn.textContent = "Copied!";
      setTimeout(() => (copyBtn.textContent = "Copy"), 1200);
    } catch {
      /* clipboard API unavailable — ignore silently */
    }
  });

  for (const id of ["reset-btn", "reset-btn-2", "reset-btn-3"]) {
    document.getElementById(id).addEventListener("click", resetToUpload);
  }

  const DESIGN_PRESETS = {
    cutout_blur: "Cutout + blur", big_statement: "Big statement", time_later: "Time later", banner_statement: "Banner statement",
    versus: "Versus", diagonal_hero: "Product diagonal",
    natural: "Original photo", editorial: "Headline + photo", focus: "Close-up",
    feature_closeup: "Feature close-up", in_use: "In use", product_detail: "Whole product + detail", test_result: "Test result",
    product_hero: "Product hero", presenter_product: "Person + product", evidence: "Evidence first", comparison: "Two-product comparison",
  };

  function studioSelect(label, options, value) {
    const select = el("select", "studio-select");
    select.setAttribute("aria-label", label);
    for (const [key, text] of options) {
      const option = el("option", null, text);
      option.value = key;
      option.selected = key === value;
      select.appendChild(option);
    }
    return select;
  }

  async function studioRequest(variantId, operation, payload, status, method = "POST", form = null) {
    await flushPendingStudioEdits();
    if (status) status.textContent = "Working…";
    const isRoot = operation === "test-result" || operation === "generate";
    const route = isRoot ? operation : `${encodeURIComponent(variantId)}/${operation}`;
    try {
      const response = await withStudioActivity(operation === "generate" ? "Rescanning video and regenerating thumbnails…" : "Updating the composition…", () => fetch(
        `/api/jobs/${currentJobId}/thumbnail-variants/${route}`, {
          method, ...(form ? { body: form } : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload || {}) }),
        }));
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(typeof error.detail === "string" ? error.detail : "Please check the selected values.");
      }
      const data = await response.json();
      currentThumbnailVariants = data.thumbnail_variants || data;
      if (data.status) isAwaitingRender = data.status === "waiting_for_thumbnail_assets";
      renderThumbnailStudio();
      flashStatus(variantId, "Saved.");
    } catch (error) {
      if (status) status.textContent = error.message;
    }
  }

  function buildCompositionToolbar(variant, pkg) {
    const wrap = el("div", "studio-composition-toolbar");
    const intro = el("div", "studio-workspace-intro");
    intro.hidden = true;
    wrap.appendChild(intro);
    const more = el("details", "studio-generation-menu");
    more.appendChild(el("summary", null, "New ideas & options"));
    more.addEventListener("keydown", event => {
      if (event.key === "Escape") { more.open = false; more.querySelector("summary").focus(); }
    });
    const actions = el("div", "studio-generation-actions");
    const status = el("span", "studio-status"); status.setAttribute("aria-live", "polite");
    const regenerate = ghostButton("Get fresh ideas from the video", async () => {
      regenerate.disabled = true;
      await studioRequest(variant.variant_id, "generate", {
        fixed_title: variant.title, style_intent: variant.style_intent || "balanced", experiment_mode: "thumbnail_only", render: true,
      }, status);
      regenerate.disabled = false;
    });
    regenerate.id = "studio-regenerate-all";
    actions.append(regenerate, el("p", "hint", "Rescans frames, asks the AI for new plans and rebuilds all three. Keeps uploads and archives the current designs. This can take a few minutes."));
    actions.append(ghostButton("Rearrange the existing ideas", () => studioRequest(variant.variant_id, "concepts", {}, status)),
      el("p", "hint", "Uses existing frames and wording. No new AI generation."));
    actions.append(ghostButton("New AI version of this option", () => regenerateVariant(variant.variant_id, status)),
      el("p", "hint", "Changes this option's wording and frame choice. Leaves the other two alone."));
    more.appendChild(actions); wrap.append(more, status);
    return wrap;
  }

  function buildSmallPreviews(variant) {
    const section = el("section", "studio-small-previews");
    section.appendChild(el("h3", "studio-section-heading", "At the size viewers see"));
    const row = el("div", "studio-preview-sizes");
    for (const width of [320, 168]) {
      const figure = el("figure");
      const image = el("img");
      image.src = thumbUrl(variant.rendered_filename.replace(/\.jpg$/i, `-${width}.jpg`), true);
      image.onerror = () => { image.onerror = null; image.src = thumbUrl(variant.rendered_filename, true); };
      image.width = width;
      image.alt = `${variant.design?.concept || "Thumbnail"} at ${width}px wide`;
      figure.append(image, el("figcaption", "hint", `${width}px · ${width === 168 ? "Suggested" : "Feed"}`));
      row.appendChild(figure);
    }
    section.appendChild(row);
    return section;
  }

  function bindLiveAdjustment(input, update) {
    let timer;
    let lastValue;
    const apply = () => {
      clearTimeout(timer);
      if (!input.isConnected || input.value === lastValue) return;
      lastValue = input.value;
      update();
    };
    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(apply, 120);
    });
    input.addEventListener("change", apply);
  }

  function studioSlider(label, id, min, max, step, value, unit, onCommit) {
    const row = el("label", "studio-slider-row");
    const input = el("input");
    input.type = "range";
    Object.assign(input, {min, max, step, value, id});
    const output = el("output", null, `${value}${unit}`);
    input.addEventListener("input", () => { output.textContent = `${input.value}${unit}`; });
    bindLiveAdjustment(input, () => onCommit(Number(input.value)));
    row.append(el("span", null, label), input, output);
    return row;
  }

  function studioSwitch(label, checked, onChange, id) {
    const wrap = el("label", "studio-switch");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = !!checked;
    if (id) input.id = id;
    input.addEventListener("change", () => onChange(input.checked));
    wrap.append(input, el("span", null, label));
    return wrap;
  }

  // The same effect stack for every image layer: cutout, outline, shadow, glow,
  // opacity, plus duplicate-as-cutout and mask refinement.
  // Collapsible inspector group; open/closed state survives re-renders.
  const studioGroupState = new Map();
  function studioGroup(title, key, children, {open = true} = {}) {
    const group = el("details", "studio-group");
    group.open = studioGroupState.has(key) ? studioGroupState.get(key) : open;
    group.dataset.group = key;
    group.addEventListener("toggle", () => studioGroupState.set(key, group.open));
    const summary = el("summary", "studio-group-title", title);
    const body = el("div", "studio-group-body");
    body.append(...children.filter(Boolean));
    group.append(summary, body);
    return group;
  }

  function studioColourInput(label, value, id, onChange) {
    const row = el("label", "studio-colour-row");
    const input = el("input");
    input.type = "color";
    input.value = value;
    input.id = id;
    bindLiveAdjustment(input, () => onChange(input.value));
    row.append(el("span", null, label), input);
    return row;
  }

  // One effect: a switch, and its settings directly underneath while it's on.
  function studioEffect(label, on, id, toggle, settings) {
    const block = el("div", `studio-effect${on ? " is-on" : ""}`);
    block.append(studioSwitch(label, on, toggle, id));
    if (on && settings?.length) {
      const body = el("div", "studio-effect-settings");
      body.append(...settings);
      block.append(body);
    }
    return block;
  }

  // Shared shadow / glow settings for layers and the headline.
  function shadowSettings(style, idPrefix, saveStyle, autoDistance, autoBlur, defaultOpacity = .75) {
    const s = {color: "#000000", opacity: defaultOpacity, blur: null, distance: null, angle: 55, ...(style || {})};
    return [
      studioColourInput("Colour", s.color, `${idPrefix}-colour`, value => saveStyle({...s, color: value})),
      studioSlider("Opacity", `${idPrefix}-opacity`, 0, 100, 5, Math.round(s.opacity * 100), "%", value => saveStyle({...s, opacity: value / 100})),
      studioSlider("Softness", `${idPrefix}-blur`, 0, 60, 1, Math.round(s.blur ?? autoBlur), "px", value => saveStyle({...s, blur: value})),
      studioSlider("Distance", `${idPrefix}-distance`, 0, 80, 1, Math.round(s.distance ?? autoDistance), "px", value => saveStyle({...s, distance: value})),
      studioSlider("Angle", `${idPrefix}-angle`, -180, 180, 5, Math.round(s.angle), "°", value => saveStyle({...s, angle: value})),
    ];
  }

  function glowSettings(style, idPrefix, saveStyle, fallbackColour) {
    const g = {color: "", size: 22, strength: 1, ...(style || {})};
    return [
      studioColourInput("Colour", g.color || fallbackColour, `${idPrefix}-colour`, value => saveStyle({...g, color: value})),
      studioSlider("Size", `${idPrefix}-size`, 2, 80, 1, Math.round(g.size), "px", value => saveStyle({...g, size: value})),
      studioSlider("Strength", `${idPrefix}-strength`, 20, 300, 10, Math.round(g.strength * 100), "%", value => saveStyle({...g, strength: value / 100})),
    ];
  }

  function buildLayerEffects(variant, layer, status) {
    const section = el("section", "studio-section studio-layer-effects");
    const save = changes => saveVariantEdit(variant.variant_id, {design: {...variant.design,
      layers: variant.design.layers.map(item => item.layer_id === layer.layer_id ? {...item, ...changes} : item)}}, status);
    const saveDesign = changes => saveVariantEdit(variant.variant_id, {design: {...variant.design, ...changes}}, status);
    const glowFallback = variant.design.glow_color || variant.design.accent || "#ffd21f";

    // Layer actions first, so they're never buried under settings.
    const actions = el("div", "studio-actions studio-layer-actions");
    const tools = ghostButton(layer.cutout ? "Refine cutout…" : "Cut out…", () => {
      studioLayerSelection.set(`${currentJobId}:${variant.variant_id}`, layer.layer_id);
      activeStudioPanel = "cutout";
      renderThumbnailStudio();
    }, "Cutting out and mask refinement live in the Cutout tab");
    tools.id = `studio-fx-cutout-tools-${layer.layer_id}`;
    const remove = ghostButton("Delete layer", () => saveVariantEdit(variant.variant_id, {design: {...variant.design,
      layers: variant.design.layers.filter(item => item.layer_id !== layer.layer_id)}}, status));
    remove.classList.add("danger");
    remove.id = `studio-fx-delete-${layer.layer_id}`;
    actions.append(tools, remove);
    section.append(actions);

    const effects = [
      studioEffect("Outline", layer.outline, `studio-fx-outline-${layer.layer_id}`, value => save({outline: value}), [
        studioColourInput("Colour (all cutouts)", variant.design.outline_color || "#ffffff", "studio-outline-colour", value => saveDesign({outline_color: value})),
        studioSlider("Thickness", "studio-outline-width", 1, 16, 1, variant.design.outline_width ?? 5, "px", value => saveDesign({outline_width: value})),
      ]),
      studioEffect("Drop shadow", layer.shadow, `studio-fx-shadow-${layer.layer_id}`, value => save({shadow: value}),
        shadowSettings(layer.shadow_style, `studio-fx-shadow-${layer.layer_id}`, style => save({shadow_style: style}), 17, 14)),
      studioEffect("Glow", layer.glow, `studio-fx-glow-${layer.layer_id}`, value => save({glow: value}),
        glowSettings(layer.glow_style, `studio-fx-glow-${layer.layer_id}`, style => save({glow_style: style}), glowFallback)),
    ];
    section.append(studioGroup("Effects", "layer-effects", effects));
    section.append(studioGroup("Transform", "layer-transform", [
      studioSlider("Opacity", `studio-fx-opacity-${layer.layer_id}`, 10, 100, 5, Math.round((layer.opacity ?? 1) * 100), "%", value => save({opacity: value / 100})),
      studioSlider("Rotate", `studio-fx-rotation-${layer.layer_id}`, -45, 45, 1, layer.rotation || 0, "°", value => save({rotation: value})),
    ]));
    return section;
  }

  function buildTextEffects(variant, status) {
    const section = el("section", "studio-section studio-text-effects");
    if (!variant.design) return section;
    const design = variant.design;
    const save = changes => saveVariantEdit(variant.variant_id, {design: {...variant.design, ...changes}}, status);
    const glowFallback = design.glow_color || design.accent || "#ffd21f";
    const hasEmphasis = (design.text_emphasis || []).length > 0;
    const effects = [
      studioSwitch("Gradient on highlighted words", design.text_gradient, value => save({text_gradient: value}), "studio-text-gradient"),
      studioSwitch("Underline swoosh", design.text_underline, value => save({text_underline: value}), "studio-text-underline"),
      studioSwitch("Small set-up, big punchline", design.text_hierarchy, value => save({text_hierarchy: value}), "studio-text-hierarchy"),
      // Only meaningful when no words are highlighted (highlights replace it).
      hasEmphasis ? null : studioSwitch("Accent the first line",
        design.text_accent_first_line ?? !("text_color" in (design.reference_style || {})),
        value => save({text_accent_first_line: value}), "studio-text-accent-first"),
      studioEffect("Drop shadow", design.text_shadow, "studio-text-shadow", value => save({text_shadow: value}),
        shadowSettings(design.text_shadow_style, "studio-text-shadow", style => save({text_shadow_style: style}), 12, 8, .85)),
      studioEffect("Glow", design.text_glow, "studio-text-glow", value => save({text_glow: value}),
        glowSettings(design.text_glow_style, "studio-text-glow", style => save({text_glow_style: style}), glowFallback)),
    ];
    section.append(studioGroup("Effects", "text-effects", effects));
    return section;
  }

  // The one place to cut things out. Every cutout is a layer, so outline,
  // shadow, glow and opacity work the same however it was made.
  function buildCutoutPanel(variant, viewKey, status) {
    const wrap = el("div", "studio-cutout-panel");
    const layers = (variant.design?.layers || []).filter(layer => layer.visible);
    const saveLayer = (id, changes) => saveVariantEdit(variant.variant_id, {design: {...variant.design,
      layers: variant.design.layers.map(layer => layer.layer_id === id ? {...layer, ...changes} : layer)}}, status);
    const create = el("section", "studio-section");
    create.append(el("h3", null, "Cut out"));
    const subjectLayer = layers.find(layer => layer.cutout && layer.layer_id.startsWith("subject-"));
    if (subjectLayer) {
      create.append(el("p", "hint", "Your subject is already its own cutout layer below — select it to refine or style it."));
    } else if (variant.frame_filename) {
      const button = ghostButton("Cut out subject → new layer", () => {
        studioRequest(variant.variant_id, "refine", {action: "cut_out_subject_layer"}, status);
      }, "Keeps the photo as the background and adds the person (and what they hold) as a separate layer");
      button.id = "studio-cut-out-subject";
      button.classList.add("primary-soft");
      create.append(button, el("p", "hint", "Then darken or blur the background, and style the cutout on its own."));
    } else {
      create.append(el("p", "hint", "Choose a video frame or photo first."));
    }
    wrap.append(create);
    if (layers.length) {
      const list = el("section", "studio-section");
      list.append(el("h3", null, "Image layers"));
      const selectedId = studioLayerSelection.get(viewKey);
      for (const layer of [...layers].reverse()) {
        const row = el("div", `studio-cutout-row${layer.layer_id === selectedId ? " selected" : ""}`);
        const name = ghostButton(layer.role === "scene" ? "Photo" : layer.role, () => {
          studioLayerSelection.set(viewKey, layer.layer_id);
          renderThumbnailStudio();
        });
        name.classList.add("studio-layer-name");
        row.append(name, studioSwitch("Cut out", layer.cutout, value => saveLayer(layer.layer_id, {cutout: value}),
          `studio-cutout-toggle-${layer.layer_id}`));
        list.append(row);
        if (layer.layer_id === selectedId || (!selectedId && layer === layers[layers.length - 1])) {
          const actions = el("div", "studio-actions");
          if (layer.cutout) actions.append(ghostButton("Refine mask", () => openCutoutEditor(variant, layer.source_key),
            "Paint to keep or remove parts of the cutout"));
          const duplicate = ghostButton("Duplicate as cutout", () => studioRequest(variant.variant_id, "refine",
            {action: "duplicate_as_cutout", layer_id: layer.layer_id}, status), "Keep this layer and add a cut-out copy above it");
          duplicate.id = `studio-cutout-duplicate-${layer.layer_id}`;
          actions.append(duplicate);
          list.append(actions);
        }
      }
      wrap.append(list);
    }
    wrap.append(el("p", "hint", "Outline, shadow and glow (and their colours) are under the layer's Appearance once it's cut out."))
    return wrap;
  }

  function buildTextAppearance(variant, status) {
    const controls = el("div", "studio-control-stack");
    if (!variant.design) return controls;
    const styleBox = el("div", "studio-control-stack");
    const colourBox = el("div", "studio-swatch-grid");
    const sizeBox = el("div", "studio-control-stack");
    const save = changes => saveVariantEdit(variant.variant_id, {design: {...variant.design, ...changes}}, status);
    const field = (label, input) => {
      const row = el("label", "studio-control-label", label);
      row.append(input);
      styleBox.append(row);
    };
    const selectField = (key, label, options, selected) => {
      const select = studioSelect(label, options, selected);
      select.addEventListener("change", () => save({[key]: select.value}));
      field(label, select);
      return select;
    };
    const fonts = [["", "Default (Anton)"], ...availableFonts.filter(font => !font.is_default).map(font => [font.name, font.name])];
    const selectedFont = variant.design.text_font || "";
    if (selectedFont && !fonts.some(([name]) => name === selectedFont)) fonts.push([selectedFont, selectedFont]);
    const fontSelect = selectField("text_font", "Font", fonts, selectedFont);
    // Add your own font right here (saved to your local font library).
    const upload = el("label", "ghost-btn small studio-font-upload", "Add font…");
    const fileInput = el("input");
    fileInput.type = "file";
    fileInput.accept = ".ttf,.otf,.ttc";
    fileInput.hidden = true;
    fileInput.id = "studio-font-upload";
    upload.append(fileInput);
    fileInput.addEventListener("change", async () => {
      const file = fileInput.files?.[0];
      if (!file) return;
      const form = new FormData();
      form.append("font", file);
      status.textContent = "Adding font…";
      try {
        const response = await fetch("/api/branding/fonts", {method: "POST", body: form});
        if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || `HTTP ${response.status}`);
        const data = await response.json();
        const added = (data.fonts || []).find(font => font.path && font.path.endsWith(file.name)) || (data.fonts || []).at(-1);
        if (added) save({text_font: added.name});
      } catch (error) {
        status.textContent = `Could not add font (${error.message || error}).`;
      }
    });
    fontSelect.closest("label")?.append(upload);
    fetch("/api/branding/fonts").then(response => response.json()).then(data => {
      for (const font of (data.fonts || []).filter(font => !font.is_default)) {
        if ([...fontSelect.options].some(option => option.value === font.name)) continue;
        const option = el("option", null, font.name);
        option.value = font.name;
        fontSelect.append(option);
      }
    }).catch(() => {});
    selectField("text_case", "Letter case", [["original", "Original case"], ["uppercase", "Uppercase"]], variant.design.text_case);
    selectField("text_style", "Text treatment", [["outline", "Outline"], ["banner", "Colour blocks"], ["panel", "Dark strips"], ["plain", "Plain"]], variant.design.text_style);
    selectField("text_align", "Alignment", [["left", "Left"], ["center", "Centre"], ["right", "Right"]], variant.design.text_align || "left");
    const colours = colourBox;
    for (const [key, label, fallback] of [["text_color", "Text", "#ffffff"], ["accent", "Highlight", "#ffdb45"],
      ["accent_2", "Gradient end", "#ff7a00"], ["text_outline_color", "Outline", "#07090d"], ["text_panel_color", "Blocks", "#000000"]]) {
      const input = el("input");
      input.type = "color";
      input.value = variant.design[key] || fallback;
      bindLiveAdjustment(input, () => save({[key]: input.value}));
      const row = el("label", "studio-colour-row");
      row.append(el("span", null, label), input);
      colours.append(row);
    }
    const checkbox = (label, checked, change) => {
      const input = el("input");
      input.type = "checkbox";
      input.checked = checked;
      input.addEventListener("change", () => change(input.checked));
      const row = el("label", "studio-switch");
      row.append(input, el("span", null, label));
      sizeBox.append(row);
      return input;
    };
    for (const [key, label, min, max, step, fallback] of [
      ["text_scale", "Text size", .6, 1.5, .05, 1],
      ["text_outline_width", "Outline", 0, 24, 1, 4],
      ["text_line_spacing", "Line spacing", .8, 2, .05, 1.18],
    ]) {
      const input = el("input");
      input.type = "range";
      Object.assign(input, {min, max, step, value: variant.design[key] ?? fallback});
      const value = el("output", null, variant.design[key] == null && key === "text_outline_width" ? "Auto" : input.value);
      input.addEventListener("input", () => { value.textContent = input.value; });
      bindLiveAdjustment(input, () => save({[key]: Number(input.value)}));
      const row = el("label", "studio-slider-row");
      row.append(el("span", null, label), input, value);
      sizeBox.append(row);
    }
    sizeBox.append(studioSlider("Tilt", "studio-text-rotation", -15, 15, 1, variant.design.text_rotation || 0, "°",
      value => save({text_rotation: value})));
    const autoPlacement = checkbox("Automatically avoid subject overlap", variant.design.auto_text_placement !== false,
      checked => save({auto_text_placement: checked}));
    autoPlacement.dataset.textAutoPlacement = "true";
    const bounds = el("div", "studio-crop-grid");
    const fields = {};
    for (const [key, label] of [["x", "Left"], ["y", "Top"], ["width", "Width"], ["height", "Height"]]) {
      const input = el("input");
      input.type = "number";
      Object.assign(input, {min: 0, max: 100, step: .1, value: Math.round((variant.design.text_bounds?.[key] ?? 0) * 1000) / 10});
      const row = el("label", "studio-control-label", `${label} (%)`);
      row.append(input);
      bounds.append(row);
      fields[key] = input;
    }
    const updatePosition = commit => {
      const box = Object.fromEntries(Object.entries(fields).map(([key, input]) => [
        key, input.value.trim() === "" ? NaN : Number(input.value) / 100,
      ]));
      if (Object.values(box).some(value => !Number.isFinite(value))
        || box.x < 0 || box.y < 0 || box.width <= 0 || box.height <= 0
        || box.x + box.width > 1.00001 || box.y + box.height > 1.00001) {
        if (commit) status.textContent = "Keep the text box inside the thumbnail.";
        return;
      }
      if (commit) autoPlacement.checked = false;
      const preview = studioEditor.querySelector(".studio-preview");
      if (preview && studioEditor.querySelector(".studio-transform-box") && variant.overlay_text) {
        preview.dispatchEvent(new CustomEvent("studio-text-position", {detail: {rect: box, save: commit}}));
      } else if (commit) {
        save({text_bounds: box, auto_text_placement: false});
      }
    };
    for (const [key, input] of Object.entries(fields)) {
      input.dataset.textBound = key;
      input.addEventListener("input", () => updatePosition(false));
      input.addEventListener("change", () => updatePosition(true));
    }
    const exact = el("details", "studio-subgroup");
    exact.append(el("summary", null, "Exact position (%)"), bounds);
    sizeBox.append(exact);
    styleBox.append(buildStyleSection(variant, status));
    const section = el("section", "studio-section studio-text-appearance");
    section.append(
      studioGroup("Style", "text-style", [styleBox]),
      studioGroup("Colours", "text-colours", [colourBox]),
      studioGroup("Size & position", "text-size", [sizeBox]),
    );
    return section;
  }

  // Real renders of this option in each template (cached per picture + headline).
  const studioTemplatePreviews = new Map();
  let studioPreviewRequest = null;
  async function loadTemplatePreviews(variant, section) {
    const key = `${currentJobId}:${variant.variant_id}:${variant.frame_filename}:${variant.overlay_text}`;
    const apply = previews => {
      for (const item of previews) {
        const mini = section.querySelector(`#studio-layout-${item.preset} .studio-layout-mini`);
        if (!mini || mini.querySelector("img")) continue;
        const image = el("img", "studio-layout-real");
        image.src = thumbUrl(item.filename);
        image.alt = "";
        mini.replaceChildren(image);
        mini.classList.add("has-real");
      }
    };
    if (studioTemplatePreviews.has(key)) return apply(studioTemplatePreviews.get(key));
    // One preview batch at a time: a newer picture/headline cancels the old
    // request, and the same one is never asked for twice while in flight.
    if (studioPreviewRequest?.key === key) return;
    studioPreviewRequest?.controller.abort();
    const controller = new AbortController();
    studioPreviewRequest = {key, controller};
    section.classList.add("is-loading-previews");
    try {
      await new Promise(resolve => setTimeout(resolve, 600));  // let rapid frame clicks settle first
      if (controller.signal.aborted) return;
      const response = await fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variant.variant_id)}/template-previews`,
        {method: "POST", signal: controller.signal});
      if (!response.ok) return;
      const data = await response.json();
      studioTemplatePreviews.set(key, data.previews || []);
      if (section.isConnected) apply(data.previews || []);
    } catch {
      // Diagrams stay as the fallback (also when a newer request replaced this one).
    } finally {
      section.classList.remove("is-loading-previews");
      if (studioPreviewRequest?.key === key) studioPreviewRequest = null;
    }
  }

  function buildCompositionControls(variant, status, tool) {
    const section = el("section", "studio-section studio-composition");
    if (tool === "templates") {
      setTimeout(() => loadTemplatePreviews(variant, section), 0);
      section.appendChild(el("h3", "studio-section-heading", "Templates"));
      const choices = el("div", "studio-layout-choices");
      choices.setAttribute("role", "radiogroup"); choices.setAttribute("aria-label", "Thumbnail templates");
      const available = variant.available_presets || ["natural", "editorial", "focus"];
      const recommended = variant.recommended_preset && available.includes(variant.recommended_preset) ? variant.recommended_preset
        : ["feature_closeup", "in_use", "product_detail", "test_result"].includes(variant.design?.preset) ? variant.design.preset
        : available.includes("comparison") ? "comparison"
        : available.includes("evidence") ? "evidence"
        : available.includes("presenter_product") && variant.frame_filename ? "presenter_product"
        : available.includes("product_hero") ? "product_hero"
        : variant.overlay_text?.trim() ? "editorial" : "natural";
      const descriptions = { natural: "Keep the scene", cutout_blur: "Sharp subject, softer background", editorial: "Picture beside bold wording",
        focus: "Bring the subject closer", product_hero: "Make the product the star", presenter_product: "You and the product",
        feature_closeup: "Show the feature up close", in_use: "Show the actual demonstration",
        product_detail: "Show the whole product and a detail", test_result: "Lead with a measured result",
        evidence: "Lead with a result or screenshot", comparison: "Show both products",
        big_statement: "Cut-out you + huge two-tone headline", time_later: "“2 weeks later” on bold colour blocks",
        banner_statement: "Short statement on tilted colour blocks", versus: "Two items with a big VS badge",
        diagonal_hero: "The product large and angled" };
      for (const key of ["big_statement", "time_later", "banner_statement", "versus", "diagonal_hero", "natural", "cutout_blur", "editorial", "focus", "product_hero", "presenter_product", "evidence", "comparison", "feature_closeup", "in_use", "product_detail", "test_result"].filter(key => available.includes(key))) {
        const selected = (variant.design?.preset || "natural") === key;
        const choice = el("button", `studio-layout-choice${selected ? " selected" : ""}`);
        choice.id = `studio-layout-${key}`; choice.type = "button"; choice.setAttribute("role", "radio"); choice.setAttribute("aria-checked", String(selected));
        choice.tabIndex = selected ? 0 : -1;
        const miniature = el("span", `studio-layout-mini ${key}`); miniature.setAttribute("aria-hidden", "true");
        miniature.append(el("span", "mini-subject"), el("span", "mini-copy", key === "versus" ? "VS" : "Aa"));
        const copy = el("span", "studio-layout-copy");
        copy.append(el("strong", null, DESIGN_PRESETS[key] || key), el("small", null, `${key === recommended ? "Suggested · " : ""}${descriptions[key] || ""}`));
        choice.append(miniature, copy);
        choice.addEventListener("click", () => { if (!selected) saveVariantEdit(variant.variant_id, { preset: key }, status); });
        choice.addEventListener("keydown", event => {
          const moves = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
          if (!(event.key in moves)) return;
          event.preventDefault();
          const buttons = [...choices.querySelectorAll("button")];
          const next = buttons[(buttons.indexOf(choice) + moves[event.key] + buttons.length) % buttons.length];
          next.focus(); next.click();
        });
        choices.appendChild(choice);
      }
      section.appendChild(choices);
      section.appendChild(el("p", "hint", "More product layouts appear when you add photos in Picture. Comparison layouts also need a comparison title."));
      return section;
    }
    const advanced = el("section", "studio-composition-advanced");
    advanced.appendChild(el("h3", null, "Add an image layer"));
    if (tool !== "layers") section.appendChild(advanced);
    if (variant.design && variant.design.layers.length < 8) {
      const assets = (variant.source_assets?.uploaded_assets || []).filter(asset => asset.role !== "reference");
      const options = [["", "Choose an image…"], ...(variant.frame_filename ? [["frame", "Current photo"]] : []),
        ...assets.map(asset => [fileBasename(asset.path), asset.original_filename || fileBasename(asset.path)])];
      if (options.length > 1) {
        const source = studioSelect("Image to add", options, "");
        const row = el("div", "studio-actions");
        row.append(source, ghostButton("Add image layer", () => {
          if (!source.value) return;
          const layer = {layer_id: `image-${Date.now()}`, role: "image", source_key: source.value,
            bounds: {x: .25, y: .25, width: .5, height: .5}, cutout: false};
          saveVariantEdit(variant.variant_id, {design: {...variant.design, layers: [...variant.design.layers, layer]}}, status);
        }));
        advanced.append(row);
      }
    }
    if (!variant.design?.layers.length) {
      if (variant.frame_filename) {
        advanced.append(ghostButton("Edit main photo as a layer",
          () => studioRequest(variant.variant_id, "refine", {action: "edit_main_photo"}, status)));
      } else {
        advanced.append(el("p", "hint", "Choose a photo in Picture to edit its layer."));
      }
    }
    if (tool === "add-image") return section;
    if (variant.design) {
      const selection = studioLayerSelection.get(currentJobId + ":" + variant.variant_id);
      const selected = variant.design.layers.find(layer => layer.layer_id === selection);
      for (const layer of selected ? [selected] : variant.design.layers) {
        const details = el("section", "studio-layer-controls");
        details.append(el("h4", "studio-subheading", "Source & crop"));
        const sources = [["frame", "Selected video frame / photo"], ...(variant.source_assets?.uploaded_assets || [])
          .filter(asset => asset.role !== "reference").map(asset => [fileBasename(asset.path), `${asset.role}: ${asset.original_filename || fileBasename(asset.path)}`])];
        const source = studioSelect(`${layer.role} source image`, sources, layer.source_key);
        source.addEventListener("change", () => saveVariantEdit(variant.variant_id, { design: {
          ...variant.design, layers: variant.design.layers.map(item => item.layer_id === layer.layer_id ? { ...item, source_key: source.value } : item),
        } }, status));
        const sourceLabel = el("label", "studio-control-label", "Source image");
        sourceLabel.append(source);
        details.append(sourceLabel);
        const layerAction = (action, label) => ghostButton(label, () => {
          const current = variant.design.layers.find(item => item.layer_id === layer.layer_id);
          const offset = {left: [-.03, 0], right: [.03, 0], up: [0, -.03], down: [0, .03]}[action];
          const scale = action === "larger" ? 1.1 : action === "smaller" ? 1 / 1.1 : null;
          if (!offset && scale === null) return studioRequest(variant.variant_id, "refine", {action, layer_id: layer.layer_id}, status);
          const box = current.bounds;
          const width = Math.min(1, box.width * (scale ?? 1)), height = Math.min(1, box.height * (scale ?? 1));
          const bounds = {width, height,
            x: Math.max(0, Math.min(1-width, box.x + (box.width-width)/2 + (offset?.[0] ?? 0))),
            y: Math.max(0, Math.min(1-height, box.y + (box.height-height)/2 + (offset?.[1] ?? 0)))};
          return saveVariantEdit(variant.variant_id, {design: {...variant.design, layers: variant.design.layers.map(item =>
            item.layer_id === layer.layer_id ? {...item, bounds, backdrop_bounds: item.backdrop_bounds || (item.cutout ? box : null)} : item),
          }}, status);
        });
        const group = (title, buttons) => {
          const row = el("div", "studio-layer-group");
          const label = el("span", "studio-layer-label", title);
          const controls = el("div", "studio-layer-buttons");
          controls.setAttribute("role", "group");
          controls.setAttribute("aria-label", title);
          controls.append(...buttons);
          row.append(label, controls);
          return row;
        };
        const placement = el("div", "studio-layer-placement");
        // Move/size live on the canvas handles; only Fit has no direct-manipulation equivalent.
        const fitLabel = el("label", "studio-control-label", "Fit");
        const fit = studioSelect("Layer fit", [["cover", "Fill area"], ["contain", "Fit whole image"]], layer.fit);
        fit.addEventListener("change", () => saveVariantEdit(variant.variant_id, {design: {
          ...variant.design,
          layers: variant.design.layers.map(item => item.layer_id === layer.layer_id ? {...item, fit: fit.value} : item),
        }}, status));
        fitLabel.append(fit);
        placement.append(fitLabel);
        details.append(placement);
        // Visibility, order and cutout tools live in the Layers panel and Layer section.

        const crop = el("div", "studio-layer-crop");
        crop.appendChild(el("h4", "studio-subheading", "Crop"));
        const cropGrid = el("div", "studio-crop-grid");
        const cropInputs = {};
        const cropValues = { left: layer.source_crop.x, top: layer.source_crop.y,
          right: Math.max(0, 1 - layer.source_crop.x - layer.source_crop.width),
          bottom: Math.max(0, 1 - layer.source_crop.y - layer.source_crop.height) };
        for (const key of ["left", "right", "top", "bottom"]) {
          const label = el("label", null, `${key[0].toUpperCase() + key.slice(1)} (%)`);
          const input = el("input");
          input.type = "number"; input.min = "0"; input.max = "99"; input.step = ".01";
          input.value = Math.round(cropValues[key] * 10000) / 100;
          input.setAttribute("aria-label", `${layer.role} crop ${key} percent`);
          cropInputs[key] = input;
          label.appendChild(input); cropGrid.appendChild(label);
        }
        crop.append(cropGrid);
        const updateCrop = () => {
          const values = Object.fromEntries(Object.entries(cropInputs).map(([key, input]) => [key, input.value === "" ? NaN : Number(input.value) / 100]));
          if (values.left + values.right >= 1 || values.top + values.bottom >= 1 || Object.values(values).some(value => !Number.isFinite(value) || value < 0)) {
            status.textContent = "Keep some of the photo visible: opposite crop edges must add up to less than 100%.";
            return;
          }
          saveVariantEdit(variant.variant_id, { design: {
            ...variant.design, layers: variant.design.layers.map(item => item.layer_id === layer.layer_id ? {
              ...item, source_crop: { x: values.left, y: values.top, width: 1 - values.left - values.right, height: 1 - values.top - values.bottom },
            } : item),
          } }, status);
        };
        for (const input of Object.values(cropInputs)) bindLiveAdjustment(input, updateCrop);
        const asset = (variant.source_assets?.uploaded_assets || []).find(item => fileBasename(item.path) === layer.source_key);
        const parent = asset?.path.split(/[\\/]/).at(-2);
        const filename = layer.source_key === "frame" ? variant.frame_filename
          : (["assets", "uploads"].includes(parent) ? parent + "/" : "") + layer.source_key;
        if (filename) {
          const viewport = el("div", "studio-crop-viewport");
          const image = el("img");
          image.alt = "";
          image.draggable = false;
          image.src = thumbUrl(filename);
          const windowBox = el("button", "studio-crop-window");
          windowBox.type = "button";
          windowBox.setAttribute("aria-label", "Move crop window");
          viewport.append(image, windowBox);
          const zoom = el("input");
          zoom.type = "range";
          Object.assign(zoom, {min: 100, max: 600, step: 1});
          const readCrop = () => {
            const read = edge => Number(cropInputs[edge].value) / 100;
            return {x: read("left"), y: read("top"), width: 1-read("left")-read("right"),
              height: 1-read("top")-read("bottom")};
          };
          const drawWindow = () => {
            const rect = readCrop();
            if (rect.width <= 0 || rect.height <= 0) return;
            Object.assign(windowBox.style, {left: rect.x*100 + "%", top: rect.y*100 + "%",
              width: rect.width*100 + "%", height: rect.height*100 + "%"});
            zoom.value = String(Math.round(100 / Math.max(rect.width, rect.height)));
          };
          const writeCrop = ({x, y, width, height}) => {
            const edges = {left: x, top: y, right: 1-x-width, bottom: 1-y-height};
            for (const [edge, value] of Object.entries(edges)) cropInputs[edge].value = String(Math.round(Math.max(0, value)*10000)/100);
            drawWindow();
          };
          const pan = (rect, dx, dy) => ({...rect,
            x: Math.max(0, Math.min(1-rect.width, rect.x+dx)),
            y: Math.max(0, Math.min(1-rect.height, rect.y+dy))});
          let drag, pendingPan;
          windowBox.addEventListener("pointerdown", event => {
            if (event.button !== 0) return;
            drag = {x: event.clientX, y: event.clientY, rect: readCrop(), view: viewport.getBoundingClientRect()};
            windowBox.setPointerCapture(event.pointerId);
          });
          windowBox.addEventListener("pointermove", event => {
            if (!drag) return;
            writeCrop(pan(drag.rect, (event.clientX-drag.x)/drag.view.width, (event.clientY-drag.y)/drag.view.height));
            clearTimeout(pendingPan);
            pendingPan = setTimeout(updateCrop, 120);
          });
          const finishPan = () => {
            if (!drag) return;
            drag = null;
            clearTimeout(pendingPan);
            updateCrop();
          };
          windowBox.addEventListener("pointerup", finishPan);
          windowBox.addEventListener("pointercancel", finishPan);
          windowBox.addEventListener("keydown", event => {
            const direction = {ArrowLeft: [-1,0], ArrowRight: [1,0], ArrowUp: [0,-1], ArrowDown: [0,1]}[event.key];
            if (!direction) return;
            event.preventDefault();
            writeCrop(pan(readCrop(), direction[0]*.01, direction[1]*.01));
            updateCrop();
          });
          zoom.addEventListener("input", () => {
            const rect = readCrop();
            if (rect.width <= 0 || rect.height <= 0) return;
            const factor = 100 / (Number(zoom.value) * Math.max(rect.width, rect.height));
            const width = rect.width*factor, height = rect.height*factor;
            writeCrop(pan({...rect, width, height}, (rect.width-width)/2, (rect.height-height)/2));
          });
          bindLiveAdjustment(zoom, updateCrop);
          for (const input of Object.values(cropInputs)) input.addEventListener("input", drawWindow);
          const label = el("label", "studio-control-label", "Zoom");
          label.append(zoom);
          crop.insertBefore(viewport, cropGrid);
          crop.insertBefore(label, cropGrid);
          drawWindow();
        }
        details.appendChild(crop);
        (tool === "layers" ? section : advanced).appendChild(details);
      }
    }
    return section;
  }

  function buildStyleReferenceSection(variant, status) {
    const section = el("div", "studio-reference-content");
    const reference = el("label", "ghost-btn small studio-reference-upload", "Upload an example…");
    reference.tabIndex = 0;
    reference.setAttribute("role", "button");
    const file = el("input");
    file.type = "file";
    file.accept = "image/png,image/jpeg";
    file.hidden = true;
    reference.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); file.click(); }
    });
    file.addEventListener("change", () => {
      if (!file.files[0]) return;
      const form = new FormData();
      form.append("image", file.files[0]);
      studioRequest(variant.variant_id, "reference", null, status, "POST", form);
    });
    reference.appendChild(file);
    section.append(reference, el("p", "hint", "Use a thumbnail you like to guide colours and, when supported, layout and lettering. Your own photos and wording stay in the design."));
    if (variant.design?.reference_key) {
      section.appendChild(el("p", "studio-reference-applied", variant.design.reference_style?.method === "local_vision"
        ? "Matched supported colours, headline position, alignment and lettering. Review the preview below." : "Colour match only: a local vision model is needed to read text layout. Choose a layout and lettering in Style."));
    }
    const references = (currentThumbnailVariants.uploaded_assets || []).filter(asset => asset.role === "reference");
    for (const asset of references) {
      const row = el("div", "studio-reference-row");
      const image = el("img"); image.src = thumbUrl(`references/${fileBasename(asset.path)}`); image.alt = asset.original_filename || "Reference";
      row.append(image, el("span", "hint", asset.original_filename || "Reference"),
        ghostButton("Remove", () => removeUploadedImage(variant.variant_id, fileBasename(asset.path), "reference", status)));
      section.appendChild(row);
    }
    if (references.length) section.appendChild(el("p", "hint", "Removing an example keeps the styling already applied. Use Finish → History to restore an earlier design."));
    return studioDisclosure("Match a look (optional)", section);
  }

  function buildVersionHistory(variant, status) {
    const wrap = el("div");
    if (variant.history?.length) {
      wrap.appendChild(el("p", "hint", "Restore the picture, wording and layout from a previous edit."));
      const versions = studioSelect("Saved version", [["", "Choose an earlier version…"], ...variant.history.slice().reverse().map(item => [String(item.index), `${item.index + 1}. ${item.label}`])], "");
      versions.addEventListener("change", () => { if (versions.value !== "") studioRequest(variant.variant_id, "restore", { index: Number(versions.value) }, status); });
      wrap.appendChild(versions);
    } else wrap.appendChild(el("p", "hint", "Your edits will appear here as you work."));
    return studioDisclosure("Saved versions", wrap);
  }

  function studioIssues(variant) {
    return (variant.design_checks || []).filter(check => check.status === "review" && !["promise", "foreground", "hierarchy"].includes(check.key)
      && !(check.key === "legibility" && !variant.overlay_text?.trim()));
  }

  function buildDesignReview(variant) {
    const section = el("section", "studio-section studio-finish");
    const issues = studioIssues(variant);
    section.appendChild(el("h3", "studio-section-heading", "Check before downloading"));
    if (issues.length) {
      const box = el("div", "studio-real-issues");
      box.appendChild(el("strong", null, `${issues.length} ${issues.length === 1 ? "thing" : "things"} to review`));
      const list = el("ul");
      for (const check of issues) list.appendChild(el("li", null, check.detail));
      box.appendChild(list); section.appendChild(box);
    } else section.appendChild(el("p", "studio-review-clear", variant.rendered_filename
      ? "No automatic layout issues flagged. Give the finished image a final look."
      : "Build your previews to check the finished images."));
    const actions = el("div", "studio-actions");
    actions.appendChild(ghostButton("See it in a YouTube-style feed", () => openFeedPreview(variant)));
    if (variant.rendered_filename) {
      const all = el("a", "ghost-btn small", "Download all 3 + test notes");
      all.href = `/api/jobs/${currentJobId}/thumbnail-variants/download-all`; all.setAttribute("download", "thumbnails.zip");
      actions.appendChild(all);
    }
    section.appendChild(actions);
    const checklist = el("ul", "studio-publishing-checklist");
    for (const item of ["The subject and words are clear at small size.", "The picture and title match what the video delivers.", "Cutout edges look clean, and important objects are visible."]) checklist.appendChild(el("li", null, item));
    section.appendChild(studioDisclosure("Final publishing checklist", checklist));
    const testing = el("div", "studio-test-notes");
    testing.appendChild(el("p", "hint", "After publishing, keep a local note of the image you used or the result of a YouTube A/B test."));
    testing.appendChild(ghostButton("Record a test result", () => openTestResultDialog(variant)));
    testing.appendChild(ghostButton("Mark this as published", () => selectVariantForTest(variant.variant_id, studioEditor.querySelector(".studio-status"))));
    section.appendChild(studioDisclosure("Publishing & test notes", testing));
    return section;
  }

  // Personal background library (shared by every video, stored locally).
  let studioBackgroundCache = null;
  function buildBackgroundLibrary(variant, status) {
    const box = el("div", "studio-bg-library");
    box.id = "studio-background-library";
    box.append(el("h4", "studio-subheading", "Background library"));
    const grid = el("div", "studio-bg-grid");
    grid.setAttribute("role", "list");
    box.append(grid);
    const actions = el("div", "studio-actions");
    const upload = el("label", "ghost-btn small studio-bg-upload", "Add background…");
    const file = el("input");
    file.type = "file";
    file.accept = "image/jpeg,image/png,image/webp";
    file.multiple = true;
    file.hidden = true;
    file.id = "studio-bg-upload";
    upload.append(file);
    file.addEventListener("change", async () => {
      for (const picked of file.files || []) {
        const form = new FormData();
        form.append("image", picked);
        status.textContent = `Adding ${picked.name}…`;
        const response = await fetch("/api/backgrounds", {method: "POST", body: form}).catch(() => null);
        if (!response?.ok) { status.textContent = `Could not add ${picked.name}.`; continue; }
        studioBackgroundCache = (await response.json()).backgrounds;
      }
      status.textContent = "Added to your library.";
      paint();
    });
    const save = ghostButton("Save this scene", async () => {
      const response = await withStudioActivity("Saving this scene to your background library…", () =>
        fetch(`/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variant.variant_id)}/background/save-scene`, {method: "POST"}));
      if (!response.ok) { status.textContent = "Could not save this scene."; return; }
      studioBackgroundCache = (await response.json()).backgrounds;
      status.textContent = "Saved to your background library.";
      paint();
    }, "Keep this picture (as framed) as a reusable background for other videos");
    save.id = "studio-bg-save-scene";
    actions.append(upload, save);
    box.append(actions);
    const paint = () => {
      grid.replaceChildren();
      const items = studioBackgroundCache || [];
      if (!items.length) grid.append(el("p", "hint", "Your library is empty. Add images (studio walls, gradients, textures) or save a scene you like."));
      for (const item of items) {
        const active = variant.design?.background_mode === "library" && variant.design?.background_library === item.filename;
        const tile = el("div", `studio-bg-tile${active ? " active" : ""}`);
        tile.setAttribute("role", "listitem");
        const use = el("button", "studio-bg-use");
        use.type = "button";
        use.setAttribute("aria-label", `Use background ${item.name}`);
        use.setAttribute("aria-pressed", String(active));
        use.title = item.name;
        const image = el("img");
        image.src = `/api/backgrounds/${encodeURIComponent(item.filename)}`;
        image.alt = "";
        image.loading = "lazy";
        use.append(image, el("span", "studio-bg-name", item.name));
        use.addEventListener("click", () => studioRequest(variant.variant_id, "background", {filename: item.filename}, status));
        const remove = iconButton("trash", `Delete ${item.name} from the library`, async () => {
          if (!remove.classList.contains("confirm")) {
            remove.classList.add("confirm");
            remove.title = "Click again to delete from the library (thumbnails already using it keep it)";
            setTimeout(() => remove.classList.remove("confirm"), 3000);
            return;
          }
          const response = await fetch(`/api/backgrounds/${encodeURIComponent(item.filename)}`, {method: "DELETE"}).catch(() => null);
          if (response?.ok) { studioBackgroundCache = (await response.json()).backgrounds; paint(); }
        });
        remove.classList.add("studio-bg-delete");
        tile.append(use, remove);
        grid.append(tile);
      }
    };
    if (studioBackgroundCache) paint();
    else fetch("/api/backgrounds").then(response => response.json()).then(data => {
      studioBackgroundCache = data.backgrounds || [];
      if (box.isConnected || true) paint();
    }).catch(() => paint());
    return box;
  }

  function buildImageAdjustments(variant, status, target) {
    const section=el("section","studio-section studio-image-adjustments");
    if (!variant.design) return section;
    const design = variant.design;
    if (target === "background") {
      section.append(el("h3",null,"Adjust the picture"),el("p","hint","Adjust the scene behind the subject."));
      const background=studioSelect("Scene treatment",[["solid","Theme colour behind cutouts"],["photo","Keep scene behind cutouts"],["blur","Blur scene behind cutouts"],["library","Library background"]],design.background_mode);
      background.id = "studio-scene-treatment";
      background.addEventListener("change",()=>{
        if (background.value === "library" && !design.background_library) {
          // Nothing chosen yet: show the library and let the click apply it.
          document.getElementById("studio-background-library")?.scrollIntoView?.({block: "nearest"});
          status.textContent = "Pick a background from your library below.";
          return;
        }
        saveVariantEdit(variant.variant_id,{design:{...design,background_mode:background.value,cutout_frame:design.cutout_frame || (design.background_mode === "blur" && !design.layers.some(layer=>layer.visible))}},status);
      });
      const sceneLabel = el("label", "studio-control-label", "Scene treatment");
      sceneLabel.append(background);
      section.append(sceneLabel);
      const colour=el("input"); colour.type="color"; colour.value=design.background || "#151923"; colour.setAttribute("aria-label","Solid background colour");
      bindLiveAdjustment(colour,()=>saveVariantEdit(variant.variant_id,{design:{...design,background:colour.value}},status));
      if (design.background_mode === "solid" || design.layers.some(layer => layer.visible)) {
        const themeColour = el("label", "studio-colour", "Theme panel colour");
        themeColour.append(colour);
        section.append(themeColour);
      }
      if (design.background_mode === "library") {
        section.append(studioSlider("Blur", "studio-library-blur", 0, 40, 1, design.library_blur || 0, "px",
          value => saveVariantEdit(variant.variant_id, {design: {...design, library_blur: value}}, status)));
      }
      section.append(buildBackgroundLibrary(variant, status));
      if (design.background_mode === "blur") {
        const blur=el("input"); blur.type="range"; blur.min="0"; blur.max="40"; blur.value=design.blur_radius ?? 18; blur.setAttribute("aria-label","Picture background blur");
        const value=el("output",null,`${blur.value}px`); blur.addEventListener("input",()=>{value.textContent=`${blur.value}px`;});
        bindLiveAdjustment(blur,()=>saveVariantEdit(variant.variant_id,{design:{...design,blur_radius:Number(blur.value)}},status));
        const row=el("label","studio-treatment-slider","Blur"); row.append(blur,value); section.append(row);
      }
    }
    const defaults={brightness:1,contrast:1,saturation:1,warmth:0,tint:0,sharpness:1,colorize:"#8055dd",colorize_amount:0};
    const hintFor = {warmth: "Cool → warm", tint: "Green → magenta", colorize_amount: "Colour wash strength"};
    const controls=(title,settings,persist) => {
      const save = changes => {
        settings = {...settings, ...changes};
        persist(settings);
      };
      const body=el("div");
      for (const [key,label,min,max] of [["brightness","Brightness",0,2],["contrast","Contrast",0,2],["saturation","Saturation",0,2],["warmth","Warmth",-1,1],["tint","Tint",-1,1],["sharpness","Sharpness",0,3],["colorize_amount","Wash",0,1]]) {
        const row=el("label","studio-slider-row studio-adjust-row"),slider=el("input"),value=el("output");
        row.append(el("span",null,label)); if (hintFor[key]) row.title = hintFor[key];
        slider.dataset.adjustment=key; slider.type="range"; slider.min=min; slider.max=max; slider.step="0.05"; slider.value=settings[key] ?? defaults[key]; slider.setAttribute("aria-label",`${title}: ${label}`);
        const paint=()=>{value.textContent=`${Math.round(Number(slider.value)*100)}%`;}; slider.addEventListener("input",paint);paint();
        bindLiveAdjustment(slider,()=>save({[key]:Number(slider.value)})); row.append(slider,value);body.append(row);
      }
      const wash=el("input");wash.type="color";wash.dataset.adjustment="colorize";wash.value=settings.colorize || defaults.colorize;wash.setAttribute("aria-label",`${title}: Colour wash`);
      bindLiveAdjustment(wash,()=>save({colorize:wash.value}));
      const label=el("label","studio-colour-row");label.append(el("span",null,"Wash colour"),wash);body.append(label,ghostButton(`Reset ${title.toLowerCase()}`,()=>{
        save({...defaults});
        for (const input of body.querySelectorAll("input")) {
          input.value = defaults[input.dataset.adjustment];
          input.dispatchEvent(new Event("input"));
        }
      }));
      body.classList.add("studio-control-stack");
      return studioGroup(title, `adjust-${target}-${title}`, [body], {open: false});
    };
    if (target === "background") {
      section.append(controls("Colour & light", {...design.background_adjustments,
        brightness: (design.background_adjustments?.brightness ?? 1) * (design.background_mode === "blur" ? (design.background_brightness ?? .55) : 1)},
      settings => saveVariantEdit(variant.variant_id, {design: {...design, background_adjustments: settings, background_brightness: 1}}, status)));
    } else if (target === "photo") {
      const cutout = design.cutout_frame || design.layers.some(layer => layer.visible && layer.cutout);
      if (cutout) section.append(controls("Foreground and cutouts", design.subject_adjustments || {},
        settings => saveVariantEdit(variant.variant_id, {design: {...design, subject_adjustments: settings}}, status)));
    } else {
      const layer = design.layers.find(item => item.layer_id === target);
      if (layer) section.append(controls("Colour & light", layer.adjustments || {}, settings =>
        saveVariantEdit(variant.variant_id, {design: {...design,
          layers: design.layers.map(item => item.layer_id === target ? {...item, adjustments: settings} : item),
        }}, status)));
    }
    return section;
  }

  async function openCutoutEditor(variant, sourceKey) {
    const dialog = studioDialog("Refine cutout");
    const hint = el("p", "hint", "Restore paints original photo pixels back in. Erase removes background. Smooth edges softens the mask locally. Brush over the picture; Undo reverses a brush stroke.");
    const controls = el("div", "studio-cutout-controls");
    const mode = el("select"); mode.setAttribute("aria-label", "Brush action");
    for (const [value, label] of [["restore", "Restore missing parts"], ["erase", "Erase background"], ["smooth", "Smooth edges"]]) {
      const option = el("option", null, label); option.value = value; mode.append(option);
    }
    const size = el("input"); size.type = "range"; size.min = "2"; size.max = "100"; size.value = "24"; size.setAttribute("aria-label", "Brush diameter");
    const feather = el("input"); feather.type="range"; feather.min="0"; feather.max="100"; feather.value="40"; feather.setAttribute("aria-label", "Brush feather percent");
    const featherValue=el("span", null, "40%"); feather.addEventListener("input", () => { featherValue.textContent=`${feather.value}%`; });
    const zoom=el("input"); zoom.type="range"; zoom.min="100"; zoom.max="600"; zoom.value="100"; zoom.setAttribute("aria-label", "Cutout zoom percent");
    const zoomValue=el("span", null, "100%");
    const viewport=el("div", "studio-cutout-viewport");
    const canvas = el("canvas", "studio-cutout-canvas"); canvas.setAttribute("aria-label", "Cutout brush editor");
    const status = el("p", "hint", "Loading cutout…");
    const base = `/api/jobs/${currentJobId}/thumbnail-variants/${encodeURIComponent(variant.variant_id)}/cutout`;
    let strokes = [], groups = [], drawing = false, original, cutout, last;
    const context = canvas.getContext("2d");
    let showOriginal = false;
    let baseline, coverage, activeStroke, sourcePixels;
    const paintStroke = point => {
      if (activeStroke !== point.stroke_id) {
        activeStroke = point.stroke_id;
        baseline = context.getImageData(0, 0, canvas.width, canvas.height).data;
        coverage = new Uint8Array(canvas.width * canvas.height);
      }
      const radius = point.radius * canvas.width;
      const cx = point.x * canvas.width, cy = point.y * canvas.height;
      const outer = radius * (1 + .5 * point.feather);
      const core = radius * (point.mode === "smooth" ? Math.max(.65, 1-point.feather) : 1-point.feather);
      const falloff = outer - core;
      const left = Math.max(0, Math.floor(cx-outer)), top = Math.max(0, Math.floor(cy-outer));
      const right = Math.min(canvas.width, Math.ceil(cx+outer)+1);
      const bottom = Math.min(canvas.height, Math.ceil(cy+outer)+1);
      const patch = context.getImageData(left, top, right-left, bottom-top);
      const target = point.mode === "restore" ? 255 : 0;
      const step = Math.max(1, Math.round(radius * .24));
      const weights = [[-2*step, 1], [-step, 4], [0, 6], [step, 4], [2*step, 1]];
      const smooth = (x, y) => {
        let total = 0;
        for (const [dy, wy] of weights) {
          const sy = Math.min(canvas.height-1, Math.max(0, y+dy));
          for (const [dx, wx] of weights) {
            const sx = Math.min(canvas.width-1, Math.max(0, x+dx));
            total += baseline[(sy*canvas.width+sx)*4+3] * wx * wy;
          }
        }
        return total / 256;
      };
      for (let y = top; y < bottom; y++) for (let x = left; x < right; x++) {
        const distance = Math.hypot(x-cx, y-cy);
        const strength = point.feather
          ? Math.max(0, Math.min(1, (outer-distance)/falloff))
          : Number(distance <= radius);
        const weight = Math.round(strength*strength*(3-2*strength)*255);
        const pixel = y*canvas.width+x;
        if (weight <= coverage[pixel]) continue;
        coverage[pixel] = weight;
        const index = 4*((y-top)*patch.width+x-left);
        const source = pixel*4;
        for (let channel = 0; channel < 3; channel++) patch.data[index+channel] = sourcePixels[source+channel];
        const destination = point.mode === "smooth" ? smooth(x, y) : target;
        patch.data[index+3] = Math.round(baseline[source+3] + (destination-baseline[source+3])*weight/255);
      }
      context.putImageData(patch, left, top);
    };
    const repaint = () => {
      context.clearRect(0,0,canvas.width,canvas.height); context.drawImage(cutout,0,0);
      activeStroke = undefined;
      strokes.forEach(paintStroke);
    };
    const mark = event => {
      const rect = canvas.getBoundingClientRect();
      const point = {stroke_id: groups.length, x: Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)), y: Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)), radius: Number(size.value) / 2000, mode: mode.value, feather: Number(feather.value)/100};
      const distance = last ? Math.hypot((point.x-last.x)*canvas.width, (point.y-last.y)*canvas.height) : 0;
      const count = Math.max(1, Math.ceil(distance / Math.max(1, point.radius * canvas.width / 2)));
      if (strokes.length + count > 19000) { status.textContent = "Save this pass before making more corrections."; return; }
      for (let i=1; i<=count; i++) {
        const stamp=last ? {...point,x:last.x+(point.x-last.x)*i/count,y:last.y+(point.y-last.y)*i/count} : point;
        strokes.push(stamp); paintStroke(stamp);
      }
      last=point;
    };
    canvas.addEventListener("pointerdown", event => { if (!original || showOriginal) return; drawing=true; last=null; groups.push(strokes.length); canvas.setPointerCapture(event.pointerId); mark(event); });
    const cursor = el("div", "studio-brush-cursor");
    cursor.hidden = true;
    dialog.append(cursor);
    let pointer;
    const showBrush = () => {
      if (!pointer || !original || showOriginal) return;
      const softness = Number(feather.value)/100;
      const diameter = canvas.getBoundingClientRect().width * Number(size.value)/1000 * (1 + .5 * softness);
      cursor.hidden = false;
      cursor.style.width = cursor.style.height = `${diameter}px`;
      cursor.style.left = `${pointer.clientX}px`;
      cursor.style.top = `${pointer.clientY}px`;
      const core = mode.value === "smooth" ? Math.max(.65, 1-softness) : 1-softness;
      cursor.style.setProperty("--brush-core", `${100*core/(1+.5*softness)}%`);
    };
    canvas.addEventListener("pointermove", event => { pointer = event; showBrush(); if (drawing) mark(event); });
    canvas.addEventListener("pointerleave", () => { pointer = null; cursor.hidden = true; });
    viewport.addEventListener("scroll", () => { pointer = null; cursor.hidden = true; });
    size.addEventListener("input", showBrush);
    feather.addEventListener("input", showBrush);
    const end = () => { drawing=false; last=null; };
    canvas.addEventListener("pointerup", end); canvas.addEventListener("pointercancel", end);
    const save = ghostButton("Save cutout", async () => {
      save.disabled=true;
      try {
        const response = await fetch(base, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({source_key:sourceKey, strokes})});
        const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Could not save cutout");
        currentThumbnailVariants=data; renderThumbnailStudio(); dialog.close();
      } catch(error) { status.textContent=error.message; save.disabled=false; }
    });
    const compare = ghostButton("Show original", () => {
      if (!original) return;
      showOriginal = !showOriginal;
      compare.textContent = showOriginal ? "Show cutout" : "Show original";
      compare.setAttribute("aria-pressed", String(showOriginal));
      if (showOriginal) {
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.drawImage(original, 0, 0);
      } else {
        repaint();
      }
    });
    compare.setAttribute("aria-pressed", "false");
    save.disabled=true;
    controls.append(mode, el("span", null, "Brush size"), size, ghostButton("Undo", () => { if (groups.length) { strokes.length=groups.pop(); repaint(); } }), ghostButton("Discard brush marks", () => { strokes=[]; groups=[]; if (cutout) repaint(); }));
    const setZoom=() => { canvas.style.width=`${zoom.value}%`; zoomValue.textContent=`${zoom.value}%`; };
    zoom.addEventListener("input",setZoom); viewport.append(canvas); setZoom();
    controls.append(compare, el("span",null,"Feather"),feather,featherValue,el("span",null,"Zoom"),zoom,zoomValue,ghostButton("Fit",()=>{zoom.value="100";setZoom();viewport.scrollTo(0,0);}));
    dialog.append(hint, controls, el("p","hint","Zoom in to refine edges. Scroll across the enlarged picture to reach other areas."), viewport, status, save, ghostButton("Cancel", () => dialog.close())); dialog.showModal();
    try {
      const load = originalFlag => new Promise((resolve,reject) => { const image=new Image(); image.onload=()=>resolve(image); image.onerror=()=>reject(new Error("Could not load this image.")); image.src=`${base}?source_key=${encodeURIComponent(sourceKey)}&original=${originalFlag}&t=${Date.now()}`; });
      [original,cutout]=await Promise.all([load(true),load(false)]);
      canvas.width=original.width; canvas.height=original.height;
      context.drawImage(original,0,0);
      sourcePixels=context.getImageData(0,0,canvas.width,canvas.height).data;
      repaint(); save.disabled=false; status.textContent="Checkerboard areas are transparent. Changes apply when you save.";
    } catch(error) { status.textContent=error.message; }
  }

  function studioDialog(title) {
    const dialog = el("dialog", "studio-dialog");
    const header = el("div", "studio-dialog-header");
    const heading = el("h2", null, title);
    heading.id = `studio-dialog-title-${Date.now()}`;
    dialog.setAttribute("aria-labelledby", heading.id);
    header.append(heading, ghostButton("Close", () => dialog.close()));
    dialog.appendChild(header);
    dialog.addEventListener("close", () => dialog.remove());
    document.body.appendChild(dialog);
    return dialog;
  }

  function openFeedPreview(variant) {
    const dialog = studioDialog("Preview beside other thumbnails");
    const controls = el("div", "studio-feed-controls");
    const view = studioSelect("Preview context", [["home", "Home"], ["search", "Search"], ["suggested", "Suggested"], ["mobile", "Mobile"], ["thumbnail", "Thumbnail only"]], "home");
    const theme = studioSelect("Preview theme", [["light", "Light"], ["dark", "Dark"]], "light");
    const position = studioSelect("Your position", [["0", "First"], ["2", "Third"], ["random", "Random"]], "2");
    const channel = el("input");
    channel.value = "Your channel";
    channel.setAttribute("aria-label", "Preview channel name");
    controls.append(view, theme, position, channel);
    dialog.appendChild(controls);
    dialog.appendChild(el("p", "hint", "A local layout preview. Reference images and your other options provide context; this does not predict placement or clicks."));
    const stage = el("div", "studio-feed-stage");
    dialog.appendChild(stage);
    const paint = () => {
      stage.replaceChildren();
      stage.className = `studio-feed-stage ${theme.value} ${view.value}`;
      const references = (currentThumbnailVariants.uploaded_assets || []).filter(asset => asset.role === "reference");
      const others = references.map(asset => ({ source: `references/${fileBasename(asset.path)}`, title: asset.original_filename || "Reference thumbnail", channel: "Uploaded reference" }));
      for (const other of currentThumbnailVariants.variants.filter(item => item.variant_id !== variant.variant_id)) {
        others.push({ source: other.rendered_filename || other.frame_filename, title: other.title, channel: "Another design option" });
      }
      const active = { source: variant.rendered_filename || variant.frame_filename, title: variant.title, channel: channel.value, active: true };
      const cards = view.value === "thumbnail" ? [active] : others;
      if (view.value !== "thumbnail") cards.splice(position.value === "random" ? Math.floor(Math.random() * (cards.length + 1)) : Math.min(Number(position.value), cards.length), 0, active);
      for (const card of cards) {
        const article = el("article", `studio-feed-card${card.active ? " is-yours" : ""}`);
        const media = el("div", "studio-feed-media");
        const img = el("img");
        if (card.source) img.src = thumbUrl(card.source, true);
        img.alt = card.title;
        media.append(img, el("span", "studio-duration", "10:00"));
        const copy = el("div", "studio-feed-copy");
        copy.append(el("h3", null, card.title), el("p", null, card.channel), el("small", null, card.active ? "Your draft · preview" : "Reference · preview"));
        article.append(media, copy);
        stage.appendChild(article);
      }
    };
    for (const input of [view, theme, position, channel]) input.addEventListener("change", paint);
    controls.appendChild(ghostButton("Shuffle", paint));
    paint();
    dialog.showModal();
  }

  function openTestResultDialog(variant) {
    const dialog = studioDialog("Record a YouTube test result");
    dialog.appendChild(el("p", "hint", "Enter the result from Studio. These are your observations, not an AI prediction."));
    const result = studioSelect("Test result", [["inconclusive", "Inconclusive"], ["performed_same", "Performed same"], ["winner", "Winner"]], "inconclusive");
    const winner = studioSelect("Winning option", currentThumbnailVariants.variants.map(v => [v.variant_id, v.design?.concept || v.strategy]), variant.variant_id);
    winner.hidden = true;
    result.addEventListener("change", () => winner.hidden = result.value !== "winner");
    const notes = el("textarea");
    notes.placeholder = "Watch-time share, date, impressions, or notes";
    notes.setAttribute("aria-label", "Test notes");
    const status = el("span", "studio-status");
    const save = ghostButton("Save result", async () => {
      await studioRequest(variant.variant_id, "test-result", { result: result.value, variant_id: winner.value, notes: notes.value }, status);
      if (currentThumbnailVariants.experiment_results?.at(-1)?.notes === notes.value) dialog.close();
    });
    dialog.append(result, winner, notes, save, status);
    dialog.showModal();
  }

})();
