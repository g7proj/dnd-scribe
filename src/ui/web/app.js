(() => {
  "use strict";

  const state = {
    config: null,
    models: [],
    members: [],
    completedOutputs: [],
    outputUsage: {},
    activePreviewPath: "",
    activePreviewMarkdown: "",
    fileStatuses: {},
  };

  const els = {};

  function $(id) {
    return document.getElementById(id);
  }

  function formatDuration(seconds) {
    if (seconds == null || Number.isNaN(seconds)) return "—";
    const total = Math.max(0, Math.round(seconds));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
    return `${m}m ${String(s).padStart(2, "0")}s`;
  }

  function formatTokens(n) {
    if (n == null) return "—";
    if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
    if (n >= 1_000) return `${Math.round(n / 1_000)}K`;
    return String(n);
  }

  function escapeHtml(raw) {
    return String(raw)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function renderInlineMarkdown(escapedLine) {
    return escapedLine
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*(\[[^\]]+\]:?)\*\*/g, '<span class="speaker-tag">$1</span>')
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>");
  }

  function renderSafeMarkdown(mdText) {
    const lines = String(mdText || "").split(/\r?\n/);
    const html = [];
    let inList = false;

    const closeList = () => {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
    };

    for (const rawLine of lines) {
      const line = rawLine.trimEnd();
      const trimmed = line.trim();
      if (!trimmed) {
        closeList();
        continue;
      }
      if (/^---+$/.test(trimmed)) {
        closeList();
        html.push("<hr />");
        continue;
      }
      const h3 = /^###\s+(.+)$/.exec(trimmed);
      if (h3) {
        closeList();
        html.push(`<h3>${renderInlineMarkdown(escapeHtml(h3[1]))}</h3>`);
        continue;
      }
      const h2 = /^##\s+(.+)$/.exec(trimmed);
      if (h2) {
        closeList();
        html.push(`<h2>${renderInlineMarkdown(escapeHtml(h2[1]))}</h2>`);
        continue;
      }
      const h1 = /^#\s+(.+)$/.exec(trimmed);
      if (h1) {
        closeList();
        html.push(`<h1>${renderInlineMarkdown(escapeHtml(h1[1]))}</h1>`);
        continue;
      }
      const li = /^[-*]\s+(.+)$/.exec(trimmed);
      if (li) {
        if (!inList) {
          html.push("<ul>");
          inList = true;
        }
        html.push(`<li>${renderInlineMarkdown(escapeHtml(li[1]))}</li>`);
        continue;
      }
      closeList();
      html.push(`<p>${renderInlineMarkdown(escapeHtml(trimmed))}</p>`);
    }
    closeList();
    return html.join("\n");
  }

  function showToast(message, isError = false) {
    const toast = document.createElement("div");
    toast.className = `toast${isError ? " toast-error" : ""}`;
    toast.textContent = message;
    els.toastHost.appendChild(toast);
    setTimeout(() => toast.remove(), 3600);
  }

  function showModal(title, message) {
    els.modalTitle.textContent = title || "Notice";
    els.modalMessage.textContent = message || "";
    els.errorModal.classList.remove("hidden");
  }

  function appendLog(message, level = "info") {
    if (!message) return;
    const now = new Date();
    const ts = now.toTimeString().slice(0, 8);
    const line = document.createElement("div");
    line.className = `log-line log-${level}`;
    line.textContent = `[${ts}] ${message}`;
    els.logStream.appendChild(line);
    els.logStream.scrollTop = els.logStream.scrollHeight;
  }

  function switchView(viewName) {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    document.querySelectorAll(".view").forEach((view) => {
      view.classList.toggle("active", view.id === `view-${viewName}`);
    });
  }

  function updateSidebar() {
    const cfg = state.config;
    if (!cfg) return;
    els.sidebarModel.textContent = cfg.selected_model || "Not selected";
    const info = cfg.selected_model_info;
    if (info && info.input_token_limit) {
      const inStr = formatTokens(info.input_token_limit);
      const outStr = formatTokens(info.output_token_limit);
      els.sidebarContext.textContent = `${inStr} in / ${outStr} out`;
    } else {
      els.sidebarContext.textContent = "—";
    }
    els.sidebarLanguage.textContent =
      cfg.output_language === "auto" ? "Auto" : cfg.output_language;
    els.sidebarChunking.textContent = cfg.chunking?.enabled
      ? `${cfg.chunking.chunk_duration_minutes}m / ${cfg.chunking.overlap_seconds}s`
      : "Off";
    els.sidebarChunking.className = `badge ${
      cfg.chunking?.enabled ? "badge-info" : "badge-muted"
    }`;
    els.rosterCountPill.textContent = String(
      state.members.filter((m) => (m.player_name || "").trim()).length
    );
  }

  function populateLanguageSelects(languages, selected) {
    const buildOptions = (select) => {
      select.innerHTML = "";
      for (const item of languages) {
        const opt = document.createElement("option");
        opt.value = item.id;
        opt.textContent = item.label;
        select.appendChild(opt);
      }
      select.value = selected || "auto";
    };
    buildOptions(els.quickLanguageSelect);
    buildOptions(els.settingsLanguageSelect);
  }

  function populatePresets() {
    const cfg = state.config;
    els.presetSelect.innerHTML = "";
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = "— Working Roster (Unsaved Preset) —";
    els.presetSelect.appendChild(noneOpt);

    for (const preset of cfg.presets || []) {
      const opt = document.createElement("option");
      opt.value = preset.name;
      opt.textContent = preset.name;
      els.presetSelect.appendChild(opt);
    }
    els.presetSelect.value = cfg.active_preset || "";
    els.presetNameInput.value = cfg.active_preset || "";
  }

  function renderRosterRows() {
    els.rosterRows.innerHTML = "";
    const list = state.members.length
      ? state.members
      : [{ player_name: "", character_name: "", is_dm: false }];
    state.members = list;

    list.forEach((member, idx) => {
      const row = document.createElement("div");
      row.className = "roster-row";

      const playerInput = document.createElement("input");
      playerInput.type = "text";
      playerInput.placeholder = "Player name";
      playerInput.value = member.player_name || "";

      const charInput = document.createElement("input");
      charInput.type = "text";
      charInput.placeholder = member.is_dm ? "Dungeon Master" : "Character name";
      charInput.value = member.is_dm ? "" : member.character_name || "";
      charInput.disabled = Boolean(member.is_dm);

      const dmWrap = document.createElement("div");
      dmWrap.className = "roster-dm-cell";
      const dmToggle = document.createElement("label");
      dmToggle.className = "toggle-control";
      dmToggle.title = "Dungeon Master";
      const dmCheck = document.createElement("input");
      dmCheck.type = "checkbox";
      dmCheck.checked = Boolean(member.is_dm);
      const dmSlider = document.createElement("span");
      dmSlider.className = "toggle-slider";
      dmSlider.setAttribute("aria-hidden", "true");
      dmToggle.appendChild(dmCheck);
      dmToggle.appendChild(dmSlider);
      dmWrap.appendChild(dmToggle);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "icon-remove-btn";
      removeBtn.textContent = "×";
      removeBtn.title = "Remove participant";

      const persistRoster = async () => {
        updateSidebar();
        await window.pywebview.api.set_working_roster(state.members);
      };

      playerInput.addEventListener("input", () => {
        state.members[idx].player_name = playerInput.value;
      });
      playerInput.addEventListener("blur", persistRoster);

      charInput.addEventListener("input", () => {
        state.members[idx].character_name = charInput.value;
      });
      charInput.addEventListener("blur", persistRoster);

      dmCheck.addEventListener("change", () => {
        state.members[idx].is_dm = dmCheck.checked;
        charInput.disabled = dmCheck.checked;
        charInput.placeholder = dmCheck.checked ? "Dungeon Master" : "Character name";
        if (dmCheck.checked) {
          charInput.value = "";
          state.members[idx].character_name = "";
        }
        persistRoster();
      });

      removeBtn.addEventListener("click", () => {
        state.members.splice(idx, 1);
        if (!state.members.length) {
          state.members.push({ player_name: "", character_name: "", is_dm: false });
        }
        renderRosterRows();
        persistRoster();
      });

      row.appendChild(playerInput);
      row.appendChild(charInput);
      row.appendChild(dmWrap);
      row.appendChild(removeBtn);
      els.rosterRows.appendChild(row);
    });
    updateSidebar();
  }

  function renderInputModeUI(mode) {
    const isFolder = mode === "folder";
    els.modeFileBtn.classList.toggle("active", !isFolder);
    els.modeFolderBtn.classList.toggle("active", isFolder);
    els.batchOptionsRow.classList.toggle("hidden", !isFolder);
    els.browseBtn.textContent = isFolder ? "Browse Folder" : "Browse File";
    els.modeHint.textContent = isFolder
      ? "Batch mode inspects all recordings in the folder and skips existing *_notes.md unless overwrite is enabled."
      : "Audio is normalized to mono 64 kbps MP3 in a temp folder before upload.";

    const selectedPath = state.config?.selected_input_path || "";
    if (selectedPath) {
      els.selectedPathLabel.textContent = selectedPath;
      els.selectedPathSub.textContent = isFolder
        ? "Folder ready — review pre-flight queue below"
        : "File ready — review token estimate below";
    } else {
      els.selectedPathLabel.textContent = isFolder
        ? "No session folder selected"
        : "No audio file selected";
      els.selectedPathSub.textContent = isFolder
        ? "Click to choose a folder of recordings"
        : "Click to browse (.aac, .m4a, .wav, .mp3, .ogg)";
    }
  }

  function renderPreflight(report) {
    if (!report) {
      els.preflightCard.classList.add("hidden");
      return;
    }
    els.preflightCard.classList.remove("hidden");

    if (report.model_input_token_limit) {
      els.preflightApiContext.textContent = `${report.model_id} API Context: ${report.model_input_token_limit.toLocaleString()} input / ${(report.model_output_token_limit || 0).toLocaleString()} output tokens`;
    } else {
      els.preflightApiContext.textContent =
        "Select and load a Gemini model in Settings to compare against live API context limits.";
    }

    els.preflightStats.innerHTML = `
      <span class="stat-pill"><strong>${report.pending_files}</strong> Pending</span>
      <span class="stat-pill"><strong>${report.skipped_files}</strong> Skipped</span>
      <span class="stat-pill"><strong>${report.total_estimated_requests}</strong> Est. Calls</span>
      <span class="stat-pill"><strong>${formatDuration(report.total_estimated_duration_seconds)}</strong> Total Audio</span>
    `;

    if (report.warnings && report.warnings.length) {
      els.preflightWarningBanner.classList.remove("hidden");
      els.preflightWarningText.textContent = report.warnings.join(" ");
      els.enableChunkingQuickBtn.classList.toggle(
        "hidden",
        Boolean(state.config?.chunking?.enabled)
      );
    } else {
      els.preflightWarningBanner.classList.add("hidden");
    }

    els.preflightQueueList.innerHTML = "";
    if (!report.files.length) {
      const empty = document.createElement("div");
      empty.className = "muted small";
      empty.textContent = "No supported audio files (.aac, .m4a, .wav, .mp3, .ogg) found.";
      els.preflightQueueList.appendChild(empty);
      return;
    }

    for (const item of report.files) {
      const row = document.createElement("div");
      row.className = "queue-item";

      const name = document.createElement("div");
      name.className = "queue-name";
      name.textContent = item.file_name;

      const meta = document.createElement("div");
      meta.className = "queue-meta";
      const tokenPart = item.max_request_tokens
        ? `~${formatTokens(item.max_request_tokens)} tok/req`
        : "size unknown";
      const chunkPart =
        item.estimated_chunks > 1 ? ` · ${item.estimated_chunks} chunks` : "";
      meta.textContent = `${formatDuration(item.duration_seconds)} · ${tokenPart}${chunkPart}`;

      const badge = document.createElement("span");
      const live = state.fileStatuses[item.source_path];
      if (live) {
        badge.className = `badge ${live.badgeClass}`;
        badge.textContent = live.label;
      } else if (item.will_skip) {
        badge.className = "badge badge-warning";
        badge.textContent = "Skip (_notes.md)";
      } else if (item.exceeds_model_context || item.exceeds_free_tier_tpm) {
        badge.className = "badge badge-warning";
        badge.textContent = "Split Recommended";
      } else {
        badge.className = "badge badge-success";
        badge.textContent = "Ready";
      }

      row.appendChild(name);
      row.appendChild(meta);
      row.appendChild(badge);
      els.preflightQueueList.appendChild(row);
    }
  }

  function updateStepper(stage) {
    const map = {
      discovering: 0,
      converting: 0,
      splitting: 1,
      uploading: 2,
      polling: 2,
      generating: 3,
      waiting: 3,
      synthesizing: 3,
      saving: 4,
      cleaning_up: 4,
      completed: 5,
    };
    const activeIdx = stage in map ? map[stage] : -1;
    const steps = Array.from(els.pipelineStepper.querySelectorAll(".step"));
    steps.forEach((stepEl, idx) => {
      stepEl.classList.remove("active", "done");
      if (activeIdx === 5 || idx < activeIdx) {
        stepEl.classList.add("done");
      } else if (idx === activeIdx) {
        stepEl.classList.add("active");
      }
    });
  }

  function setRunningUI(running) {
    els.startBtn.disabled = running;
    els.cancelBtn.classList.toggle("hidden", !running);
    els.browseBtn.disabled = running;
    els.modeFileBtn.disabled = running;
    els.modeFolderBtn.disabled = running;
    if (els.regenerateSummaryBtn) {
      els.regenerateSummaryBtn.disabled = running;
    }
    if (!running) {
      els.cooldownBanner.classList.add("hidden");
    }
  }

  function renderModelOptions(models, preferred) {
    els.modelSelect.innerHTML = "";
    if (!models.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = preferred || "No models loaded";
      els.modelSelect.appendChild(opt);
      if (preferred) {
        const savedOpt = document.createElement("option");
        savedOpt.value = preferred;
        savedOpt.textContent = preferred;
        els.modelSelect.appendChild(savedOpt);
        els.modelSelect.value = preferred;
      }
      return;
    }

    for (const m of models) {
      const opt = document.createElement("option");
      opt.value = m.id;
      const limitLabel = m.input_token_limit
        ? ` — ${formatTokens(m.input_token_limit)} in / ${formatTokens(m.output_token_limit)} out`
        : "";
      const base =
        m.display_name && m.display_name !== m.id ? `${m.display_name} (${m.id})` : m.id;
      opt.textContent = `${base}${limitLabel}`;
      els.modelSelect.appendChild(opt);
    }

    const ids = new Set(models.map((m) => m.id));
    if (preferred && ids.has(preferred)) {
      els.modelSelect.value = preferred;
    } else {
      els.modelSelect.value = models[0].id;
    }
  }

  function renderSummaryModelOptions(models, preferredSummary) {
    els.summaryModelSelect.innerHTML = "";
    const sameOpt = document.createElement("option");
    sameOpt.value = "";
    sameOpt.textContent = "Same as Phase 1 model";
    els.summaryModelSelect.appendChild(sameOpt);

    const ids = new Set();
    for (const m of models) {
      ids.add(m.id);
      const opt = document.createElement("option");
      opt.value = m.id;
      const base =
        m.display_name && m.display_name !== m.id ? `${m.display_name} (${m.id})` : m.id;
      opt.textContent = base;
      els.summaryModelSelect.appendChild(opt);
    }

    if (preferredSummary && !ids.has(preferredSummary)) {
      const savedOpt = document.createElement("option");
      savedOpt.value = preferredSummary;
      savedOpt.textContent = preferredSummary;
      els.summaryModelSelect.appendChild(savedOpt);
    }
    els.summaryModelSelect.value = preferredSummary || "";
  }

  function formatUsageBadge(usage) {
    if (!usage || !usage.total_tokens) return "";
    const parts = [
      `In: ${Number(usage.prompt_tokens || 0).toLocaleString()}`,
      `Out: ${Number(usage.candidates_tokens || 0).toLocaleString()}`,
      `Thoughts: ${Number(usage.thoughts_tokens || 0).toLocaleString()}`,
    ];
    if (usage.cached_tokens > 0) {
      parts.push(`Cached: ${Number(usage.cached_tokens).toLocaleString()}`);
    }
    parts.push(`Total: ${Number(usage.total_tokens).toLocaleString()} tokens`);
    return parts.join(" | ");
  }

  async function loadNotesPreview(pathStr) {
    if (!pathStr) return;
    const res = await window.pywebview.api.read_notes_file(pathStr);
    if (!res.ok) {
      showToast(res.error || "Unable to read notes file.", true);
      return;
    }
    state.activePreviewPath = res.path;
    state.activePreviewMarkdown = res.content;
    els.notesPreviewCard.classList.remove("hidden");
    els.previewFilePath.textContent = res.path;
    const usageText = formatUsageBadge(state.outputUsage?.[res.path]);
    els.previewUsageBadge.textContent = usageText;
    els.previewUsageBadge.classList.toggle("hidden", !usageText);
    els.markdownPreview.innerHTML = renderSafeMarkdown(res.content);
    renderPreviewTabs();
  }

  function renderPreviewTabs() {
    if (state.completedOutputs.length <= 1) {
      els.previewTabs.classList.add("hidden");
      return;
    }
    els.previewTabs.classList.remove("hidden");
    els.previewTabs.innerHTML = "";
    for (const pathStr of state.completedOutputs) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `preview-tab${pathStr === state.activePreviewPath ? " active" : ""}`;
      btn.textContent = pathStr.split(/[\\/]/).pop();
      btn.addEventListener("click", () => loadNotesPreview(pathStr));
      els.previewTabs.appendChild(btn);
    }
  }

  function handleBackendEvent(event) {
    const { type, payload } = event;
    if (type === "log") {
      appendLog(payload.message, payload.level || "info");
      return;
    }
    if (type === "progress") {
      if (payload.is_running === false) {
        setRunningUI(false);
        els.runStageBadge.textContent = payload.stage === "completed" ? "Completed" : "Idle";
        els.runStageBadge.className = `badge ${
          payload.stage === "completed" ? "badge-success" : "badge-muted"
        }`;
        return;
      }

      const stage = payload.stage || "idle";
      updateStepper(stage);
      const pct = Math.round(Math.max(0, Math.min(1, payload.progress || 0)) * 100);
      els.progressFill.style.width = `${pct}%`;
      els.runFileCounter.textContent =
        payload.total_files > 0
          ? `File ${payload.file_index} of ${payload.total_files}`
          : "";

      const stageLabel = stage.replaceAll("_", " ");
      els.runStageBadge.textContent =
        stageLabel.charAt(0).toUpperCase() + stageLabel.slice(1);
      if (payload.is_error || stage === "failed") {
        els.runStageBadge.className = "badge badge-error";
      } else if (stage === "completed") {
        els.runStageBadge.className = "badge badge-success";
      } else if (stage === "waiting" || stage === "skipped" || stage === "cancelled") {
        els.runStageBadge.className = "badge badge-warning";
      } else {
        els.runStageBadge.className = "badge badge-info";
      }

      if (stage === "waiting") {
        els.cooldownBanner.classList.remove("hidden");
        els.cooldownBanner.textContent = payload.message;
      } else {
        els.cooldownBanner.classList.add("hidden");
      }

      if (payload.file_path) {
        if (stage === "completed") {
          state.fileStatuses[payload.file_path] = {
            label: "Done",
            badgeClass: "badge-success",
          };
        } else if (stage === "failed") {
          state.fileStatuses[payload.file_path] = {
            label: "Failed",
            badgeClass: "badge-error",
          };
        } else if (stage === "skipped") {
          state.fileStatuses[payload.file_path] = {
            label: "Skipped",
            badgeClass: "badge-warning",
          };
        } else {
          state.fileStatuses[payload.file_path] = {
            label: els.runStageBadge.textContent,
            badgeClass: "badge-info",
          };
        }
        if (state.config?.preflight) {
          renderPreflight(state.config.preflight);
        }
      }

      const logLevel =
        payload.is_error || stage === "failed"
          ? "error"
          : stage === "completed"
            ? "success"
            : stage === "waiting" || stage === "skipped" || stage === "cancelled"
              ? "warning"
              : "info";
      appendLog(payload.message, logLevel);
      return;
    }

    if (type === "run_finished") {
      setRunningUI(false);
      const summary = payload.summary;
      state.completedOutputs = payload.completed_outputs || [];
      state.outputUsage = payload.output_usage || {};
      if (summary.cancelled) {
        showToast("Processing cancelled.");
      } else {
        const msg = `Completed: ${summary.processed} processed, ${summary.skipped} skipped, ${summary.failed} failed.`;
        appendLog(msg, "info");
        showToast(msg, summary.failed > 0 && summary.processed === 0);
      }
      if (state.completedOutputs.length) {
        loadNotesPreview(state.completedOutputs[0]);
      }
      return;
    }

    if (type === "run_error") {
      setRunningUI(false);
      appendLog(payload.message, "error");
      showModal(payload.title || "Processing Error", payload.message);
    }
  }

  async function refreshModels(apiKey) {
    els.loadModelsBtn.disabled = true;
    els.modelsStatusText.textContent = "Fetching Gemini 4+ models...";
    els.modelsStatusText.style.color = "";
    const res = await window.pywebview.api.refresh_models(
      apiKey,
      els.showPreviewToggle.checked
    );
    els.loadModelsBtn.disabled = false;
    state.models = res.models || [];
    renderModelOptions(state.models, state.config?.selected_model || "");
    renderSummaryModelOptions(state.models, state.config?.summary_model || "");
    els.modelsStatusText.textContent = res.status || "";
    els.modelsStatusText.style.color = res.is_error ? "var(--rose)" : "";

    const activeId = els.modelSelect.value;
    const matched = state.models.find((m) => m.id === activeId) || null;
    if (state.config && matched) {
      state.config.selected_model_info = matched;
      updateSidebar();
    }
  }

  function applyTheme(theme) {
    const normalized = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", normalized);
    if (els.themeLightBtn) {
      els.themeLightBtn.classList.toggle("is-active", normalized === "light");
      els.themeLightBtn.setAttribute("aria-pressed", String(normalized === "light"));
    }
    if (els.themeDarkBtn) {
      els.themeDarkBtn.classList.toggle("is-active", normalized === "dark");
      els.themeDarkBtn.setAttribute("aria-pressed", String(normalized === "dark"));
    }
  }

  function applyStateToUI(cfg) {
    state.config = cfg;
    state.members = cfg.members || [];
    state.outputUsage = cfg.output_usage || {};
    applyTheme(cfg.theme || "dark");
    populateLanguageSelects(cfg.supported_languages || [], cfg.output_language);
    els.apiKeyInput.value = cfg.api_key || "";
    els.showPreviewToggle.checked = Boolean(cfg.show_preview_models);
    renderModelOptions(state.models, cfg.selected_model || "");
    renderSummaryModelOptions(state.models, cfg.summary_model || "");

    const FREE_TIER_PRIVACY_MSG =
      "Privacy Notice: Under Google's Gemini API Free Tier terms, audio files and prompts sent to the API may be used by Google to train and improve its models. Switch to a Paid Tier (billing enabled) if you want your recordings excluded from model training.";
    const PAID_TIER_NOTICE_MSG =
      "Paid Tier selected: no cooldown between chunks. According to Google's API terms, paid-tier prompts and audio are not used to train models.";

    const applyTierUI = (isFreeTier, storedDelay) => {
      state.isFreeTier = Boolean(isFreeTier);
      els.planFreeBtn.classList.toggle("active", state.isFreeTier);
      els.planPaidBtn.classList.toggle("active", !state.isFreeTier);

      if (state.isFreeTier) {
        els.tierNoticeBox.className = "notice-banner notice-warning";
        els.tierNoticeBox.textContent = FREE_TIER_PRIVACY_MSG;
        els.chunkDelayInput.disabled = false;
        els.chunkDelayInput.value = String(
          storedDelay ?? state.savedFreeTierDelay ?? 65
        );
        els.cooldownPaidHint.classList.add("hidden");
      } else {
        if (!els.chunkDelayInput.disabled && Number(els.chunkDelayInput.value) > 0) {
          state.savedFreeTierDelay = Number(els.chunkDelayInput.value);
        }
        els.tierNoticeBox.className = "notice-banner notice-neutral";
        els.tierNoticeBox.textContent = PAID_TIER_NOTICE_MSG;
        els.chunkDelayInput.disabled = true;
        els.chunkDelayInput.value = "0";
        els.cooldownPaidHint.classList.remove("hidden");
      }
    };

    const chunking = cfg.chunking || {};
    state.savedFreeTierDelay = chunking.request_delay_seconds ?? 65;
    els.chunkingEnabledToggle.checked = Boolean(chunking.enabled ?? true);
    els.chunkMinutesInput.value = String(chunking.chunk_duration_minutes ?? 60);
    els.chunkOverlapInput.value = String(chunking.overlap_seconds ?? 60);
    applyTierUI(chunking.is_free_tier ?? true, state.savedFreeTierDelay);
    els.chunkingFields.classList.toggle("hidden", !els.chunkingEnabledToggle.checked);
    els.overwriteExistingToggle.checked = Boolean(cfg.overwrite_existing);
    els.trimSilenceToggle.checked = Boolean(cfg.trim_silence);
    els.phase1ThinkingSelect.value = cfg.phase1_thinking_mode || "low";
    els.phase2ThinkingSelect.value = cfg.phase2_thinking_mode || "default";
    els.chunkPromptTextarea.value = cfg.chunk_prompt || "";
    els.summaryPromptTextarea.value = cfg.summary_prompt || "";
    els.campaignGlossaryTextarea.value = cfg.glossary || "";

    populatePresets();
    renderRosterRows();
    renderInputModeUI(cfg.input_mode || "file");
    renderPreflight(cfg.preflight);
    updateSidebar();
  }

  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    const handleThemeClick = async (theme) => {
      applyTheme(theme);
      if (state.config) {
        state.config.theme = theme;
      }
      const res = await window.pywebview.api.set_theme(theme);
      if (!res.ok) {
        showToast(res.error || "Failed to save theme.", true);
      }
    };

    els.themeLightBtn.addEventListener("click", () => handleThemeClick("light"));
    els.themeDarkBtn.addEventListener("click", () => handleThemeClick("dark"));

    const handleModeClick = async (mode) => {
      if (state.config?.input_mode === mode) return;
      state.fileStatuses = {};
      const res = await window.pywebview.api.set_input_mode(mode);
      if (res.ok && state.config) {
        state.config.input_mode = res.input_mode;
        state.config.selected_input_path = "";
        state.config.preflight = null;
        renderInputModeUI(res.input_mode);
        renderPreflight(null);
      }
    };

    els.modeFileBtn.addEventListener("click", () => handleModeClick("file"));
    els.modeFolderBtn.addEventListener("click", () => handleModeClick("folder"));

    const triggerBrowse = async () => {
      if (els.browseBtn.disabled) return;
      state.fileStatuses = {};
      const res = await window.pywebview.api.browse_input(
        state.config?.input_mode || "file"
      );
      if (res.cancelled) return;
      if (!res.ok && res.error) {
        showToast(res.error, true);
      }
      if (state.config) {
        state.config.selected_input_path = res.selected_input_path || "";
        state.config.preflight = res.preflight || null;
        renderInputModeUI(state.config.input_mode);
        renderPreflight(res.preflight || null);
      }
      if (res.existing_notes_path) {
        state.completedOutputs = [res.existing_notes_path];
        await loadNotesPreview(res.existing_notes_path);
      }
    };
    els.browseTrigger.addEventListener("click", (e) => {
      if (e.target !== els.browseBtn) triggerBrowse();
    });
    els.browseBtn.addEventListener("click", triggerBrowse);

    els.overwriteExistingToggle.addEventListener("change", async () => {
      const res = await window.pywebview.api.set_overwrite_existing(
        els.overwriteExistingToggle.checked
      );
      if (res.ok && state.config) {
        state.config.overwrite_existing = res.overwrite_existing;
        state.config.preflight = res.preflight || null;
        renderPreflight(state.config.preflight);
      }
    });

    els.enableChunkingQuickBtn.addEventListener("click", async () => {
      const res = await window.pywebview.api.enable_chunking_quick();
      if (res.ok && res.state) {
        applyStateToUI(res.state);
        showToast("Free Tier chunking enabled (60m chunks / 60s overlap / 65s cooldown).");
      }
    });

    const syncLanguage = async (newLang) => {
      const res = await window.pywebview.api.set_output_language(newLang);
      if (res.ok && state.config) {
        state.config.output_language = res.output_language;
        els.quickLanguageSelect.value = res.output_language;
        els.settingsLanguageSelect.value = res.output_language;
        updateSidebar();
      }
    };
    els.quickLanguageSelect.addEventListener("change", () =>
      syncLanguage(els.quickLanguageSelect.value)
    );

    els.startBtn.addEventListener("click", async () => {
      state.fileStatuses = {};
      updateStepper("");
      els.progressFill.style.width = "0%";
      const res = await window.pywebview.api.start_transcription(state.members);
      if (!res.ok) {
        if (res.navigate === "settings") {
          showModal("Configuration Required", res.error);
          switchView("settings");
        } else {
          showToast(res.error || "Unable to start.", true);
        }
        return;
      }
      setRunningUI(true);
    });

    els.cancelBtn.addEventListener("click", () => {
      window.pywebview.api.cancel_transcription();
    });

    els.copyLogsBtn.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const lines = Array.from(els.logStream.querySelectorAll(".log-line"))
        .map((node) => node.textContent || "")
        .filter((line) => line.length > 0);
      const text = lines.join("\n");
      if (!text) {
        showToast("Activity log is empty.");
        return;
      }
      try {
        await navigator.clipboard.writeText(text);
        showToast("Activity log copied to clipboard.");
      } catch {
        showToast("Clipboard access unavailable.", true);
      }
    });

    els.clearLogsBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      els.logStream.innerHTML = "";
    });

    els.regenerateSummaryBtn.addEventListener("click", async () => {
      if (!state.activePreviewPath) return;
      setRunningUI(true);
      updateStepper("synthesizing");
      const res = await window.pywebview.api.regenerate_summary(
        state.activePreviewPath,
        state.members
      );
      if (!res.ok) {
        setRunningUI(false);
        showToast(res.error || "Unable to regenerate summary.", true);
        if (res.navigate) switchView(res.navigate);
      }
    });

    els.copyNotesBtn.addEventListener("click", async () => {
      if (!state.activePreviewMarkdown) return;
      try {
        await navigator.clipboard.writeText(state.activePreviewMarkdown);
        showToast("Markdown copied to clipboard.");
      } catch {
        showToast("Clipboard access unavailable.", true);
      }
    });

    els.openFileBtn.addEventListener("click", async () => {
      if (!state.activePreviewPath) return;
      const res = await window.pywebview.api.open_file(state.activePreviewPath);
      if (!res.ok) showToast(res.error, true);
    });

    els.openFolderBtn.addEventListener("click", async () => {
      if (!state.activePreviewPath) return;
      const res = await window.pywebview.api.open_folder(state.activePreviewPath);
      if (!res.ok) showToast(res.error, true);
    });

    // Roster actions
    els.addMemberBtn.addEventListener("click", () => {
      state.members.push({ player_name: "", character_name: "", is_dm: false });
      renderRosterRows();
    });

    els.presetSelect.addEventListener("change", async () => {
      const res = await window.pywebview.api.select_preset(els.presetSelect.value);
      if (res.ok && state.config) {
        state.config.active_preset = res.active_preset;
        state.members = res.members || [];
        els.presetNameInput.value = res.active_preset || "";
        els.campaignGlossaryTextarea.value = res.glossary || "";
        renderRosterRows();
      }
    });

    let glossarySaveTimer = null;
    els.campaignGlossaryTextarea.addEventListener("input", () => {
      if (glossarySaveTimer) clearTimeout(glossarySaveTimer);
      glossarySaveTimer = setTimeout(async () => {
        await window.pywebview.api.set_working_glossary(
          els.campaignGlossaryTextarea.value
        );
      }, 280);
    });

    els.savePresetBtn.addEventListener("click", async () => {
      const res = await window.pywebview.api.save_preset(
        els.presetNameInput.value,
        state.members,
        els.campaignGlossaryTextarea.value
      );
      if (!res.ok) {
        showToast(res.error, true);
        return;
      }
      state.config.presets = res.presets;
      state.config.active_preset = res.active_preset;
      state.members = res.members;
      els.campaignGlossaryTextarea.value = res.glossary || "";
      populatePresets();
      renderRosterRows();
      showToast(`Saved preset '${res.active_preset}'.`);
    });

    els.deletePresetBtn.addEventListener("click", async () => {
      const target = els.presetSelect.value || els.presetNameInput.value;
      const res = await window.pywebview.api.delete_preset(target);
      if (!res.ok) {
        showToast(res.error, true);
        return;
      }
      state.config.presets = res.presets;
      state.config.active_preset = res.active_preset;
      state.members = res.members;
      els.campaignGlossaryTextarea.value = res.glossary || "";
      populatePresets();
      renderRosterRows();
      showToast("Campaign preset deleted.");
    });

    // Settings actions
    els.toggleKeyVisBtn.addEventListener("click", () => {
      const showing = els.apiKeyInput.type === "text";
      els.apiKeyInput.type = showing ? "password" : "text";
      els.toggleKeyVisBtn.textContent = showing ? "Show" : "Hide";
    });

    els.loadModelsBtn.addEventListener("click", () =>
      refreshModels(els.apiKeyInput.value)
    );

    els.apiKeyInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        refreshModels(els.apiKeyInput.value);
      }
    });

    els.showPreviewToggle.addEventListener("change", async () => {
      const res = await window.pywebview.api.set_show_preview_models(
        els.showPreviewToggle.checked
      );
      if (res.models && res.models.length) {
        state.models = res.models;
        renderModelOptions(state.models, els.modelSelect.value);
        renderSummaryModelOptions(state.models, els.summaryModelSelect.value);
      } else if (state.models.length) {
        renderModelOptions(res.models || [], "");
        renderSummaryModelOptions(res.models || [], els.summaryModelSelect.value);
      }
      if (res.status) {
        els.modelsStatusText.textContent = res.status;
        els.modelsStatusText.style.color = res.is_error ? "var(--rose)" : "";
      }
    });

    const FREE_TIER_PRIVACY_MSG =
      "Privacy Notice: Under Google's Gemini API Free Tier terms, audio files and prompts sent to the API may be used by Google to train and improve its models. Switch to a Paid Tier (billing enabled) if you want your recordings excluded from model training.";
    const PAID_TIER_NOTICE_MSG =
      "Paid Tier selected: no cooldown between chunks. According to Google's API terms, paid-tier prompts and audio are not used to train models.";

    const setPlanSelection = async (isFreeTier) => {
      state.isFreeTier = Boolean(isFreeTier);
      els.planFreeBtn.classList.toggle("active", state.isFreeTier);
      els.planPaidBtn.classList.toggle("active", !state.isFreeTier);
      if (state.isFreeTier) {
        els.tierNoticeBox.className = "notice-banner notice-warning";
        els.tierNoticeBox.textContent = FREE_TIER_PRIVACY_MSG;
        els.chunkDelayInput.disabled = false;
        els.chunkDelayInput.value = String(state.savedFreeTierDelay ?? 65);
        els.cooldownPaidHint.classList.add("hidden");
      } else {
        if (!els.chunkDelayInput.disabled && Number(els.chunkDelayInput.value) > 0) {
          state.savedFreeTierDelay = Number(els.chunkDelayInput.value);
        }
        els.tierNoticeBox.className = "notice-banner notice-neutral";
        els.tierNoticeBox.textContent = PAID_TIER_NOTICE_MSG;
        els.chunkDelayInput.disabled = true;
        els.chunkDelayInput.value = "0";
        els.cooldownPaidHint.classList.remove("hidden");
      }

      if (state.config?.chunking) {
        state.config.chunking.is_free_tier = state.isFreeTier;
      }
      const res = await window.pywebview.api.set_api_plan(state.isFreeTier);
      if (!res.ok) {
        showToast(res.error || "Failed to save API plan.", true);
        return;
      }
      if (res.preflight) {
        if (state.config) {
          state.config.preflight = res.preflight;
        }
        renderPreflight(res.preflight);
      }
    };

    els.planFreeBtn.addEventListener("click", () => setPlanSelection(true));
    els.planPaidBtn.addEventListener("click", () => setPlanSelection(false));

    els.chunkingEnabledToggle.addEventListener("change", () => {
      els.chunkingFields.classList.toggle("hidden", !els.chunkingEnabledToggle.checked);
    });

    els.resetChunkPromptBtn.addEventListener("click", () => {
      els.chunkPromptTextarea.value = state.config?.default_chunk_prompt || "";
      showToast("Chunk Diarization Prompt reset to default (click Save Settings to persist).");
    });

    els.resetSummaryPromptBtn.addEventListener("click", () => {
      els.summaryPromptTextarea.value = state.config?.default_summary_prompt || "";
      showToast("Final Summary Prompt reset to default (click Save Settings to persist).");
    });

    els.saveSettingsBtn.addEventListener("click", async () => {
      const delayToSave = state.isFreeTier
        ? els.chunkDelayInput.value
        : String(state.savedFreeTierDelay ?? 65);
      const res = await window.pywebview.api.save_settings({
        api_key: els.apiKeyInput.value,
        selected_model: els.modelSelect.value,
        summary_model: els.summaryModelSelect.value,
        show_preview_models: els.showPreviewToggle.checked,
        output_language: els.settingsLanguageSelect.value,
        phase1_thinking_mode: els.phase1ThinkingSelect.value,
        phase2_thinking_mode: els.phase2ThinkingSelect.value,
        trim_silence: els.trimSilenceToggle.checked,
        chunk_prompt: els.chunkPromptTextarea.value,
        summary_prompt: els.summaryPromptTextarea.value,
        chunking: {
          enabled: els.chunkingEnabledToggle.checked,
          is_free_tier: state.isFreeTier,
          chunk_duration_minutes: els.chunkMinutesInput.value,
          overlap_seconds: els.chunkOverlapInput.value,
          request_delay_seconds: delayToSave,
        },
      });
      if (!res.ok) {
        showToast(res.error || "Failed to save settings.", true);
        return;
      }
      if (res.models_result) {
        state.models = res.models_result.models || [];
        renderModelOptions(state.models, res.state.selected_model);
        renderSummaryModelOptions(state.models, res.state.summary_model || "");
        els.modelsStatusText.textContent = res.models_result.status || "";
        els.modelsStatusText.style.color = res.models_result.is_error ? "var(--rose)" : "";
      }
      applyStateToUI(res.state);
      if (res.keep_open) {
        showToast("API key saved & models loaded. Pick a model and click Save Settings.");
      } else {
        showToast("Settings saved locally.");
      }
    });

    els.modalCloseBtn.addEventListener("click", () =>
      els.errorModal.classList.add("hidden")
    );
  }

  async function initApp() {
    [
      ["sidebarModel", "sidebar-model"],
      ["sidebarContext", "sidebar-context"],
      ["sidebarLanguage", "sidebar-language"],
      ["sidebarChunking", "sidebar-chunking"],
      ["rosterCountPill", "roster-count-pill"],
      ["quickLanguageSelect", "quick-language-select"],
      ["modeHint", "mode-hint"],
      ["modeFileBtn", "mode-file-btn"],
      ["modeFolderBtn", "mode-folder-btn"],
      ["browseTrigger", "browse-trigger"],
      ["browseBtn", "browse-btn"],
      ["selectedPathLabel", "selected-path-label"],
      ["selectedPathSub", "selected-path-sub"],
      ["batchOptionsRow", "batch-options-row"],
      ["overwriteExistingToggle", "overwrite-existing-toggle"],
      ["preflightCard", "preflight-card"],
      ["preflightApiContext", "preflight-api-context"],
      ["preflightStats", "preflight-stats"],
      ["preflightWarningBanner", "preflight-warning-banner"],
      ["preflightWarningText", "preflight-warning-text"],
      ["enableChunkingQuickBtn", "enable-chunking-quick-btn"],
      ["preflightQueueList", "preflight-queue-list"],
      ["startBtn", "start-btn"],
      ["cancelBtn", "cancel-btn"],
      ["runStageBadge", "run-stage-badge"],
      ["runFileCounter", "run-file-counter"],
      ["pipelineStepper", "pipeline-stepper"],
      ["progressFill", "progress-fill"],
      ["cooldownBanner", "cooldown-banner"],
      ["themeLightBtn", "theme-light-btn"],
      ["themeDarkBtn", "theme-dark-btn"],
      ["logStream", "log-stream"],
      ["copyLogsBtn", "copy-logs-btn"],
      ["clearLogsBtn", "clear-logs-btn"],
      ["notesPreviewCard", "notes-preview-card"],
      ["previewFilePath", "preview-file-path"],
      ["previewUsageBadge", "preview-usage-badge"],
      ["copyNotesBtn", "copy-notes-btn"],
      ["openFileBtn", "open-file-btn"],
      ["openFolderBtn", "open-folder-btn"],
      ["previewTabs", "preview-tabs"],
      ["regenerateSummaryBtn", "regenerate-summary-btn"],
      ["markdownPreview", "markdown-preview"],
      ["addMemberBtn", "add-member-btn"],
      ["presetSelect", "preset-select"],
      ["presetNameInput", "preset-name-input"],
      ["savePresetBtn", "save-preset-btn"],
      ["deletePresetBtn", "delete-preset-btn"],
      ["rosterRows", "roster-rows"],
      ["campaignGlossaryTextarea", "campaign-glossary-textarea"],
      ["saveSettingsBtn", "save-settings-btn"],
      ["apiKeyInput", "api-key-input"],
      ["toggleKeyVisBtn", "toggle-key-vis-btn"],
      ["loadModelsBtn", "load-models-btn"],
      ["modelsStatusText", "models-status-text"],
      ["modelSelect", "model-select"],
      ["summaryModelSelect", "summary-model-select"],
      ["showPreviewToggle", "show-preview-toggle"],
      ["settingsLanguageSelect", "settings-language-select"],
      ["phase1ThinkingSelect", "phase1-thinking-select"],
      ["phase2ThinkingSelect", "phase2-thinking-select"],
      ["planFreeBtn", "plan-free-btn"],
      ["planPaidBtn", "plan-paid-btn"],
      ["tierNoticeBox", "tier-notice-box"],
      ["chunkingEnabledToggle", "chunking-enabled-toggle"],
      ["trimSilenceToggle", "trim-silence-toggle"],
      ["chunkingFields", "chunking-fields"],
      ["chunkMinutesInput", "chunk-minutes-input"],
      ["chunkOverlapInput", "chunk-overlap-input"],
      ["chunkDelayInput", "chunk-delay-input"],
      ["cooldownPaidHint", "cooldown-paid-hint"],
      ["chunkPromptTextarea", "chunk-prompt-textarea"],
      ["resetChunkPromptBtn", "reset-chunk-prompt-btn"],
      ["summaryPromptTextarea", "summary-prompt-textarea"],
      ["resetSummaryPromptBtn", "reset-summary-prompt-btn"],
      ["toastHost", "toast-host"],
      ["errorModal", "error-modal"],
      ["modalTitle", "modal-title"],
      ["modalMessage", "modal-message"],
      ["modalCloseBtn", "modal-close-btn"],
    ].forEach(([key, id]) => {
      els[key] = $(id);
    });

    window.dndScribe = { onEvent: handleBackendEvent };
    bindEvents();

    const cfg = await window.pywebview.api.get_initial_state();
    applyStateToUI(cfg);
    if (cfg.load_error) {
      showModal("Configuration Error", cfg.load_error);
    }
    appendLog("Ready. Select a recording or session folder to inspect and transcribe.", "muted");

    if (cfg.api_key) {
      await refreshModels(cfg.api_key);
    }
  }

  window.addEventListener("pywebviewready", initApp);
})();
