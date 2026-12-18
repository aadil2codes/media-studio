(() => {
  const urlInput = document.getElementById("urlInput");
  const pasteBtn = document.getElementById("pasteBtn");
  const fetchBtn = document.getElementById("fetchBtn");
  const cookiesSelect = document.getElementById("cookiesSelect");
  const statusToast = document.getElementById("statusToast");
  const workspace = document.getElementById("workspace");

  const platformBadge = document.getElementById("platformBadge");
  const durationBadge = document.getElementById("durationBadge");
  const mediaTitle = document.getElementById("mediaTitle");
  const mediaUploader = document.getElementById("mediaUploader");
  const previewVideo = document.getElementById("previewVideo");
  const ytPlayerWrap = document.getElementById("ytPlayerWrap");
  const previewFallback = document.getElementById("previewFallback");
  const fallbackThumb = document.getElementById("fallbackThumb");

  const clipToggle = document.getElementById("clipToggle");
  const clipControls = document.getElementById("clipControls");
  const clipLengthBadge = document.getElementById("clipLengthBadge");
  const rangeStart = document.getElementById("rangeStart");
  const rangeEnd = document.getElementById("rangeEnd");
  const rangeTrackFill = document.getElementById("rangeTrackFill");
  const startInput = document.getElementById("startInput");
  const endInput = document.getElementById("endInput");
  const setStartBtn = document.getElementById("setStartBtn");
  const setEndBtn = document.getElementById("setEndBtn");
  const previewClipBtn = document.getElementById("previewClipBtn");

  const modeTabs = document.querySelectorAll(".mode-tab");
  const videoOptions = document.getElementById("videoOptions");
  const audioOptions = document.getElementById("audioOptions");
  const qualitySelect = document.getElementById("qualitySelect");
  const audioFormatSelect = document.getElementById("audioFormatSelect");

  const summaryType = document.getElementById("summaryType");
  const summaryRange = document.getElementById("summaryRange");
  const summarySize = document.getElementById("summarySize");
  const downloadBtn = document.getElementById("downloadBtn");

  const progressBox = document.getElementById("progressBox");
  const progressStage = document.getElementById("progressStage");
  const progressPct = document.getElementById("progressPct");
  const progressBarFill = document.getElementById("progressBarFill");
  const progressResult = document.getElementById("progressResult");
  const manualDownloadLink = document.getElementById("manualDownloadLink");
  const resultFileInfo = document.getElementById("resultFileInfo");
  const progressError = document.getElementById("progressError");

  const historyList = document.getElementById("historyList");
  const downloadsPathLabel = document.getElementById("downloadsPathLabel");
  const refreshHistoryBtn = document.getElementById("refreshHistoryBtn");
  const openFolderBtn = document.getElementById("openFolderBtn");

  const connectPhoneBtn = document.getElementById("connectPhoneBtn");
  const cloudBadge = document.getElementById("cloudBadge");
  const browserCookiesGroup = document.getElementById("browserCookiesGroup");
  const costLabel = document.getElementById("costLabel");

  const cookiesTxtBtn = document.getElementById("cookiesTxtBtn");
  const cookiesSavedPill = document.getElementById("cookiesSavedPill");
  const cookiesModal = document.getElementById("cookiesModal");
  const closeCookiesModalBtn = document.getElementById("closeCookiesModalBtn");
  const cookiesFileInput = document.getElementById("cookiesFileInput");
  const cookiesTextarea = document.getElementById("cookiesTextarea");
  const saveCookiesBtn = document.getElementById("saveCookiesBtn");
  const clearCookiesBtn = document.getElementById("clearCookiesBtn");

  const phoneModal = document.getElementById("phoneModal");
  const closePhoneModalBtn = document.getElementById("closePhoneModalBtn");
  const startTunnelBtn = document.getElementById("startTunnelBtn");
  const stopTunnelBtn = document.getElementById("stopTunnelBtn");
  const tunnelStatusText = document.getElementById("tunnelStatusText");
  const qrSection = document.getElementById("qrSection");
  const qrImage = document.getElementById("qrImage");
  const qrFallback = document.getElementById("qrFallback");
  const mobileUrlInput = document.getElementById("mobileUrlInput");
  const copyMobileUrlBtn = document.getElementById("copyMobileUrlBtn");
  const lanUrlText = document.getElementById("lanUrlText");
  const tailscaleSection = document.getElementById("tailscaleSection");
  const tailscaleLoginHint = document.getElementById("tailscaleLoginHint");
  const tailscaleUrlInput = document.getElementById("tailscaleUrlInput");
  const copyTailscaleUrlBtn = document.getElementById("copyTailscaleUrlBtn");

  const state = {
    media: null,
    mode: "video",
    duration: 60,
    clipStart: 0,
    clipEnd: 10,
    clipPreviewTimer: null,
    pollTimer: null,
    cookieToken: localStorage.getItem("media_studio_cookie_token") || "",
    cloudMode: false,
    playerKind: "none",
    ytPlayer: null,
    ytApiPromise: null,
  };

  function loadYouTubeApi() {
    if (window.YT && window.YT.Player) {
      return Promise.resolve();
    }
    if (state.ytApiPromise) return state.ytApiPromise;
    state.ytApiPromise = new Promise((resolve) => {
      const prevReady = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => {
        if (prevReady) prevReady();
        resolve();
      };
      const tag = document.createElement("script");
      tag.src = "https://www.youtube.com/iframe_api";
      tag.onerror = () => resolve();
      document.head.appendChild(tag);
    });
    return state.ytApiPromise;
  }

  async function mountYouTubePreview(videoId) {
    await loadYouTubeApi();
    if (!window.YT || !window.YT.Player) {
      return false;
    }
    if (state.ytPlayer && typeof state.ytPlayer.loadVideoById === "function") {
      state.ytPlayer.cueVideoById(videoId);
      return true;
    }
    return new Promise((resolve) => {
      state.ytPlayer = new window.YT.Player("ytPlayer", {
        videoId,
        playerVars: { rel: 0, modestbranding: 1, playsinline: 1 },
        events: {
          onReady: () => resolve(true),
          onError: () => resolve(false),
        },
      });
    });
  }

  function getActivePlayhead() {
    if (state.playerKind === "video") {
      return previewVideo.currentTime || 0;
    }
    if (state.playerKind === "youtube" && state.ytPlayer && typeof state.ytPlayer.getCurrentTime === "function") {
      return state.ytPlayer.getCurrentTime() || 0;
    }
    return null;
  }

  function seekActivePlayer(seconds) {
    if (state.playerKind === "video") {
      previewVideo.currentTime = seconds;
    } else if (state.playerKind === "youtube" && state.ytPlayer && typeof state.ytPlayer.seekTo === "function") {
      state.ytPlayer.seekTo(seconds, true);
    }
  }

  async function fetchJson(url, options = {}, timeoutMs = 45000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    let res;
    try {
      res = await fetch(url, { ...options, signal: controller.signal });
    } catch (err) {
      if (err.name === "AbortError") {
        throw new Error("Request timed out — please try again (on mobile, prefer your Permanent Tailscale Link for fastest speed).");
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
    const raw = await res.text();
    let data = null;
    try {
      data = JSON.parse(raw);
    } catch {
      throw new Error(
        res.status === 404
          ? "Server needs a restart — close the old terminal window and run start_app.bat again."
          : `Server error (${res.status}). Please refresh or restart start_app.bat.`
      );
    }
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status}).`);
    }
    return data;
  }

  function showToast(msg) {
    if (!msg) {
      statusToast.classList.add("hidden");
      statusToast.textContent = "";
      return;
    }
    statusToast.textContent = msg;
    statusToast.classList.remove("hidden");
  }

  function formatTime(secs) {
    const s = Math.max(0, Number(secs) || 0);
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    const remStr = Math.abs(rem - Math.round(rem)) < 0.05
      ? String(Math.round(rem)).padStart(2, "0")
      : rem.toFixed(1).padStart(4, "0");
    if (hrs > 0) {
      return `${hrs}:${String(mins).padStart(2, "0")}:${remStr}`;
    }
    return `${mins}:${remStr}`;
  }

  function parseTime(str) {
    const cleaned = String(str || "").trim();
    if (!cleaned) return NaN;
    if (/^\d+(\.\d+)?$/.test(cleaned)) {
      return parseFloat(cleaned);
    }
    const parts = cleaned.split(":").map(Number);
    if (parts.some(Number.isNaN)) return NaN;
    if (parts.length === 2) return parts[0] * 60 + parts[1];
    if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
    return NaN;
  }

  function formatBytes(bytes) {
    if (!bytes && bytes !== 0) return "";
    const units = ["B", "KB", "MB", "GB"];
    let val = bytes;
    let idx = 0;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx++;
    }
    return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
  }

  function syncClipUI() {
    const maxDur = Math.max(state.duration, 1);
    const leftPct = (state.clipStart / maxDur) * 100;
    const rightPct = (state.clipEnd / maxDur) * 100;
    rangeTrackFill.style.left = `${leftPct}%`;
    rangeTrackFill.style.width = `${Math.max(0, rightPct - leftPct)}%`;

    rangeStart.value = state.clipStart;
    rangeEnd.value = state.clipEnd;
    startInput.value = formatTime(state.clipStart);
    endInput.value = formatTime(state.clipEnd);

    const clipLen = Math.max(0, state.clipEnd - state.clipStart);
    clipLengthBadge.textContent = `${clipLen.toFixed(1)}s selected`;
    updateSummary();
  }

  function updateSummary() {
    let baseBytes = 0;

    if (state.mode === "video") {
      const selOpt = qualitySelect.options[qualitySelect.selectedIndex];
      const baseLabel = selOpt?.dataset.baseLabel || selOpt?.textContent || "Full HD (1080p)";
      baseBytes = Number(selOpt?.dataset.sizeBytes || 0);
      summaryType.textContent = `Video — ${baseLabel}`;
    } else {
      const aFmt = audioFormatSelect.value;
      summaryType.textContent = `Voice / Audio (${aFmt.toUpperCase()})`;
      baseBytes = Number(state.media?.audio_sizes?.[aFmt] || 0);
    }

    if (clipToggle.checked) {
      summaryRange.textContent = `Clip ${formatTime(state.clipStart)} → ${formatTime(state.clipEnd)}`;
      downloadBtn.textContent = state.mode === "audio" ? "Extract & Download Voice Clip" : "Download Video Clip";
      if (baseBytes > 0 && state.duration > 0) {
        const clipRatio = Math.max(0.01, (state.clipEnd - state.clipStart) / state.duration);
        baseBytes = Math.round(baseBytes * clipRatio);
      }
    } else {
      summaryRange.textContent = "Entire Media";
      downloadBtn.textContent = state.mode === "audio" ? "Convert & Download Voice" : "Download Full Video";
    }

    summarySize.textContent = baseBytes > 0 ? `~${formatBytes(baseBytes)}` : "Calculating on stream";
  }

  pasteBtn.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text) {
        urlInput.value = text.trim();
        urlInput.focus();
      }
    } catch {
      urlInput.focus();
      showToast("Clipboard permission blocked — press Ctrl+V inside the link box.");
    }
  });

  async function handleFetch() {
    const url = urlInput.value.trim();
    if (!url) {
      showToast("Please paste a YouTube or Instagram link first.");
      return;
    }

    showToast("");
    fetchBtn.disabled = true;
    fetchBtn.querySelector(".btn-label").textContent = "Fetching...";

    try {
      const data = await fetchJson("/api/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          cookies_browser: cookiesSelect.value,
          cookie_token: state.cookieToken,
        }),
      });

      state.media = data;
      state.duration = data.duration > 0 ? data.duration : 60;
      state.clipStart = 0;
      state.clipEnd = Math.min(state.duration, 10);

      platformBadge.textContent = data.platform === "instagram" ? "Instagram" : "YouTube";
      platformBadge.className = `badge ${data.platform}`;
      durationBadge.textContent = data.duration > 0 ? formatTime(data.duration) : "Unknown length";
      mediaTitle.textContent = data.title;
      mediaUploader.textContent = data.uploader ? `By ${data.uploader}` : "";

      // Populate qualities with estimated MB sizes, defaulting to 1080p Full HD if present
      qualitySelect.innerHTML = "";
      for (const q of data.qualities || []) {
        const opt = document.createElement("option");
        opt.value = q.value;
        opt.textContent = q.label;
        opt.dataset.baseLabel = q.base_label || q.label;
        opt.dataset.sizeBytes = String(q.size_bytes || 0);
        qualitySelect.appendChild(opt);
      }
      if ([...qualitySelect.options].some((o) => o.value === "1080")) {
        qualitySelect.value = "1080";
      }

      // Populate audio option labels with estimated MB sizes
      const audioBaseLabels = {
        mp3: "MP3 — Best Quality (Universal)",
        m4a: "M4A — AAC High Efficiency",
        wav: "WAV — Uncompressed Lossless",
      };
      for (const opt of audioFormatSelect.options) {
        const bytes = Number(data.audio_sizes?.[opt.value] || 0);
        const base = audioBaseLabels[opt.value] || opt.value.toUpperCase();
        opt.textContent = bytes > 0 ? `${base} — ~${formatBytes(bytes)}` : base;
      }

      // Preview video (HTML5 stream, or YouTube embed fallback, or thumbnail)
      if (state.clipPreviewTimer) {
        clearInterval(state.clipPreviewTimer);
        state.clipPreviewTimer = null;
      }
      if (data.preview_url) {
        state.playerKind = "video";
        ytPlayerWrap.classList.add("hidden");
        previewFallback.classList.add("hidden");
        previewVideo.classList.remove("hidden");
        previewVideo.poster = data.thumbnail || "";
        previewVideo.src = data.preview_url;
      } else if (data.platform === "youtube" && data.id) {
        previewVideo.removeAttribute("src");
        previewVideo.classList.add("hidden");
        previewFallback.classList.add("hidden");
        ytPlayerWrap.classList.remove("hidden");
        const ok = await mountYouTubePreview(data.id);
        if (ok) {
          state.playerKind = "youtube";
        } else {
          state.playerKind = "none";
          ytPlayerWrap.classList.add("hidden");
          fallbackThumb.src = data.thumbnail || "";
          previewFallback.classList.remove("hidden");
        }
      } else {
        state.playerKind = "none";
        ytPlayerWrap.classList.add("hidden");
        previewVideo.removeAttribute("src");
        previewVideo.classList.add("hidden");
        fallbackThumb.src = data.thumbnail || "";
        previewFallback.classList.remove("hidden");
      }

      rangeStart.max = state.duration;
      rangeEnd.max = state.duration;
      clipToggle.checked = false;
      clipControls.classList.add("disabled");
      clipLengthBadge.classList.add("hidden");
      progressBox.classList.add("hidden");

      syncClipUI();
      workspace.classList.remove("hidden");
    } catch (err) {
      showToast(err.message);
    } finally {
      fetchBtn.disabled = false;
      fetchBtn.querySelector(".btn-label").textContent = "Fetch Media";
    }
  }

  fetchBtn.addEventListener("click", handleFetch);
  urlInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") handleFetch();
  });

  // Clipper events
  clipToggle.addEventListener("change", () => {
    if (clipToggle.checked) {
      clipControls.classList.remove("disabled");
      clipLengthBadge.classList.remove("hidden");
    } else {
      clipControls.classList.add("disabled");
      clipLengthBadge.classList.add("hidden");
    }
    updateSummary();
  });

  rangeStart.addEventListener("input", () => {
    let val = parseFloat(rangeStart.value);
    if (val >= state.clipEnd - 0.5) {
      val = Math.max(0, state.clipEnd - 0.5);
    }
    state.clipStart = val;
    seekActivePlayer(val);
    syncClipUI();
  });

  rangeEnd.addEventListener("input", () => {
    let val = parseFloat(rangeEnd.value);
    if (val <= state.clipStart + 0.5) {
      val = Math.min(state.duration, state.clipStart + 0.5);
    }
    state.clipEnd = val;
    syncClipUI();
  });

  startInput.addEventListener("change", () => {
    const parsed = parseTime(startInput.value);
    if (!Number.isNaN(parsed) && parsed >= 0 && parsed < state.clipEnd - 0.4) {
      state.clipStart = parsed;
    }
    syncClipUI();
  });

  endInput.addEventListener("change", () => {
    const parsed = parseTime(endInput.value);
    if (!Number.isNaN(parsed) && parsed > state.clipStart + 0.4 && parsed <= state.duration + 1) {
      state.clipEnd = Math.min(state.duration, parsed);
    }
    syncClipUI();
  });

  setStartBtn.addEventListener("click", () => {
    const t = getActivePlayhead();
    if (t === null) return;
    state.clipStart = Math.min(t, Math.max(0, state.clipEnd - 0.5));
    syncClipUI();
  });

  setEndBtn.addEventListener("click", () => {
    const t = getActivePlayhead();
    if (t === null) return;
    state.clipEnd = Math.max(t, Math.min(state.duration, state.clipStart + 0.5));
    syncClipUI();
  });

  previewClipBtn.addEventListener("click", () => {
    if (state.playerKind === "none") return;
    if (state.clipPreviewTimer) {
      clearInterval(state.clipPreviewTimer);
      state.clipPreviewTimer = null;
    }
    seekActivePlayer(state.clipStart);
    if (state.playerKind === "video") {
      previewVideo.play().catch(() => {});
      state.clipPreviewTimer = setInterval(() => {
        if (previewVideo.currentTime >= state.clipEnd || previewVideo.paused) {
          previewVideo.pause();
          clearInterval(state.clipPreviewTimer);
          state.clipPreviewTimer = null;
        }
      }, 100);
    } else if (state.playerKind === "youtube" && state.ytPlayer) {
      let hasStarted = false;
      state.ytPlayer.playVideo();
      state.clipPreviewTimer = setInterval(() => {
        const cur = state.ytPlayer.getCurrentTime ? state.ytPlayer.getCurrentTime() : 0;
        const pState = state.ytPlayer.getPlayerState ? state.ytPlayer.getPlayerState() : 1;
        if (pState === 1) hasStarted = true;
        if (cur >= state.clipEnd || (hasStarted && (pState === 2 || pState === 0))) {
          state.ytPlayer.pauseVideo();
          clearInterval(state.clipPreviewTimer);
          state.clipPreviewTimer = null;
        }
      }, 150);
    }
  });

  // Mode tabs
  modeTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      modeTabs.forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      state.mode = tab.dataset.mode;
      if (state.mode === "video") {
        videoOptions.classList.remove("hidden");
        audioOptions.classList.add("hidden");
      } else {
        videoOptions.classList.add("hidden");
        audioOptions.classList.remove("hidden");
      }
      updateSummary();
    });
  });

  qualitySelect.addEventListener("change", updateSummary);
  audioFormatSelect.addEventListener("change", updateSummary);

  // Direct Browser Download (streams immediately into Chrome/mobile download manager)
  downloadBtn.addEventListener("click", async () => {
    if (!state.media) return;

    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }

    progressBox.classList.remove("hidden");
    progressResult.classList.add("hidden");
    progressError.classList.add("hidden");
    progressStage.textContent = "Connecting stream to browser download manager...";
    progressPct.textContent = "Starting";
    progressBarFill.style.width = "35%";
    downloadBtn.disabled = true;

    try {
      const payload = {
        url: state.media.webpage_url || urlInput.value.trim(),
        title: state.media.title,
        mode: state.mode,
        quality: qualitySelect.value,
        audio_format: audioFormatSelect.value,
        clip_enabled: clipToggle.checked,
        start_time: state.clipStart,
        end_time: state.clipEnd,
        cookies_browser: cookiesSelect.value,
        cookie_token: state.cookieToken,
      };

      const data = await fetchJson("/api/prepare-stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      downloadBtn.disabled = false;
      progressStage.textContent = "Downloading in your browser (check Chrome Downloads / Ctrl+J)!";
      progressPct.textContent = "Live";
      progressBarFill.style.width = "100%";

      manualDownloadLink.href = data.download_url;
      manualDownloadLink.setAttribute("download", data.filename || "download");
      resultFileInfo.textContent = data.filename || "";
      progressResult.classList.remove("hidden");

      // Trigger native browser download immediately so Chrome shows 2 MB, 3 MB, etc.
      const a = document.createElement("a");
      a.href = data.download_url;
      a.download = data.filename || "download";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err) {
      downloadBtn.disabled = false;
      progressBarFill.style.width = "0%";
      progressPct.textContent = "Error";
      progressError.textContent = err.message;
      progressError.classList.remove("hidden");
    }
  });

  async function loadHistory() {
    try {
      const res = await fetch("/api/history");
      const data = await res.json();
      downloadsPathLabel.textContent = data.folder ? `Saved locally in: ${data.folder}` : "";

      const items = data.items || [];
      if (!items.length) {
        historyList.innerHTML = `<p class="empty-history">No downloads yet. Paste a YouTube or Instagram link above to get started!</p>`;
        return;
      }

      historyList.innerHTML = "";
      for (const item of items) {
        const row = document.createElement("div");
        row.className = "history-item";

        const info = document.createElement("div");
        info.className = "history-info";

        const extPill = document.createElement("span");
        extPill.className = "ext-pill";
        extPill.textContent = item.ext || "file";

        const nameSpan = document.createElement("span");
        nameSpan.className = "history-name";
        nameSpan.textContent = `${item.filename} (${formatBytes(item.size)})`;

        info.appendChild(extPill);
        info.appendChild(nameSpan);

        const actions = document.createElement("div");
        actions.className = "history-actions";

        const dlLink = document.createElement("a");
        dlLink.className = "btn btn-ghost btn-sm";
        dlLink.href = item.download_url;
        dlLink.setAttribute("download", item.filename);
        dlLink.textContent = "Download";

        const delBtn = document.createElement("button");
        delBtn.className = "btn btn-danger btn-sm";
        delBtn.type = "button";
        delBtn.textContent = "Delete";
        delBtn.addEventListener("click", async () => {
          await fetch(`/api/history/${encodeURIComponent(item.filename)}`, { method: "DELETE" });
          loadHistory();
        });

        actions.appendChild(dlLink);
        actions.appendChild(delBtn);

        row.appendChild(info);
        row.appendChild(actions);
        historyList.appendChild(row);
      }
    } catch {
      // Ignore history load errors
    }
  }

  refreshHistoryBtn.addEventListener("click", loadHistory);
  openFolderBtn.addEventListener("click", () => {
    fetch("/api/open-downloads", { method: "POST" });
  });

  function renderTunnelUI(tunnel) {
    if (!tunnel) return;
    if (tunnel.status === "running" && tunnel.url) {
      startTunnelBtn.classList.add("hidden");
      stopTunnelBtn.classList.remove("hidden");
      tunnelStatusText.textContent = "Live! Open this link on your phone over mobile data (4G/5G) or Wi-Fi.";
      tunnelStatusText.classList.remove("hidden");
      qrSection.classList.remove("hidden");
      mobileUrlInput.value = tunnel.url;
      qrImage.onload = () => {
        qrFallback.classList.add("hidden");
        qrImage.classList.remove("hidden");
      };
      qrImage.onerror = () => {
        qrFallback.textContent = `Open ${tunnel.url} in your phone browser`;
      };
      qrImage.src = `https://api.qrserver.com/v1/create-qr-code/?size=200x200&data=${encodeURIComponent(tunnel.url)}`;
    } else if (tunnel.status === "starting") {
      startTunnelBtn.disabled = true;
      startTunnelBtn.textContent = "Creating link...";
      stopTunnelBtn.classList.add("hidden");
      tunnelStatusText.textContent = "Connecting free Anywhere Tunnel...";
      tunnelStatusText.classList.remove("hidden");
    } else {
      startTunnelBtn.classList.remove("hidden");
      startTunnelBtn.disabled = false;
      startTunnelBtn.textContent = "Get Mobile Data Link (Free)";
      stopTunnelBtn.classList.add("hidden");
      qrSection.classList.add("hidden");
      if (tunnel.error) {
        tunnelStatusText.textContent = tunnel.error;
        tunnelStatusText.classList.remove("hidden");
      } else {
        tunnelStatusText.classList.add("hidden");
      }
    }
  }

  async function initNetworkInfo() {
    try {
      const res = await fetch("/api/network-info");
      const data = await res.json();
      state.cloudMode = Boolean(data.cloud_mode);

      if (state.cloudMode) {
        cloudBadge.classList.remove("hidden");
        connectPhoneBtn.classList.add("hidden");
        openFolderBtn.classList.add("hidden");
        browserCookiesGroup.classList.add("hidden");
        costLabel.textContent = "100% Free (Cloud)";
      } else if (!data.is_local_client) {
        // Hide PC-only Explorer button when browsing from a mobile phone
        openFolderBtn.classList.add("hidden");
      }

      if (data.mobile_url && lanUrlText) {
        lanUrlText.textContent = data.mobile_url;
      }
      if (data.tailscale && !state.cloudMode) {
        if (data.tailscale.connected && data.tailscale.url) {
          tailscaleSection.classList.remove("hidden");
          tailscaleLoginHint.classList.add("hidden");
          tailscaleUrlInput.value = data.tailscale.url;
          if (!data.tunnel || data.tunnel.status !== "running") {
            qrSection.classList.remove("hidden");
            mobileUrlInput.value = data.tailscale.url;
            qrImage.onload = () => {
              qrFallback.classList.add("hidden");
              qrImage.classList.remove("hidden");
            };
            qrImage.src = `https://api.qrserver.com/v1/create-qr-code/?size=200x200&data=${encodeURIComponent(data.tailscale.url)}`;
          }
        } else if (data.tailscale.installed) {
          tailscaleSection.classList.add("hidden");
          tailscaleLoginHint.classList.remove("hidden");
        } else {
          tailscaleSection.classList.add("hidden");
          tailscaleLoginHint.classList.add("hidden");
        }
      }
      if (data.tunnel && !state.cloudMode) {
        renderTunnelUI(data.tunnel);
      }
    } catch {
      // Ignore network info failure
    }
  }

  startTunnelBtn.addEventListener("click", async () => {
    startTunnelBtn.disabled = true;
    startTunnelBtn.textContent = "Creating link...";
    tunnelStatusText.textContent = "Starting free Anywhere Link (takes ~3–5 seconds)...";
    tunnelStatusText.classList.remove("hidden");
    try {
      const data = await fetchJson("/api/tunnel/start", { method: "POST" });
      renderTunnelUI(data);
    } catch (err) {
      startTunnelBtn.disabled = false;
      startTunnelBtn.textContent = "Get Mobile Data Link (Free)";
      tunnelStatusText.textContent = err.message;
      tunnelStatusText.classList.remove("hidden");
    }
  });

  stopTunnelBtn.addEventListener("click", async () => {
    const data = await fetchJson("/api/tunnel/stop", { method: "POST" });
    renderTunnelUI(data);
  });

  async function initCookiesState() {
    if (!state.cookieToken) return;
    try {
      const res = await fetch(`/api/cookies/${encodeURIComponent(state.cookieToken)}`);
      const data = await res.json();
      if (data.saved) {
        cookiesSavedPill.classList.remove("hidden");
      } else {
        state.cookieToken = "";
        localStorage.removeItem("media_studio_cookie_token");
      }
    } catch {
      // Ignore
    }
  }

  cookiesTxtBtn.addEventListener("click", () => {
    cookiesModal.classList.remove("hidden");
  });

  closeCookiesModalBtn.addEventListener("click", () => {
    cookiesModal.classList.add("hidden");
  });

  cookiesModal.addEventListener("click", (e) => {
    if (e.target === cookiesModal) {
      cookiesModal.classList.add("hidden");
    }
  });

  cookiesFileInput.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    cookiesTextarea.value = text;
  });

  saveCookiesBtn.addEventListener("click", async () => {
    const content = cookiesTextarea.value.trim();
    if (!content) {
      showToast("Please upload or paste your cookies.txt content first.");
      return;
    }
    try {
      const res = await fetch("/api/cookies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content, cookie_token: state.cookieToken }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Could not save cookies.");
      state.cookieToken = data.cookie_token;
      localStorage.setItem("media_studio_cookie_token", state.cookieToken);
      cookiesSavedPill.classList.remove("hidden");
      cookiesModal.classList.add("hidden");
      showToast("");
    } catch (err) {
      showToast(err.message);
    }
  });

  clearCookiesBtn.addEventListener("click", async () => {
    if (state.cookieToken) {
      await fetch(`/api/cookies/${encodeURIComponent(state.cookieToken)}`, { method: "DELETE" });
    }
    state.cookieToken = "";
    localStorage.removeItem("media_studio_cookie_token");
    cookiesTextarea.value = "";
    cookiesFileInput.value = "";
    cookiesSavedPill.classList.add("hidden");
    cookiesModal.classList.add("hidden");
  });

  connectPhoneBtn.addEventListener("click", () => {
    initNetworkInfo();
    phoneModal.classList.remove("hidden");
  });

  copyTailscaleUrlBtn.addEventListener("click", async () => {
    const val = tailscaleUrlInput.value;
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      copyTailscaleUrlBtn.textContent = "Copied!";
      setTimeout(() => { copyTailscaleUrlBtn.textContent = "Copy"; }, 1800);
    } catch {
      tailscaleUrlInput.select();
    }
  });

  closePhoneModalBtn.addEventListener("click", () => {
    phoneModal.classList.add("hidden");
  });

  phoneModal.addEventListener("click", (e) => {
    if (e.target === phoneModal) {
      phoneModal.classList.add("hidden");
    }
  });

  copyMobileUrlBtn.addEventListener("click", async () => {
    const val = mobileUrlInput.value;
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      copyMobileUrlBtn.textContent = "Copied!";
      setTimeout(() => { copyMobileUrlBtn.textContent = "Copy Link"; }, 1800);
    } catch {
      mobileUrlInput.select();
    }
  });

  initNetworkInfo();
  initCookiesState();
  loadHistory();
})();
