/* VoxLingo Studio — Frontend Logic */

(() => {
  "use strict";

  const state = {
    languages: [],
    langMap: {},
    mode: "youtube", // youtube | audio | mic | text
    activeView: "translate", // translate | history
    resultView: "split", // split | timestamps | translated | original
    currentItem: null,
    selectedAudioFile: null,
    historyFilter: "all",
    historyQuery: "",
    historyLangFilter: "all",
    historyItems: [],
    isRecording: false,
    recognition: null,
    mediaRecorder: null,
    audioChunks: [],
    micStream: null,
    audioCtx: null,
    analyser: null,
    rafId: null,
    recStartTime: 0,
    recTimerId: null,
    previewDebounce: null,
    isSpeaking: false,
  };

  const MODE_META = {
    youtube: {
      hint: "Pulls YouTube captions, preserves clickable timestamps, and saves directly to history.",
      btn: "Transcribe & Translate",
    },
    audio: {
      hint: "Converts audio to WAV automatically, transcribes speech, and translates to your target language.",
      btn: "Transcribe Audio",
    },
    mic: {
      hint: "Review or edit your captured speech before translating and saving to history.",
      btn: "Translate Recording",
    },
    text: {
      hint: "Translates instantly and saves the result in your searchable history.",
      btn: "Translate Text",
    },
  };

  const $ = (id) => document.getElementById(id);

  // ---------- Helpers ----------

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatDuration(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    if (hrs > 0) {
      return `${hrs}:${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
    }
    return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }

  function formatBytes(bytes) {
    if (!bytes) return "0 KB";
    const kb = bytes / 1024;
    if (kb < 1024) return `${kb.toFixed(1)} KB`;
    return `${(kb / 1024).toFixed(2)} MB`;
  }

  function formatRelativeTime(iso) {
    if (!iso) return "";
    const diff = (Date.now() - new Date(iso).getTime()) / 1000;
    if (diff < 60) return "Just now";
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    if (diff < 604800) return `${Math.floor(diff / 86400)}d ago`;
    return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }

  function getLangName(code) {
    if (!code || code === "auto") return "Auto-detect";
    if (state.langMap[code]) return state.langMap[code].name;
    const short = code.split("-")[0];
    return state.langMap[short]?.name || code.toUpperCase();
  }

  function getSpeechCode(code) {
    if (!code || code === "auto") return "en-US";
    if (state.langMap[code]) return state.langMap[code].speech;
    const short = code.split("-")[0];
    return state.langMap[short]?.speech || "en-US";
  }

  function sourceBadgeInfo(sourceType) {
    switch (sourceType) {
      case "youtube":
        return { cls: "badge-youtube", label: "YouTube" };
      case "audio_upload":
        return { cls: "badge-audio", label: "Audio" };
      case "live_mic":
        return { cls: "badge-mic", label: "Live Mic" };
      default:
        return { cls: "badge-text", label: "Text" };
    }
  }

  function highlightQuery(text, query) {
    const safe = escapeHtml(text);
    const q = (query || "").trim();
    if (!q) return safe;
    const escQ = q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return safe.replace(new RegExp(`(${escQ})`, "gi"), "<mark>$1</mark>");
  }

  function showToast(msg) {
    const container = $("toast-container");
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(8px)";
      el.style.transition = "opacity 200ms ease, transform 200ms ease";
      setTimeout(() => el.remove(), 220);
    }, 2600);
  }

  function setStatus(message, type = "error") {
    const banner = $("composer-status");
    if (!message) {
      banner.className = "status-banner hidden";
      banner.innerHTML = "";
      return;
    }
    banner.className = `status-banner ${type}`;
    banner.textContent = message;
  }

  function setSubmitting(isBusy, label) {
    const btn = $("submit-translate-btn");
    btn.disabled = isBusy;
    if (isBusy) {
      btn.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>${escapeHtml(label || "Processing...")}</span>`;
    } else {
      btn.innerHTML = `
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="m5 8 6 6"/><path d="m4 14 6-6 2-3"/><path d="M2 5h12"/><path d="M7 2h1"/>
          <path d="m22 22-5-10-5 10"/><path d="M14 18h6"/>
        </svg>
        <span id="submit-btn-label">${escapeHtml(MODE_META[state.mode].btn)}</span>
      `;
    }
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, options);
    if (!resp.ok) {
      let detail = `Request failed (${resp.status})`;
      try {
        const data = await resp.json();
        if (data.detail) detail = data.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return resp.json();
  }

  // ---------- Theme ----------

  function initTheme() {
    const saved = localStorage.getItem("voxlingo_theme") || "light";
    applyTheme(saved);
    $("theme-toggle-btn").addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      localStorage.setItem("voxlingo_theme", next);
    });
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    $("theme-icon-moon").style.display = theme === "dark" ? "none" : "block";
    $("theme-icon-sun").style.display = theme === "dark" ? "block" : "none";
  }

  // ---------- Languages ----------

  async function loadLanguages() {
    const data = await apiFetch("/api/languages");
    state.languages = data.languages || [];
    state.langMap = {};
    state.languages.forEach((l) => {
      state.langMap[l.code] = l;
    });

    const srcSel = $("source-lang-select");
    const tgtSel = $("target-lang-select");
    const retrSel = $("retranslate-lang-select");
    const filterSel = $("history-lang-filter");

    srcSel.innerHTML = `<option value="auto">Auto-detect</option>`;
    tgtSel.innerHTML = "";
    retrSel.innerHTML = "";
    filterSel.innerHTML = `<option value="all">All target languages</option>`;

    state.languages.forEach((lang) => {
      const label = lang.native !== lang.name ? `${lang.name} (${lang.native})` : lang.name;
      srcSel.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(lang.code)}">${escapeHtml(label)}</option>`);
      tgtSel.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(lang.code)}">${escapeHtml(label)}</option>`);
      retrSel.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(lang.code)}">${escapeHtml(lang.name)}</option>`);
      filterSel.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(lang.code)}">${escapeHtml(lang.name)}</option>`);
    });

    const savedSrc = localStorage.getItem("voxlingo_src_lang") || "auto";
    const savedTgt = localStorage.getItem("voxlingo_tgt_lang") || "hi";
    srcSel.value = savedSrc;
    tgtSel.value = state.langMap[savedTgt] ? savedTgt : "es";
    retrSel.value = tgtSel.value;

    renderQuickLangChips();

    srcSel.addEventListener("change", () => localStorage.setItem("voxlingo_src_lang", srcSel.value));
    tgtSel.addEventListener("change", () => {
      localStorage.setItem("voxlingo_tgt_lang", tgtSel.value);
      syncQuickChips();
    });

    $("swap-langs-btn").addEventListener("click", () => {
      if (srcSel.value === "auto") {
        srcSel.value = tgtSel.value;
        tgtSel.value = "en";
      } else {
        const tmp = srcSel.value;
        srcSel.value = tgtSel.value;
        tgtSel.value = tmp;
      }
      localStorage.setItem("voxlingo_src_lang", srcSel.value);
      localStorage.setItem("voxlingo_tgt_lang", tgtSel.value);
      syncQuickChips();
    });
  }

  function renderQuickLangChips() {
    const bar = $("quick-langs-bar");
    const popular = state.languages.filter((l) => l.popular === "1");
    popular.forEach((lang) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip-btn";
      btn.dataset.lang = lang.code;
      btn.textContent = lang.name;
      btn.addEventListener("click", () => {
        $("target-lang-select").value = lang.code;
        localStorage.setItem("voxlingo_tgt_lang", lang.code);
        syncQuickChips();
      });
      bar.appendChild(btn);
    });
    syncQuickChips();
  }

  function syncQuickChips() {
    const current = $("target-lang-select").value;
    document.querySelectorAll("#quick-langs-bar .chip-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.lang === current);
    });
  }

  // ---------- Navigation & Mode Tabs ----------

  function switchView(viewName) {
    state.activeView = viewName;
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    $("view-translate").classList.toggle("active", viewName === "translate");
    $("view-history").classList.toggle("active", viewName === "history");
    if (viewName === "history") {
      loadHistoryList();
    }
  }

  function switchMode(modeName) {
    state.mode = modeName;
    setStatus("");
    document.querySelectorAll(".mode-tab").forEach((tab) => {
      const active = tab.dataset.mode === modeName;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".source-pane").forEach((pane) => {
      pane.classList.toggle("active", pane.id === `pane-${modeName}`);
    });
    $("composer-hint").textContent = MODE_META[modeName].hint;
    $("submit-btn-label").textContent = MODE_META[modeName].btn;
  }

  // ---------- YouTube Preview ----------

  function extractYtId(url) {
    const trimmed = (url || "").trim();
    const patterns = [
      /(?:youtube\.com\/watch\?.*?v=)([A-Za-z0-9_-]{11})/,
      /(?:youtu\.be\/)([A-Za-z0-9_-]{11})/,
      /(?:youtube\.com\/shorts\/)([A-Za-z0-9_-]{11})/,
      /(?:youtube\.com\/embed\/)([A-Za-z0-9_-]{11})/,
      /(?:youtube\.com\/live\/)([A-Za-z0-9_-]{11})/,
      /^([A-Za-z0-9_-]{11})$/,
    ];
    for (const re of patterns) {
      const m = trimmed.match(re);
      if (m) return m[1];
    }
    return null;
  }

  function scheduleYtPreview(url) {
    clearTimeout(state.previewDebounce);
    const card = $("yt-preview-card");
    const vid = extractYtId(url);
    if (!vid) {
      card.classList.add("hidden");
      return;
    }
    state.previewDebounce = setTimeout(async () => {
      try {
        const meta = await apiFetch(`/api/youtube/preview?url=${encodeURIComponent(url.trim())}`);
        $("yt-preview-img").src = meta.thumbnail_url || `https://i.ytimg.com/vi/${vid}/hqdefault.jpg`;
        $("yt-preview-title").textContent = meta.title || `YouTube Video (${vid})`;
        $("yt-preview-author").textContent = meta.author ? `${meta.author} · Ready to transcribe` : "Ready to transcribe";
        card.classList.remove("hidden");
      } catch (_) {
        card.classList.add("hidden");
      }
    }, 350);
  }

  // ---------- Audio Upload ----------

  function handleAudioFile(file) {
    if (!file) return;
    if (file.size > 50 * 1024 * 1024) {
      setStatus("Audio file is larger than 50 MB. Please choose a smaller file.");
      return;
    }
    setStatus("");
    state.selectedAudioFile = file;
    $("audio-file-name").textContent = file.name;
    $("audio-file-size").textContent = formatBytes(file.size);
    const url = URL.createObjectURL(file);
    $("audio-preview-player").src = url;
    $("audio-selected-box").classList.remove("hidden");
  }

  function clearAudioFile() {
    state.selectedAudioFile = null;
    $("audio-file-input").value = "";
    $("audio-preview-player").src = "";
    $("audio-title-input").value = "";
    $("audio-selected-box").classList.add("hidden");
  }

  // ---------- Live Microphone ----------

  function drawIdleWaveform() {
    const canvas = $("waveform-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "rgba(132, 127, 117, 0.25)";
    const bars = 38;
    const gap = w / bars;
    for (let i = 0; i < bars; i++) {
      const barH = 4;
      ctx.fillRect(i * gap + gap * 0.25, (h - barH) / 2, gap * 0.45, barH);
    }
  }

  function drawLiveWaveform() {
    if (!state.isRecording || !state.analyser) return;
    const canvas = $("waveform-canvas");
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    const data = new Uint8Array(state.analyser.frequencyBinCount);
    state.analyser.getByteFrequencyData(data);

    ctx.clearRect(0, 0, w, h);
    const bars = 38;
    const gap = w / bars;
    const accent = getComputedStyle(document.documentElement).getPropertyValue("--amber").trim() || "#B4691E";
    ctx.fillStyle = accent;

    for (let i = 0; i < bars; i++) {
      const val = data[Math.floor((i * data.length) / bars)] || 0;
      const barH = Math.max(4, (val / 255) * (h - 6));
      ctx.beginPath();
      ctx.roundRect(i * gap + gap * 0.25, (h - barH) / 2, gap * 0.45, barH, 2);
      ctx.fill();
    }
    state.rafId = requestAnimationFrame(drawLiveWaveform);
  }

  async function toggleRecording() {
    if (state.isRecording) {
      stopRecording();
      return;
    }
    setStatus("");
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.micStream = stream;
      state.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const source = state.audioCtx.createMediaStreamSource(stream);
      state.analyser = state.audioCtx.createAnalyser();
      state.analyser.fftSize = 128;
      source.connect(state.analyser);
    } catch (err) {
      setStatus("Microphone access was denied or unavailable. You can upload an audio file or type directly instead.");
      return;
    }

    state.isRecording = true;
    state.recStartTime = Date.now();
    $("mic-record-btn").classList.add("recording");
    $("mic-record-btn").setAttribute("aria-label", "Stop recording");
    $("mic-icon-start").style.display = "none";
    $("mic-icon-stop").style.display = "block";
    $("mic-status-text").textContent = "Listening... click again to stop";
    $("mic-timer").style.display = "block";
    $("mic-timer").textContent = "00:00";

    state.recTimerId = setInterval(() => {
      const elapsed = (Date.now() - state.recStartTime) / 1000;
      $("mic-timer").textContent = formatDuration(elapsed);
    }, 400);

    drawLiveWaveform();

    if (SpeechRec) {
      const rec = new SpeechRec();
      rec.continuous = true;
      rec.interimResults = true;
      rec.lang = getSpeechCode($("source-lang-select").value);
      let finalTranscript = $("mic-transcript-input").value ? $("mic-transcript-input").value + " " : "";

      rec.onresult = (event) => {
        let interim = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const piece = event.results[i][0].transcript;
          if (event.results[i].isFinal) {
            finalTranscript += piece + " ";
          } else {
            interim += piece;
          }
        }
        $("mic-transcript-input").value = (finalTranscript + interim).trim();
      };
      rec.onerror = (event) => {
        if (event.error !== "no-speech" && event.error !== "aborted") {
          setStatus(`Live speech recognition error: ${event.error}`);
        }
      };
      rec.start();
      state.recognition = rec;
    } else if (window.MediaRecorder) {
      // Fallback: record raw audio blob and send to backend STT
      state.audioChunks = [];
      const mr = new MediaRecorder(state.micStream);
      mr.ondataavailable = (e) => {
        if (e.data.size > 0) state.audioChunks.push(e.data);
      };
      mr.onstop = async () => {
        const blob = new Blob(state.audioChunks, { type: "audio/webm" });
        const file = new File([blob], "live_recording.webm", { type: "audio/webm" });
        await submitAudioBlob(file, "live_mic", "Live Voice Recording");
      };
      mr.start();
      state.mediaRecorder = mr;
      $("mic-status-text").textContent = "Recording audio (will transcribe when stopped)...";
    }
  }

  function stopRecording() {
    state.isRecording = false;
    clearInterval(state.recTimerId);
    cancelAnimationFrame(state.rafId);

    if (state.recognition) {
      try { state.recognition.stop(); } catch (_) {}
      state.recognition = null;
    }
    if (state.mediaRecorder && state.mediaRecorder.state !== "inactive") {
      try { state.mediaRecorder.stop(); } catch (_) {}
      state.mediaRecorder = null;
    }
    if (state.micStream) {
      state.micStream.getTracks().forEach((t) => t.stop());
      state.micStream = null;
    }
    if (state.audioCtx) {
      try { state.audioCtx.close(); } catch (_) {}
      state.audioCtx = null;
    }

    $("mic-record-btn").classList.remove("recording");
    $("mic-record-btn").setAttribute("aria-label", "Start recording");
    $("mic-icon-start").style.display = "block";
    $("mic-icon-stop").style.display = "none";
    $("mic-status-text").textContent = "Recording stopped — click Translate Recording to save";
    drawIdleWaveform();
  }

  // ---------- Submit Flows ----------

  async function submitAudioBlob(file, sourceType = "audio_upload", customTitle = "") {
    const form = new FormData();
    form.append("file", file);
    form.append("source_lang", $("source-lang-select").value);
    form.append("target_lang", $("target-lang-select").value);
    form.append("title", customTitle);
    form.append("source_type", sourceType);

    setSubmitting(true, "Transcribing & translating...");
    try {
      const item = await apiFetch("/api/audio/translate", { method: "POST", body: form });
      displayResult(item, true);
      await refreshRecentHistory();
      showToast("Audio transcribed and saved to history");
    } catch (err) {
      setStatus(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSubmit() {
    setStatus("");
    const srcLang = $("source-lang-select").value;
    const tgtLang = $("target-lang-select").value;

    if (state.mode === "youtube") {
      const url = $("youtube-url-input").value.trim();
      const manualText = $("yt-manual-transcript").value.trim();
      if (!url) {
        setStatus("Please paste a YouTube video link first.");
        return;
      }
      setSubmitting(true, manualText ? "Translating transcript..." : "Fetching YouTube captions...");
      try {
        const item = await apiFetch("/api/youtube/transcript", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            url,
            source_lang: srcLang,
            target_lang: tgtLang,
            transcript_text: manualText || null,
          }),
        });
        displayResult(item, true);
        await refreshRecentHistory();
        showToast("YouTube transcript translated & saved");
      } catch (err) {
        setStatus(err.message);
        if (err.message.toLowerCase().includes("caption") || err.message.toLowerCase().includes("blocked")) {
          $("yt-manual-details").open = true;
        }
      } finally {
        setSubmitting(false);
      }
      return;
    }

    if (state.mode === "audio") {
      if (!state.selectedAudioFile) {
        setStatus("Please drop or select an audio file to transcribe.");
        return;
      }
      await submitAudioBlob(state.selectedAudioFile, "audio_upload", $("audio-title-input").value.trim());
      return;
    }

    if (state.mode === "mic") {
      if (state.isRecording) stopRecording();
      const text = $("mic-transcript-input").value.trim();
      if (!text) {
        setStatus("Record or enter some speech text before translating.");
        return;
      }
      setSubmitting(true, "Translating recording...");
      try {
        const dur = state.recStartTime ? (Date.now() - state.recStartTime) / 1000 : 0;
        const item = await apiFetch("/api/text/translate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text,
            source_lang: srcLang,
            target_lang: tgtLang,
            source_type: "live_mic",
            title: "Live Voice Transcript",
            duration_sec: Math.round(dur),
          }),
        });
        displayResult(item, true);
        await refreshRecentHistory();
        showToast("Recording translated & saved");
      } catch (err) {
        setStatus(err.message);
      } finally {
        setSubmitting(false);
      }
      return;
    }

    if (state.mode === "text") {
      const text = $("direct-text-input").value.trim();
      if (!text) {
        setStatus("Please type or paste text to translate.");
        return;
      }
      setSubmitting(true, "Translating...");
      try {
        const item = await apiFetch("/api/text/translate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text,
            source_lang: srcLang,
            target_lang: tgtLang,
            source_type: "text",
            title: $("direct-title-input").value.trim(),
          }),
        });
        displayResult(item, true);
        await refreshRecentHistory();
        showToast("Translation saved to history");
      } catch (err) {
        setStatus(err.message);
      } finally {
        setSubmitting(false);
      }
    }
  }

  // ---------- Result Display ----------

  function displayResult(item, scrollIntoView = false) {
    stopSpeech();
    state.currentItem = item;
    const card = $("result-card");
    card.classList.remove("hidden");

    const thumb = $("result-thumb");
    if (item.thumbnail_url) {
      thumb.src = item.thumbnail_url;
      thumb.alt = item.title;
      thumb.style.display = "block";
    } else {
      thumb.style.display = "none";
    }

    $("result-title").textContent = item.title;
    const badge = sourceBadgeInfo(item.source_type);
    const metaParts = [
      `<span class="badge ${badge.cls}">${escapeHtml(badge.label)}</span>`,
      `<span class="badge badge-lang">${escapeHtml(getLangName(item.source_lang))} → ${escapeHtml(getLangName(item.target_lang))}</span>`,
    ];
    if (item.duration_sec > 0) {
      metaParts.push(`<span>${formatDuration(item.duration_sec)}</span>`);
    }
    if (item.engine_used) {
      metaParts.push(`<span>${escapeHtml(item.engine_used)}</span>`);
    }
    if (item.source_type === "youtube" && item.source_ref) {
      metaParts.push(`<a href="${escapeHtml(item.source_ref)}" target="_blank" rel="noopener noreferrer">Open on YouTube ↗</a>`);
    }
    $("result-meta-row").innerHTML = metaParts.join("");

    const favBtn = $("result-fav-btn");
    favBtn.classList.toggle("favorited", Boolean(item.is_favorite));
    favBtn.querySelector("svg").setAttribute("fill", item.is_favorite ? "currentColor" : "none");

    $("retranslate-lang-select").value = item.target_lang === "en" ? "es" : "en";
    $("result-find-input").value = "";

    renderResultBody();
    highlightSidebarActive(item.id);

    if (scrollIntoView) {
      card.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function renderResultBody() {
    const item = state.currentItem;
    if (!item) return;
    const body = $("result-body");
    const q = $("result-find-input").value.trim();

    if (state.resultView === "split") {
      body.innerHTML = `
        <div class="split-grid">
          <div class="split-pane">
            <div class="split-pane-head">
              <span class="split-pane-label">Original · ${escapeHtml(getLangName(item.source_lang))}</span>
              <button type="button" class="btn btn-ghost btn-sm" id="copy-orig-pane-btn">Copy</button>
            </div>
            <div class="pane-text">${highlightQuery(item.original_text, q)}</div>
          </div>
          <div class="split-pane">
            <div class="split-pane-head">
              <span class="split-pane-label">Translated · ${escapeHtml(getLangName(item.target_lang))}</span>
              <button type="button" class="btn btn-ghost btn-sm" id="copy-tr-pane-btn">Copy</button>
            </div>
            <div class="pane-text translated-emphasis">${highlightQuery(item.translated_text, q)}</div>
          </div>
        </div>
      `;
      $("copy-orig-pane-btn").addEventListener("click", () => copyText(item.original_text, "Original text copied"));
      $("copy-tr-pane-btn").addEventListener("click", () => copyText(item.translated_text, "Translated text copied"));
      return;
    }

    if (state.resultView === "translated") {
      body.innerHTML = `<div class="pane-text translated-emphasis">${highlightQuery(item.translated_text, q)}</div>`;
      return;
    }

    if (state.resultView === "original") {
      body.innerHTML = `<div class="pane-text">${highlightQuery(item.original_text, q)}</div>`;
      return;
    }

    // Timestamps view
    const segs = item.segments || [];
    if (!segs.length) {
      body.innerHTML = `<div class="empty-state"><p>No timestamped segments available for this entry.</p></div>`;
      return;
    }
    const filtered = q
      ? segs.filter(
          (s) =>
            (s.text || "").toLowerCase().includes(q.toLowerCase()) ||
            (s.translated || "").toLowerCase().includes(q.toLowerCase())
        )
      : segs;

    if (!filtered.length) {
      body.innerHTML = `<div class="empty-state"><p>No segments match "${escapeHtml(q)}".</p></div>`;
      return;
    }

    body.innerHTML = `<div class="segments-list">${filtered
      .map((seg) => {
        const start = Math.floor(Number(seg.start) || 0);
        const timeStr = formatDuration(start);
        const timeEl =
          item.youtube_id
            ? `<a class="seg-time" href="https://www.youtube.com/watch?v=${encodeURIComponent(item.youtube_id)}&t=${start}s" target="_blank" rel="noopener noreferrer" title="Jump to ${timeStr} on YouTube">${timeStr}</a>`
            : `<span class="seg-time">${timeStr}</span>`;
        return `
          <div class="segment-row">
            ${timeEl}
            <div class="seg-content">
              <div class="seg-translated seg-text">${highlightQuery(seg.translated || seg.text, q)}</div>
              ${seg.translated && seg.translated !== seg.text ? `<div class="seg-original seg-text">${highlightQuery(seg.text, q)}</div>` : ""}
            </div>
          </div>
        `;
      })
      .join("")}</div>`;
  }

  async function copyText(text, toastMsg = "Copied to clipboard") {
    try {
      await navigator.clipboard.writeText(text);
      showToast(toastMsg);
    } catch (_) {
      showToast("Could not copy automatically");
    }
  }

  function stopSpeech() {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    state.isSpeaking = false;
    $("speak-btn-label").textContent = "Listen";
  }

  function toggleSpeakResult() {
    if (!("speechSynthesis" in window)) {
      showToast("Text-to-speech is not supported in this browser");
      return;
    }
    if (state.isSpeaking) {
      stopSpeech();
      return;
    }
    const item = state.currentItem;
    if (!item || !item.translated_text) return;

    const utter = new SpeechSynthesisUtterance(item.translated_text.slice(0, 3500));
    utter.lang = getSpeechCode(item.target_lang);
    utter.onend = () => stopSpeech();
    utter.onerror = () => stopSpeech();
    state.isSpeaking = true;
    $("speak-btn-label").textContent = "Stop";
    window.speechSynthesis.speak(utter);
  }

  // ---------- History ----------

  async function refreshRecentHistory() {
    try {
      const data = await apiFetch("/api/history?limit=8");
      $("nav-history-count").textContent = String(data.total_all || 0);
      renderSidebarRecent(data.items || []);
    } catch (_) {}
  }

  function renderSidebarRecent(items) {
    const list = $("sidebar-recent-list");
    if (!items.length) {
      list.innerHTML = `<div class="empty-state" style="padding:18px 8px"><p>Your translated audio and YouTube transcripts will appear here for quick access.</p></div>`;
      return;
    }
    list.innerHTML = items
      .map((item) => {
        const active = state.currentItem && state.currentItem.id === item.id;
        return `
          <button type="button" class="recent-item ${active ? "active" : ""}" data-open-id="${item.id}">
            <div class="recent-item-title">${escapeHtml(item.title)}</div>
            <div class="recent-item-snippet">${escapeHtml(item.translated_text)}</div>
            <div class="recent-item-meta">
              <span>${escapeHtml(getLangName(item.source_lang))} → ${escapeHtml(getLangName(item.target_lang))}</span>
              <span>${formatRelativeTime(item.created_at)}</span>
            </div>
          </button>
        `;
      })
      .join("");

    list.querySelectorAll("[data-open-id]").forEach((btn) => {
      btn.addEventListener("click", () => openHistoryItem(Number(btn.dataset.openId)));
    });
  }

  function highlightSidebarActive(id) {
    document.querySelectorAll("#sidebar-recent-list .recent-item").forEach((el) => {
      el.classList.toggle("active", Number(el.dataset.openId) === id);
    });
  }

  async function loadHistoryList() {
    const params = new URLSearchParams();
    if (state.historyQuery) params.set("q", state.historyQuery);
    if (state.historyFilter === "favorites") {
      params.set("favorites_only", "true");
    } else if (state.historyFilter !== "all") {
      params.set("source_type", state.historyFilter);
    }
    if (state.historyLangFilter !== "all") {
      params.set("target_lang", state.historyLangFilter);
    }

    try {
      const data = await apiFetch(`/api/history?${params.toString()}`);
      $("nav-history-count").textContent = String(data.total_all || 0);
      state.historyItems = data.items || [];
      renderHistoryRows(state.historyItems);
    } catch (err) {
      showToast(err.message);
    }
  }

  function renderHistoryRows(items) {
    const container = $("history-list-container");
    if (!items.length) {
      container.innerHTML = `
        <div class="empty-state">
          <div class="empty-state-icon" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>
              <path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>
            </svg>
          </div>
          <strong>No matching history yet</strong>
          <p>Try a different search filter or translate your first audio file or YouTube video.</p>
        </div>
      `;
      return;
    }

    container.innerHTML = items
      .map((item) => {
        const badge = sourceBadgeInfo(item.source_type);
        const visual = item.thumbnail_url
          ? `<img class="history-row-thumb" src="${escapeHtml(item.thumbnail_url)}" alt="">`
          : `<div class="history-row-icon" aria-hidden="true">
              ${item.source_type === "live_mic"
                ? `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/></svg>`
                : item.source_type === "audio_upload"
                ? `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>`
                : `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17 6.1H3"/><path d="M21 12.1H3"/><path d="M15.1 18H3"/></svg>`}
            </div>`;
        return `
          <div class="history-row" data-row-id="${item.id}">
            ${visual}
            <div class="history-row-main" data-open-id="${item.id}">
              <div class="history-row-title">${escapeHtml(item.title)}</div>
              <div class="history-row-snippet">${escapeHtml(item.translated_text)}</div>
              <div class="history-row-meta">
                <span class="badge ${badge.cls}">${escapeHtml(badge.label)}</span>
                <span class="badge badge-lang">${escapeHtml(getLangName(item.source_lang))} → ${escapeHtml(getLangName(item.target_lang))}</span>
                ${item.duration_sec > 0 ? `<span>${formatDuration(item.duration_sec)}</span>` : ""}
                <span>${formatRelativeTime(item.created_at)}</span>
              </div>
            </div>
            <div class="history-row-actions">
              <button type="button" class="icon-btn ${item.is_favorite ? "favorited" : ""}" data-fav-id="${item.id}" data-fav-val="${item.is_favorite ? "1" : "0"}" title="Favorite" aria-label="Toggle favorite">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="${item.is_favorite ? "currentColor" : "none"}" stroke="currentColor" stroke-width="2">
                  <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>
                </svg>
              </button>
              <button type="button" class="btn btn-secondary btn-sm" data-open-id="${item.id}">Open</button>
              <button type="button" class="icon-btn" data-del-id="${item.id}" title="Delete" aria-label="Delete item">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/>
                  <path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>
                </svg>
              </button>
            </div>
          </div>
        `;
      })
      .join("");

    container.querySelectorAll("[data-open-id]").forEach((el) => {
      el.addEventListener("click", () => openHistoryItem(Number(el.dataset.openId)));
    });
    container.querySelectorAll("[data-fav-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.favId);
        const nextVal = btn.dataset.favVal !== "1";
        await apiFetch(`/api/history/${id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ is_favorite: nextVal }),
        });
        if (state.currentItem && state.currentItem.id === id) {
          state.currentItem.is_favorite = nextVal;
          displayResult(state.currentItem, false);
        }
        await loadHistoryList();
        await refreshRecentHistory();
      });
    });
    container.querySelectorAll("[data-del-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.delId);
        await apiFetch(`/api/history/${id}`, { method: "DELETE" });
        if (state.currentItem && state.currentItem.id === id) {
          state.currentItem = null;
          $("result-card").classList.add("hidden");
        }
        showToast("Removed from history");
        await loadHistoryList();
        await refreshRecentHistory();
      });
    });
  }

  async function openHistoryItem(id) {
    try {
      const item = await apiFetch(`/api/history/${id}`);
      switchView("translate");
      displayResult(item, true);
    } catch (err) {
      showToast(err.message);
    }
  }

  // ---------- Event Wiring ----------

  function bindEvents() {
    $("brand-home-btn").addEventListener("click", () => switchView("translate"));
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });
    $("sidebar-view-all-btn").addEventListener("click", () => switchView("history"));

    document.querySelectorAll(".mode-tab").forEach((tab) => {
      tab.addEventListener("click", () => switchMode(tab.dataset.mode));
    });

    // YouTube paste & preview
    $("youtube-url-input").addEventListener("input", (e) => scheduleYtPreview(e.target.value));
    $("paste-yt-btn").addEventListener("click", async () => {
      try {
        const text = await navigator.clipboard.readText();
        $("youtube-url-input").value = text.trim();
        scheduleYtPreview(text);
        showToast("Link pasted");
      } catch (_) {
        $("youtube-url-input").focus();
        showToast("Press Ctrl+V to paste your link");
      }
    });

    // Audio dropzone
    const dropzone = $("audio-dropzone");
    const fileInput = $("audio-file-input");
    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });
    fileInput.addEventListener("change", (e) => handleAudioFile(e.target.files[0]));
    dropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer.files[0]) handleAudioFile(e.dataTransfer.files[0]);
    });
    $("clear-audio-btn").addEventListener("click", clearAudioFile);

    // Live mic
    $("mic-record-btn").addEventListener("click", toggleRecording);

    // Submit
    $("submit-translate-btn").addEventListener("click", handleSubmit);

    // Result actions
    $("result-fav-btn").addEventListener("click", async () => {
      if (!state.currentItem) return;
      const nextFav = !state.currentItem.is_favorite;
      const updated = await apiFetch(`/api/history/${state.currentItem.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_favorite: nextFav }),
      });
      displayResult(updated, false);
      showToast(nextFav ? "Added to favorites" : "Removed from favorites");
      refreshRecentHistory();
    });

    $("result-speak-btn").addEventListener("click", toggleSpeakResult);
    $("result-copy-btn").addEventListener("click", () => {
      if (state.currentItem) copyText(state.currentItem.translated_text, "Translated text copied");
    });

    // Export dropdown
    const expBtn = $("result-export-btn");
    const expMenu = $("export-dropdown-menu");
    expBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = expMenu.classList.toggle("open");
      expBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", () => {
      expMenu.classList.remove("open");
      expBtn.setAttribute("aria-expanded", "false");
    });
    expMenu.querySelectorAll("[data-export]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!state.currentItem) return;
        const fmt = btn.dataset.export;
        window.location.href = `/api/history/${state.currentItem.id}/export?format=${fmt}`;
        expMenu.classList.remove("open");
      });
    });

    // Result display view toggle & search
    document.querySelectorAll("[data-result-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.resultView = btn.dataset.resultView;
        document.querySelectorAll("[data-result-view]").forEach((b) => {
          b.classList.toggle("active", b.dataset.resultView === state.resultView);
        });
        renderResultBody();
      });
    });
    $("result-find-input").addEventListener("input", () => renderResultBody());

    // Re-translate current item
    $("retranslate-btn").addEventListener("click", async () => {
      if (!state.currentItem) return;
      const targetLang = $("retranslate-lang-select").value;
      const btn = $("retranslate-btn");
      btn.disabled = true;
      btn.textContent = "Translating...";
      try {
        const saved = await apiFetch(`/api/history/${state.currentItem.id}/retranslate`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ target_lang: targetLang }),
        });
        displayResult(saved, false);
        await refreshRecentHistory();
        showToast(`Re-translated to ${getLangName(targetLang)}`);
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Re-translate";
      }
    });

    // History filters
    let searchTimer = null;
    $("history-search-input").addEventListener("input", (e) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.historyQuery = e.target.value.trim();
        loadHistoryList();
      }, 220);
    });
    $("history-lang-filter").addEventListener("change", (e) => {
      state.historyLangFilter = e.target.value;
      loadHistoryList();
    });
    document.querySelectorAll("#history-filter-chips .chip-btn").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.historyFilter = chip.dataset.filter;
        document.querySelectorAll("#history-filter-chips .chip-btn").forEach((c) => {
          c.classList.toggle("active", c.dataset.filter === state.historyFilter);
        });
        loadHistoryList();
      });
    });

    // Clear history confirmation modal
    const modal = $("confirm-modal");
    $("clear-history-btn").addEventListener("click", () => modal.classList.add("open"));
    $("confirm-cancel-btn").addEventListener("click", () => modal.classList.remove("open"));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.remove("open");
    });
    $("confirm-accept-btn").addEventListener("click", async () => {
      await apiFetch("/api/history", { method: "DELETE" });
      modal.classList.remove("open");
      state.currentItem = null;
      $("result-card").classList.add("hidden");
      showToast("All history cleared");
      await loadHistoryList();
      await refreshRecentHistory();
    });

    // Keyboard shortcut: Ctrl/Cmd+K -> History search
    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        switchView("history");
        setTimeout(() => $("history-search-input").focus(), 40);
      }
    });
  }

  async function loadHealth() {
    try {
      const data = await apiFetch("/api/health");
      const cap = data.capabilities || {};
      const stt = cap.whisper_cloud ? `${cap.whisper_provider} Whisper` : "Google Speech + Web Speech";
      $("footer-engine-status").textContent = `${cap.translation_engine || "Translator ready"} · Audio: ${stt}`;
    } catch (_) {
      $("footer-engine-status").textContent = "Backend connection check failed";
    }
  }

  async function init() {
    initTheme();
    drawIdleWaveform();
    bindEvents();
    await loadLanguages();
    await refreshRecentHistory();
    await loadHealth();
  }

  init();
})();
