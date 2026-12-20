(() => {
  "use strict";

  const state = {
    config: null,
    models: [],
    modelsStatusCache: null,
    members: [],
    completedOutputs: [],
    outputUsage: {},
    outputCosts: {},
    activePreviewPath: "",
    activePreviewMarkdown: "",
    activePreviewSummary: "",
    activePreviewTranscript: "",
    activeNotesTab: "summary",
    glossarySuggestions: [],
    fileStatuses: {},
    isFreeTier: true,
    savedFreeTierDelay: 65,
    isRunning: false,
    lastStage: "idle",
    elapsedTimerId: null,
    runStartedAt: 0,
    searchMatches: [],
    activeSearchIndex: -1,
    settingsSaveTimer: null,
    settingsSaveInFlight: false,
    settingsSaveQueued: false,
    glossarySaveTimer: null,
    dragDepth: 0,
    speakerColorMap: new Map(),
    speakerColorNext: 0,
    speakerRosterSeeds: [],
  };

  const els = {};

  function $(id) {
    return document.getElementById(id);
  }

  function t(key, params) {
    if (window.dndI18n && typeof window.dndI18n.t === "function") {
      return window.dndI18n.t(key, params);
    }
    return String(key || "");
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

  function formatElapsed(ms) {
    const totalSec = Math.max(0, Math.floor(ms / 1000));
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    if (h > 0) {
      return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    }
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function formatTokens(n) {
    if (n == null) return "—";
    if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
    if (n >= 1_000) return `${Math.round(n / 1_000)}K`;
    return String(n);
  }

  function formatUsd(value) {
    const num = Number(value);
    if (!Number.isFinite(num) || num <= 0) return "$0.00";
    if (num < 0.005) return "< $0.01";
    return `$${num.toFixed(2)}`;
  }

  function shortModelLabel(modelId) {
    const raw = String(modelId || "").trim().replace(/^models\//, "");
    if (!raw) return "";
    return raw.length > 22 ? `${raw.slice(0, 21)}…` : raw;
  }

  function escapeHtml(raw) {
    return String(raw)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function escapeRegExp(raw) {
    return String(raw).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  const SPEAKER_COLOR_SLOTS = 8;

  function resetSpeakerColors() {
    state.speakerColorMap = new Map();
    state.speakerColorNext = 0;
    state.speakerRosterSeeds = [];

    for (const member of state.members || []) {
      if (member.is_dm) continue;
      const slot = state.speakerColorNext % SPEAKER_COLOR_SLOTS;
      state.speakerColorNext += 1;
      const cls = `speaker-c${slot}`;
      const tokens = [];
      const player = String(member.player_name || "").trim().toLowerCase();
      const character = String(member.character_name || "").trim().toLowerCase();
      if (player) {
        state.speakerColorMap.set(player, cls);
        tokens.push(player);
      }
      if (character) {
        state.speakerColorMap.set(character, cls);
        tokens.push(character);
      }
      if (tokens.length) {
        state.speakerRosterSeeds.push({ tokens, cls });
      }
    }
  }

  function getSpeakerColorClass(rawLabel) {
    const cleaned = String(rawLabel || "")
      .replace(/[\[\]:]/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();
    if (/\b(dm|dungeon\s+master)\b/.test(cleaned)) {
      return "speaker-dm";
    }
    if (state.speakerColorMap.has(cleaned)) {
      return state.speakerColorMap.get(cleaned);
    }
    for (const seed of state.speakerRosterSeeds) {
      if (seed.tokens.some((tok) => cleaned === tok || cleaned.includes(tok))) {
        state.speakerColorMap.set(cleaned, seed.cls);
        return seed.cls;
      }
    }
    const cls = `speaker-c${state.speakerColorNext % SPEAKER_COLOR_SLOTS}`;
    state.speakerColorNext += 1;
    state.speakerColorMap.set(cleaned, cls);
    return cls;
  }

  function renderInlineMarkdown(escapedLine) {
    return escapedLine
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*(\[[^\]]+\]:?)\*\*/g, (_match, label) => {
        const cls = getSpeakerColorClass(label);
        return `<span class="speaker-tag ${cls}">${label}</span>`;
      })
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>");
  }

  function splitTableRow(line) {
    let trimmed = line.trim();
    if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
    if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
    return trimmed.split("|").map((cell) => cell.trim());
  }

  function isTableSeparatorLine(line) {
    const trimmed = line.trim();
    if (!trimmed.includes("|") && !trimmed.includes("-")) return false;
    const cells = splitTableRow(trimmed);
    return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
  }

  function renderSafeMarkdown(mdText) {
    const lines = String(mdText || "").split(/\r?\n/);
    const html = [];
    let listType = null; // "ul" | "ol" | null
    let inBlockquote = false;
    let quoteLines = [];

    const closeList = () => {
      if (listType) {
        html.push(`</${listType}>`);
        listType = null;
      }
    };

    const closeBlockquote = () => {
      if (inBlockquote) {
        const body = quoteLines
          .map((q) => `<p>${renderInlineMarkdown(escapeHtml(q))}</p>`)
          .join("\n");
        html.push(`<blockquote>${body}</blockquote>`);
        inBlockquote = false;
        quoteLines = [];
      }
    };

    const closeBlocks = () => {
      closeList();
      closeBlockquote();
    };

    for (let i = 0; i < lines.length; i += 1) {
      const trimmed = lines[i].trimEnd().trim();

      if (!trimmed) {
        closeBlocks();
        continue;
      }

      if (/^---+$/.test(trimmed) || /^\*\*\*+$/.test(trimmed)) {
        closeBlocks();
        html.push("<hr />");
        continue;
      }

      // Pipe table detection (header + separator row)
      if (
        trimmed.includes("|") &&
        i + 1 < lines.length &&
        isTableSeparatorLine(lines[i + 1])
      ) {
        closeBlocks();
        const headers = splitTableRow(trimmed);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().includes("|")) {
          rows.push(splitTableRow(lines[i]));
          i += 1;
        }
        i -= 1;

        const thead = `<thead><tr>${headers
          .map((h) => `<th>${renderInlineMarkdown(escapeHtml(h))}</th>`)
          .join("")}</tr></thead>`;
        const tbody = `<tbody>${rows
          .map(
            (row) =>
              `<tr>${headers
                .map(
                  (_, colIdx) =>
                    `<td>${renderInlineMarkdown(escapeHtml(row[colIdx] || ""))}</td>`
                )
                .join("")}</tr>`
          )
          .join("")}</tbody>`;
        html.push(`<table>${thead}${tbody}</table>`);
        continue;
      }

      const bq = /^>\s?(.*)$/.exec(trimmed);
      if (bq) {
        closeList();
        inBlockquote = true;
        if (bq[1].trim()) quoteLines.push(bq[1].trim());
        continue;
      }

      const h3 = /^###\s+(.+)$/.exec(trimmed);
      if (h3) {
        closeBlocks();
        html.push(`<h3>${renderInlineMarkdown(escapeHtml(h3[1]))}</h3>`);
        continue;
      }

      const h2 = /^##\s+(.+)$/.exec(trimmed);
      if (h2) {
        closeBlocks();
        html.push(`<h2>${renderInlineMarkdown(escapeHtml(h2[1]))}</h2>`);
        continue;
      }

      const h1 = /^#\s+(.+)$/.exec(trimmed);
      if (h1) {
        closeBlocks();
        html.push(`<h1>${renderInlineMarkdown(escapeHtml(h1[1]))}</h1>`);
        continue;
      }

      const ul = /^[-*]\s+(.+)$/.exec(trimmed);
      if (ul) {
        closeBlockquote();
        if (listType !== "ul") {
          closeList();
          html.push("<ul>");
          listType = "ul";
        }
        html.push(`<li>${renderInlineMarkdown(escapeHtml(ul[1]))}</li>`);
        continue;
      }

      const ol = /^\d+[.)]\s+(.+)$/.exec(trimmed);
      if (ol) {
        closeBlockquote();
        if (listType !== "ol") {
          closeList();
          html.push("<ol>");
          listType = "ol";
        }
        html.push(`<li>${renderInlineMarkdown(escapeHtml(ol[1]))}</li>`);
        continue;
      }

      closeBlocks();
      html.push(`<p>${renderInlineMarkdown(escapeHtml(trimmed))}</p>`);
    }

    closeBlocks();
    return html.join("\n");
  }

  function showToast(message, isError = false) {
    const toast = document.createElement("div");
    toast.className = `toast${isError ? " toast-error" : ""}`;
    toast.textContent = message;
    els.toastHost.appendChild(toast);
    setTimeout(() => toast.remove(), 3800);
  }

  function showModal(title, message) {
    els.modalTitle.textContent = title || t("common.notice");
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

  function switchSettingsTab(tabName) {
    const target = tabName === "advanced" ? "advanced" : "basic";
    document.querySelectorAll(".subtab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.settingsTab === target);
    });
    els.settingsTabBasic.classList.toggle("active", target === "basic");
    els.settingsTabAdvanced.classList.toggle("active", target === "advanced");
  }

  function playCompletionChime() {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const now = ctx.currentTime;

      const playTone = (freq, startOffset, duration) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, now + startOffset);
        gain.gain.setValueAtTime(0.0001, now + startOffset);
        gain.gain.exponentialRampToValueAtTime(0.09, now + startOffset + 0.03);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + startOffset + duration);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + startOffset);
        osc.stop(now + startOffset + duration + 0.04);
      };

      playTone(523.25, 0, 0.36); // C5
      playTone(783.99, 0.14, 0.52); // G5
      setTimeout(() => {
        if (typeof ctx.close === "function") ctx.close().catch(() => {});
      }, 900);
    } catch {
      // Ignore Web Audio errors in headless or muted environments.
    }
  }

  function startElapsedTimer() {
    stopElapsedTimer(false);
    state.runStartedAt = Date.now();
    els.runElapsedTimer.textContent = "00:00";
    els.runElapsedTimer.classList.remove("hidden");
    state.elapsedTimerId = setInterval(() => {
      els.runElapsedTimer.textContent = formatElapsed(Date.now() - state.runStartedAt);
    }, 1000);
  }

  function stopElapsedTimer(hide = false) {
    if (state.elapsedTimerId !== null) {
      clearInterval(state.elapsedTimerId);
      state.elapsedTimerId = null;
    }
    if (hide) {
      els.runElapsedTimer.classList.add("hidden");
    }
  }

  function getLocalizedStageLabel(stage) {
    const map = {
      idle: "pipeline.stageIdle",
      discovering: "pipeline.stageDiscovering",
      converting: "pipeline.stageConverting",
      splitting: "pipeline.stageSplitting",
      uploading: "pipeline.stageUploading",
      polling: "pipeline.stagePolling",
      generating: "pipeline.stageGenerating",
      waiting: "pipeline.stageWaiting",
      synthesizing: "pipeline.stageSynthesizing",
      saving: "pipeline.stageSaving",
      cleaning_up: "pipeline.stageCleaningUp",
      completed: "pipeline.stageCompleted",
      failed: "pipeline.stageFailed",
      skipped: "pipeline.stageSkipped",
      cancelled: "pipeline.stageCancelled",
    };
    const key = map[stage];
    if (key) return t(key);
    const cleaned = String(stage || "idle").replaceAll("_", " ");
    return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
  }

  function updateAutoSaveStatus(mode) {
    els.autosaveStatus.classList.remove("is-saving", "is-error");
    if (mode === "saving") {
      els.autosaveStatus.classList.add("is-saving");
      els.autosaveStatus.textContent = t("settings.autoSaveSaving");
    } else if (mode === "error") {
      els.autosaveStatus.classList.add("is-error");
      els.autosaveStatus.textContent = t("settings.autoSaveError");
    } else {
      els.autosaveStatus.textContent = t("settings.autoSaveSaved");
    }
  }

  function updateSidebar() {
    const cfg = state.config;
    if (!cfg) return;
    const hasKey = Boolean((cfg.api_key || "").trim());
    const hasModel = Boolean((cfg.selected_model || "").trim());
    const ready = hasKey && hasModel;

    els.apiHealthDot.className = `health-dot ${ready ? "is-ready" : "is-warn"}`;
    els.apiHealthText.textContent = ready
      ? t("sidebar.healthReady", { model: shortModelLabel(cfg.selected_model) })
      : t("sidebar.healthSetup");

    els.rosterCountPill.textContent = String(
      state.members.filter((m) => (m.player_name || "").trim()).length
    );
  }

  function updateOnboardingCard() {
    const cfg = state.config;
    if (!cfg) return;
    const hasKey = Boolean((cfg.api_key || "").trim());
    const hasModel = Boolean((cfg.selected_model || "").trim());
    const hasRoster = state.members.some((m) => (m.player_name || "").trim());

    els.onboardingCard.classList.toggle("hidden", hasKey && hasModel);

    els.onboardStepKey.classList.toggle("is-done", hasKey);
    els.onboardStepKey.textContent = hasKey ? "✓" : "1";

    els.onboardStepModel.classList.toggle("is-done", hasModel);
    els.onboardStepModel.textContent = hasModel ? "✓" : "2";

    els.onboardStepRoster.classList.toggle("is-done", hasRoster);
    els.onboardStepRoster.textContent = hasRoster ? "✓" : "3";
  }

  function detectActiveQualityPreset() {
    const cfg = state.config;
    if (!cfg) return "";
    const chunking = cfg.chunking || {};
    const p1 = cfg.phase1_thinking_mode || "low";
    const p2 = cfg.phase2_thinking_mode || "default";
    const enabled = Boolean(chunking.enabled ?? true);
    const mins = Number(chunking.chunk_duration_minutes ?? 60);
    const overlap = Number(chunking.overlap_seconds ?? 60);
    const delay = Number(chunking.request_delay_seconds ?? 65);
    const trim = Boolean(cfg.trim_silence);
    const isFree = Boolean(chunking.is_free_tier ?? true);

    if (enabled && mins === 60 && overlap === 60) {
      if (isFree && p1 === "off" && p2 === "low" && delay === 65 && trim) {
        return "free_tier";
      }
      if (p1 === "low" && p2 === "default" && trim) {
        return "balanced";
      }
      if (p1 === "default" && p2 === "high" && !trim) {
        return "max_quality";
      }
    }
    return "";
  }

  function updateQualityPresetHighlights() {
    const active = detectActiveQualityPreset();
    document.querySelectorAll(".quality-preset-card").forEach((card) => {
      card.classList.toggle("is-active", card.dataset.qualityPreset === active);
    });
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

  function applyUiLanguageButtons(lang) {
    const normalized = lang === "it" ? "it" : "en";
    els.langEnBtn.classList.toggle("is-active", normalized === "en");
    els.langEnBtn.setAttribute("aria-pressed", String(normalized === "en"));
    els.langItBtn.classList.toggle("is-active", normalized === "it");
    els.langItBtn.setAttribute("aria-pressed", String(normalized === "it"));
    if (els.settingsUiLanguageSelect) {
      els.settingsUiLanguageSelect.value = normalized;
    }
  }

  function getLocalizedLanguageLabel(langItem) {
    const translated = t(`languages.${langItem.id}`);
    if (translated && translated !== `languages.${langItem.id}`) {
      return translated;
    }
    return langItem.label;
  }

  function populateLanguageSelects(languages, selected) {
    const buildOptions = (select) => {
      if (!select) return;
      select.innerHTML = "";
      for (const item of languages) {
        const opt = document.createElement("option");
        opt.value = item.id;
        opt.textContent = getLocalizedLanguageLabel(item);
        select.appendChild(opt);
      }
      select.value = selected || "auto";
    };
    buildOptions(els.quickLanguageSelect);
    buildOptions(els.settingsLanguageSelect);
  }

  function populatePresets() {
    const cfg = state.config;
    if (!cfg) return;

    const fillSelect = (select, emptyLabel) => {
      select.innerHTML = "";
      const noneOpt = document.createElement("option");
      noneOpt.value = "";
      noneOpt.textContent = emptyLabel;
      select.appendChild(noneOpt);
      for (const preset of cfg.presets || []) {
        const opt = document.createElement("option");
        opt.value = preset.name;
        opt.textContent = preset.name;
        select.appendChild(opt);
      }
      select.value = cfg.active_preset || "";
    };

    fillSelect(els.presetSelect, t("roster.workingRoster"));
    fillSelect(els.quickPresetSelect, t("transcribe.noCampaign"));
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
      playerInput.placeholder = t("roster.playerPlaceholder");
      playerInput.value = member.player_name || "";

      const charInput = document.createElement("input");
      charInput.type = "text";
      charInput.placeholder = member.is_dm
        ? t("roster.dmPlaceholder")
        : t("roster.characterPlaceholder");
      charInput.value = member.is_dm ? "" : member.character_name || "";
      charInput.disabled = Boolean(member.is_dm);

      const dmWrap = document.createElement("div");
      dmWrap.className = "roster-dm-cell";
      const dmToggle = document.createElement("label");
      dmToggle.className = "toggle-control";
      dmToggle.title = t("roster.dmPlaceholder");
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
      removeBtn.title = t("roster.removeParticipantTitle");

      const persistRoster = async () => {
        updateSidebar();
        updateOnboardingCard();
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
        charInput.placeholder = dmCheck.checked
          ? t("roster.dmPlaceholder")
          : t("roster.characterPlaceholder");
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
    updateOnboardingCard();
  }

  function renderInputModeUI(mode) {
    const isFolder = mode === "folder";
    const selectedPath = state.config?.selected_input_path || "";
    const hasSelection = Boolean(selectedPath);

    els.dropzone.classList.toggle("has-selection", hasSelection);
    els.dropzoneIdle.classList.toggle("hidden", hasSelection);
    els.dropzoneSelected.classList.toggle("hidden", !hasSelection);
    els.batchOptionsRow.classList.toggle("hidden", !(hasSelection && isFolder));

    if (hasSelection) {
      els.selectedModeBadge.textContent = isFolder
        ? t("transcribe.modeBatch")
        : t("transcribe.modeSingle");
      els.selectedPathLabel.textContent = selectedPath;
      els.selectedPathSub.textContent = isFolder
        ? t("transcribe.readyFolder")
        : t("transcribe.readyFile");
    }
  }

  function buildWarningMessages(report) {
    const codes = Array.isArray(report.warning_codes) ? report.warning_codes : [];
    if (codes.length) {
      return codes.map((code) => {
        if (code === "exceeds_model_context") {
          return t("preflight.warningExceedsContext", {
            model: report.model_id || "Gemini",
            limit: (report.model_input_token_limit || 0).toLocaleString(),
          });
        }
        if (code === "exceeds_free_tier_tpm") {
          return t("preflight.warningExceedsTpm");
        }
        return code;
      });
    }
    return report.warnings || [];
  }

  function renderPreflight(report) {
    if (!report) {
      els.preflightCard.classList.add("hidden");
      return;
    }
    els.preflightCard.classList.remove("hidden");

    const pendingParts = (report.files || [])
      .filter((item) => !item.will_skip)
      .reduce((acc, item) => acc + Math.max(1, Number(item.estimated_chunks || 1)), 0);

    const pills = [
      `<span class="stat-pill">${escapeHtml(
        t("preflight.durationPill", {
          value: formatDuration(report.total_estimated_duration_seconds),
        })
      )}</span>`,
      `<span class="stat-pill">${escapeHtml(
        pendingParts === 1
          ? t("preflight.partPillOne")
          : t("preflight.partsPill", { count: pendingParts })
      )}</span>`,
    ];
    if (report.is_batch) {
      pills.push(
        `<span class="stat-pill">${escapeHtml(
          t("preflight.pendingPill", { count: report.pending_files })
        )}</span>`
      );
      if (report.skipped_files > 0) {
        pills.push(
          `<span class="stat-pill">${escapeHtml(
            t("preflight.skippedPill", { count: report.skipped_files })
          )}</span>`
        );
      }
    }
    if (!state.isFreeTier && report.estimated_cost && report.estimated_cost.estimated_usd > 0) {
      pills.push(
        `<span class="stat-pill stat-pill-cost" title="${escapeHtml(
          t("preflight.costDisclaimer")
        )}">${escapeHtml(
          t("preflight.costPill", {
            amount: formatUsd(report.estimated_cost.estimated_usd),
          })
        )}</span>`
      );
    }
    els.preflightStats.innerHTML = pills.join("");

    if (report.model_input_token_limit) {
      const ctxText = t("preflight.apiContext", {
        model: report.model_id,
        input: report.model_input_token_limit.toLocaleString(),
        output: (report.model_output_token_limit || 0).toLocaleString(),
      });
      const callsText = t("preflight.estCalls", {
        count: report.total_estimated_requests,
      });
      els.preflightApiContext.textContent = `${ctxText} · ${callsText}`;
    } else {
      els.preflightApiContext.textContent = t("preflight.noModelContext");
    }

    const warningMessages = buildWarningMessages(report);
    if (warningMessages.length) {
      els.preflightWarningBanner.classList.remove("hidden");
      els.preflightWarningText.textContent = warningMessages.join(" ");
      els.enableChunkingQuickBtn.classList.toggle(
        "hidden",
        Boolean(state.config?.chunking?.enabled)
      );
    } else {
      els.preflightWarningBanner.classList.add("hidden");
    }

    // Visible checkpoint resume banners
    els.preflightCheckpoints.innerHTML = "";
    const checkpointItems = (report.files || []).filter(
      (item) => item.checkpoint && item.checkpoint.completed_chunks > 0
    );
    const startBtnLabel = els.startBtn.querySelector("span");
    if (startBtnLabel) {
      startBtnLabel.textContent = checkpointItems.length
        ? t("pipeline.resume")
        : t("pipeline.start");
    }
    els.preflightCheckpoints.classList.toggle("hidden", checkpointItems.length === 0);
    for (const item of checkpointItems) {
      const ckpt = item.checkpoint;
      const banner = document.createElement("div");
      banner.className = "checkpoint-banner";

      const text = document.createElement("div");
      text.className = "checkpoint-text";
      text.textContent = t("preflight.checkpointFound", {
        name: item.file_name,
        completed: ckpt.completed_chunks,
        total: ckpt.total_chunks,
      });

      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "btn btn-secondary btn-sm";
      resetBtn.textContent = t("preflight.startFresh");
      resetBtn.disabled = state.isRunning;
      resetBtn.addEventListener("click", async () => {
        resetBtn.disabled = true;
        const res = await window.pywebview.api.discard_checkpoint(item.source_path);
        if (!res.ok) {
          resetBtn.disabled = false;
          showToast(res.error || t("preflight.checkpointDiscardFailed"), true);
          return;
        }
        if (state.config) {
          state.config.preflight = res.preflight || null;
        }
        renderPreflight(res.preflight || null);
        showToast(t("preflight.checkpointDiscarded", { name: item.file_name }));
      });

      banner.appendChild(text);
      banner.appendChild(resetBtn);
      els.preflightCheckpoints.appendChild(banner);
    }

    els.preflightQueueList.innerHTML = "";
    if (!report.files.length) {
      const empty = document.createElement("div");
      empty.className = "muted small";
      empty.textContent = t("preflight.emptyQueue");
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
        ? t("preflight.tokPerReq", { tokens: formatTokens(item.max_request_tokens) })
        : t("preflight.sizeUnknown");
      const chunkPart =
        item.estimated_chunks > 1
          ? t("preflight.chunksSuffix", { count: item.estimated_chunks })
          : "";
      meta.textContent = `${formatDuration(item.duration_seconds)} · ${tokenPart}${chunkPart}`;

      const badge = document.createElement("span");
      const live = state.fileStatuses[item.source_path];
      if (live) {
        badge.className = `badge ${live.badgeClass}`;
        badge.textContent = live.stageKey ? getLocalizedStageLabel(live.stageKey) : live.label;
      } else if (item.will_skip) {
        badge.className = "badge badge-warning";
        badge.textContent = t("preflight.statusSkip");
      } else if (item.exceeds_model_context || item.exceeds_free_tier_tpm) {
        badge.className = "badge badge-warning";
        badge.textContent = t("preflight.statusSplit");
      } else {
        badge.className = "badge badge-success";
        badge.textContent = t("preflight.statusReady");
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
    state.isRunning = Boolean(running);
    els.startBtn.disabled = state.isRunning;
    els.cancelBtn.classList.toggle("hidden", !state.isRunning);
    els.browseFileBtn.disabled = state.isRunning;
    els.browseFolderBtn.disabled = state.isRunning;
    els.clearInputBtn.disabled = state.isRunning;
    els.progressFill.classList.toggle("is-running", state.isRunning);
    if (els.regenerateSummaryBtn) {
      els.regenerateSummaryBtn.disabled = state.isRunning;
    }
    if (els.quickfixApplyBtn) {
      els.quickfixApplyBtn.disabled = state.isRunning;
    }
    if (!state.isRunning) {
      els.cooldownBanner.classList.add("hidden");
    }
  }

  function renderModelOptions(models, preferred) {
    const selects = [els.modelSelect, els.advancedModelSelect].filter(Boolean);
    for (const sel of selects) {
      sel.innerHTML = "";
      if (!models.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = preferred || t("settings.modelEmpty");
        sel.appendChild(opt);
        if (preferred) {
          const savedOpt = document.createElement("option");
          savedOpt.value = preferred;
          savedOpt.textContent = preferred;
          sel.appendChild(savedOpt);
          sel.value = preferred;
        }
        continue;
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
        sel.appendChild(opt);
      }

      const ids = new Set(models.map((m) => m.id));
      if (preferred && ids.has(preferred)) {
        sel.value = preferred;
      } else {
        sel.value = models[0].id;
      }
    }
  }

  function renderSummaryModelOptions(models, preferredSummary) {
    els.summaryModelSelect.innerHTML = "";
    const sameOpt = document.createElement("option");
    sameOpt.value = "";
    sameOpt.textContent = t("settings.sameAsPhase1");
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
    const params = {
      in: Number(usage.prompt_tokens || 0).toLocaleString(),
      out: Number(usage.candidates_tokens || 0).toLocaleString(),
      thoughts: Number(usage.thoughts_tokens || 0).toLocaleString(),
      total: Number(usage.total_tokens).toLocaleString(),
    };
    if (usage.cached_tokens > 0) {
      params.cached = Number(usage.cached_tokens).toLocaleString();
      return t("notes.usageBadgeCached", params);
    }
    return t("notes.usageBadge", params);
  }

  function updateNotesCostBadge(costObj) {
    if (!state.isFreeTier && costObj && costObj.estimated_usd > 0) {
      els.previewCostBadge.textContent = t("notes.costBadge", {
        amount: formatUsd(costObj.estimated_usd),
      });
      els.previewCostBadge.title = t("notes.costTooltip");
      els.previewCostBadge.classList.remove("hidden");
    } else {
      els.previewCostBadge.classList.add("hidden");
      els.previewCostBadge.textContent = "";
    }
  }

  function getActiveNotesMarkdown() {
    if (state.activeNotesTab === "summary") {
      return state.activePreviewSummary || "";
    }
    if (state.activeNotesTab === "transcript") {
      return state.activePreviewTranscript || "";
    }
    return state.activePreviewMarkdown || "";
  }

  function clearSearchHighlights() {
    state.searchMatches = [];
    state.activeSearchIndex = -1;
    els.notesSearchCount.textContent = "";
    els.notesSearchPrevBtn.disabled = true;
    els.notesSearchNextBtn.disabled = true;
  }

  function applySearchHighlights(query, preserveIndex = false) {
    const cleaned = String(query || "").trim();
    const targetMd = getActiveNotesMarkdown();
    resetSpeakerColors();
    els.markdownPreview.innerHTML = renderSafeMarkdown(targetMd);
    if (!targetMd) {
      const placeholder = document.createElement("p");
      placeholder.className = "muted";
      placeholder.textContent =
        state.activeNotesTab === "transcript"
          ? t("notes.emptyTranscript")
          : t("notes.emptySummary");
      els.markdownPreview.innerHTML = "";
      els.markdownPreview.appendChild(placeholder);
    }

    if (!cleaned) {
      clearSearchHighlights();
      return;
    }

    const regex = new RegExp(escapeRegExp(cleaned), "gi");
    const walker = document.createTreeWalker(
      els.markdownPreview,
      NodeFilter.SHOW_TEXT,
      null
    );
    const textNodes = [];
    let currentNode = walker.nextNode();
    while (currentNode) {
      if (currentNode.nodeValue && currentNode.nodeValue.trim().length > 0) {
        textNodes.push(currentNode);
      }
      currentNode = walker.nextNode();
    }

    const marks = [];
    for (const node of textNodes) {
      const text = node.nodeValue || "";
      regex.lastIndex = 0;
      if (!regex.test(text)) continue;
      regex.lastIndex = 0;

      const frag = document.createDocumentFragment();
      let lastIndex = 0;
      let match = regex.exec(text);
      while (match) {
        if (match.index > lastIndex) {
          frag.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
        }
        const mark = document.createElement("mark");
        mark.className = "note-match";
        mark.textContent = match[0];
        frag.appendChild(mark);
        marks.push(mark);
        lastIndex = match.index + match[0].length;
        match = regex.exec(text);
      }
      if (lastIndex < text.length) {
        frag.appendChild(document.createTextNode(text.slice(lastIndex)));
      }
      if (node.parentNode) {
        node.parentNode.replaceChild(frag, node);
      }
    }

    state.searchMatches = marks;
    if (!marks.length) {
      state.activeSearchIndex = -1;
      els.notesSearchCount.textContent = t("notes.searchNone");
      els.notesSearchPrevBtn.disabled = true;
      els.notesSearchNextBtn.disabled = true;
      return;
    }

    const nextIdx = preserveIndex
      ? Math.max(0, Math.min(state.activeSearchIndex, marks.length - 1))
      : 0;
    els.notesSearchPrevBtn.disabled = marks.length <= 1;
    els.notesSearchNextBtn.disabled = marks.length <= 1;
    focusSearchMatch(nextIdx, false);
  }

  function focusSearchMatch(index, scroll = true) {
    const marks = state.searchMatches;
    if (!marks.length) return;
    marks.forEach((m) => m.classList.remove("is-active"));
    const safeIdx = ((index % marks.length) + marks.length) % marks.length;
    state.activeSearchIndex = safeIdx;
    const active = marks[safeIdx];
    active.classList.add("is-active");
    els.notesSearchCount.textContent = t("notes.searchMatches", {
      current: safeIdx + 1,
      total: marks.length,
    });
    if (scroll && typeof active.scrollIntoView === "function") {
      active.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function buildQuickFixRegex(findText, caseSensitive, wholeWord) {
    if (!findText) return null;
    const escaped = escapeRegExp(findText);
    const pattern = wholeWord
      ? `(?<![\\p{L}\\p{N}_])${escaped}(?![\\p{L}\\p{N}_])`
      : escaped;
    const flags = caseSensitive ? "gu" : "giu";
    try {
      return new RegExp(pattern, flags);
    } catch {
      return new RegExp(escaped, caseSensitive ? "g" : "gi");
    }
  }

  function updateQuickFixCount() {
    const findText = els.quickfixFindInput.value;
    if (!findText || !state.activePreviewMarkdown) {
      els.quickfixMatchCount.textContent = t("notes.quickfixMatches", { count: 0 });
      els.quickfixApplyBtn.disabled = true || state.isRunning;
      return;
    }
    const regex = buildQuickFixRegex(
      findText,
      els.quickfixCaseCheck.checked,
      els.quickfixWholeWordCheck.checked
    );
    const matches = regex ? state.activePreviewMarkdown.match(regex) : null;
    const count = matches ? matches.length : 0;
    els.quickfixMatchCount.textContent = t("notes.quickfixMatches", { count });
    els.quickfixApplyBtn.disabled = count === 0 || state.isRunning;
  }

  function renderSectionTabs() {
    const hasSummary = Boolean((state.activePreviewSummary || "").trim());
    const hasTranscript = Boolean((state.activePreviewTranscript || "").trim());

    els.notesSectionTabs.querySelectorAll(".section-tab-btn").forEach((btn) => {
      const sec = btn.dataset.section;
      if (sec === "summary") btn.disabled = !hasSummary;
      if (sec === "transcript") btn.disabled = !hasTranscript;
      btn.classList.toggle("active", sec === state.activeNotesTab);
    });
  }

  function renderGlossarySuggestions() {
    const list = state.glossarySuggestions || [];
    els.glossarySuggestionsBox.classList.toggle("hidden", list.length === 0);
    els.glossarySuggestionsList.innerHTML = "";

    for (const term of list) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "glossary-chip";
      chip.textContent = `+ ${term}`;
      chip.addEventListener("click", async () => {
        chip.disabled = true;
        const res = await window.pywebview.api.add_glossary_terms([term]);
        if (!res.ok) {
          chip.disabled = false;
          showToast(res.error || t("notes.glossaryAddFailed"), true);
          return;
        }
        if (state.config) state.config.glossary = res.glossary;
        els.campaignGlossaryTextarea.value = res.glossary || "";
        state.glossarySuggestions = state.glossarySuggestions.filter(
          (item) => item.toLowerCase() !== term.toLowerCase()
        );
        renderGlossarySuggestions();
        showToast(t("notes.glossaryAdded", { count: 1 }));
      });
      els.glossarySuggestionsList.appendChild(chip);
    }
  }

  function renderNotesContent(preserveTab = false) {
    const hasSummary = Boolean((state.activePreviewSummary || "").trim());
    const hasTranscript = Boolean((state.activePreviewTranscript || "").trim());
    if (!preserveTab) {
      state.activeNotesTab = hasSummary ? "summary" : "full";
    } else if (
      (state.activeNotesTab === "summary" && !hasSummary) ||
      (state.activeNotesTab === "transcript" && !hasTranscript)
    ) {
      state.activeNotesTab = hasSummary ? "summary" : "full";
    }
    renderSectionTabs();
    applySearchHighlights(els.notesSearchInput.value, preserveTab);
    updateQuickFixCount();
    renderGlossarySuggestions();
  }

  async function loadNotesPreview(pathStr, preserveTab = false) {
    if (!pathStr) return;
    const res = await window.pywebview.api.read_notes_file(pathStr);
    if (!res.ok) {
      showToast(res.error || t("notes.readFailed"), true);
      return;
    }
    state.activePreviewPath = res.path;
    state.activePreviewMarkdown = res.content || "";
    state.activePreviewSummary = res.summary_markdown || "";
    state.activePreviewTranscript = res.transcript_markdown || "";
    state.glossarySuggestions = res.glossary_suggestions || [];

    els.notesPreviewCard.classList.remove("hidden");
    els.previewFilePath.textContent = res.path;

    const usageText = formatUsageBadge(state.outputUsage?.[res.path]);
    els.previewUsageBadge.textContent = usageText;
    els.previewUsageBadge.classList.toggle("hidden", !usageText);

    const costObj = res.estimated_cost || state.outputCosts?.[res.path] || null;
    updateNotesCostBadge(costObj);

    renderNotesContent(preserveTab);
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

  function setNotesFullscreen(enabled) {
    els.notesPreviewCard.classList.toggle("is-fullscreen", Boolean(enabled));
    els.fullscreenNotesBtn.textContent = enabled
      ? t("notes.exitFullscreen")
      : t("notes.fullscreen");
  }

  function applySelectedInputPayload(payload) {
    if (!state.config) return;
    state.fileStatuses = {};
    state.config.input_mode = payload.input_mode || "file";
    state.config.selected_input_path = payload.selected_input_path || "";
    state.config.preflight = payload.preflight || null;
    renderInputModeUI(state.config.input_mode);
    renderPreflight(state.config.preflight);
    if (payload.existing_notes_path) {
      state.completedOutputs = [payload.existing_notes_path];
      loadNotesPreview(payload.existing_notes_path);
    }
  }

  function setDragOverVisual(active) {
    els.dropzone.classList.toggle("is-dragover", Boolean(active));
  }

  function setInputLoading(loading) {
    const active = Boolean(loading);
    els.dropzone.classList.toggle("is-loading", active);
    els.dropzoneLoading.classList.toggle("hidden", !active);
  }

  function handleBackendEvent(event) {
    const { type, payload } = event;

    if (type === "input_loading") {
      state.dragDepth = 0;
      setDragOverVisual(false);
      switchView("transcribe");
      setInputLoading(true);
      return;
    }

    if (type === "input_selected") {
      state.dragDepth = 0;
      setDragOverVisual(false);
      setInputLoading(false);
      switchView("transcribe");
      applySelectedInputPayload(payload || {});
      return;
    }

    if (type === "input_error") {
      state.dragDepth = 0;
      setDragOverVisual(false);
      setInputLoading(false);
      const code = payload?.error_code;
      const localized = code ? t(`errors.${code}`) : "";
      const message =
        localized && localized !== `errors.${code}`
          ? localized
          : payload?.error || t("common.error");
      showToast(message, true);
      return;
    }

    if (type === "log") {
      appendLog(payload.message, payload.level || "info");
      return;
    }

    if (type === "progress") {
      if (payload.is_running === false) {
        setRunningUI(false);
        stopElapsedTimer(false);
        state.lastStage = payload.stage === "completed" ? "completed" : "idle";
        els.runStageBadge.textContent = getLocalizedStageLabel(state.lastStage);
        els.runStageBadge.className = `badge ${
          state.lastStage === "completed" ? "badge-success" : "badge-muted"
        }`;
        if (state.config?.preflight) {
          renderPreflight(state.config.preflight);
        }
        return;
      }

      const stage = payload.stage || "idle";
      state.lastStage = stage;
      updateStepper(stage);
      const pct = Math.round(Math.max(0, Math.min(1, payload.progress || 0)) * 100);
      els.progressFill.style.width = `${pct}%`;
      els.runFileCounter.textContent =
        payload.total_files > 0
          ? t("pipeline.fileCounter", {
              index: payload.file_index,
              total: payload.total_files,
            })
          : "";

      els.runStageBadge.textContent = getLocalizedStageLabel(stage);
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
            stageKey: "completed",
            badgeClass: "badge-success",
          };
        } else if (stage === "failed") {
          state.fileStatuses[payload.file_path] = {
            stageKey: "failed",
            badgeClass: "badge-error",
          };
        } else if (stage === "skipped") {
          state.fileStatuses[payload.file_path] = {
            stageKey: "skipped",
            badgeClass: "badge-warning",
          };
        } else {
          state.fileStatuses[payload.file_path] = {
            stageKey: stage,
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
      stopElapsedTimer(false);
      const summary = payload.summary;
      state.completedOutputs = payload.completed_outputs || [];
      state.outputUsage = payload.output_usage || {};
      state.outputCosts = payload.output_costs || {};
      if (state.config) {
        state.config.output_costs = state.outputCosts;
        if (payload.preflight !== undefined) {
          state.config.preflight = payload.preflight;
        }
      }
      if (summary.cancelled) {
        state.fileStatuses = {};
        if (state.config?.preflight) {
          renderPreflight(state.config.preflight);
        }
        showToast(t("pipeline.runCancelled"));
      } else {
        const logMsg = `Completed: ${summary.processed} processed, ${summary.skipped} skipped, ${summary.failed} failed.`;
        appendLog(logMsg, "info");
        const toastMsg = t("pipeline.runCompleted", {
          processed: summary.processed,
          skipped: summary.skipped,
          failed: summary.failed,
        });
        showToast(toastMsg, summary.failed > 0 && summary.processed === 0);
        if (payload.sound_on_complete && summary.processed > 0) {
          playCompletionChime();
        }
        if (state.config?.preflight) {
          renderPreflight(state.config.preflight);
        }
      }
      if (state.completedOutputs.length) {
        loadNotesPreview(state.completedOutputs[0]);
      }
      return;
    }

    if (type === "run_error") {
      setRunningUI(false);
      stopElapsedTimer(false);
      state.fileStatuses = {};
      if (state.config && payload.preflight !== undefined) {
        state.config.preflight = payload.preflight;
        renderPreflight(state.config.preflight);
      }
      appendLog(payload.message, "error");
      showModal(payload.title || t("errors.processingError"), payload.message);
    }
  }

  function applyTierUI(isFreeTier, storedDelay) {
    state.isFreeTier = Boolean(isFreeTier);
    els.planFreeBtn.classList.toggle("active", state.isFreeTier);
    els.planPaidBtn.classList.toggle("active", !state.isFreeTier);

    if (state.isFreeTier) {
      els.tierNoticeBox.className = "notice-banner notice-warning";
      els.tierNoticeBox.textContent = t("settings.freeTierNotice");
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
      els.tierNoticeBox.textContent = t("settings.paidTierNotice");
      els.chunkDelayInput.disabled = true;
      els.chunkDelayInput.value = "0";
      els.cooldownPaidHint.classList.remove("hidden");
    }
  }

  function collectSettingsPayload() {
    const delayToSave = state.isFreeTier
      ? els.chunkDelayInput.value
      : String(state.savedFreeTierDelay ?? 65);
    return {
      api_key: els.apiKeyInput.value,
      selected_model: els.modelSelect.value,
      summary_model: els.summaryModelSelect.value,
      show_preview_models: els.showPreviewToggle.checked,
      output_language: els.settingsLanguageSelect.value,
      ui_language: els.settingsUiLanguageSelect.value,
      notify_on_complete: els.notifyCompleteToggle.checked,
      sound_on_complete: els.soundCompleteToggle.checked,
      phase1_thinking_mode: els.phase1ThinkingSelect.value,
      phase2_thinking_mode: els.phase2ThinkingSelect.value,
      trim_silence: els.trimSilenceToggle.checked,
      chunk_prompt: els.chunkPromptTextarea.value,
      summary_prompt: els.summaryPromptTextarea.value,
      skip_model_refresh: true,
      chunking: {
        enabled: els.chunkingEnabledToggle.checked,
        is_free_tier: state.isFreeTier,
        chunk_duration_minutes: els.chunkMinutesInput.value,
        overlap_seconds: els.chunkOverlapInput.value,
        request_delay_seconds: delayToSave,
      },
    };
  }

  async function flushSettingsAutoSave() {
    if (state.settingsSaveInFlight) {
      state.settingsSaveQueued = true;
      return;
    }
    state.settingsSaveInFlight = true;
    updateAutoSaveStatus("saving");
    try {
      const res = await window.pywebview.api.save_settings(collectSettingsPayload());
      if (!res.ok) {
        updateAutoSaveStatus("error");
        showToast(res.error || t("settings.saveFailed"), true);
        return;
      }
      if (res.state) {
        state.config = res.state;
        state.outputCosts = res.state.output_costs || {};
        if (state.isFreeTier) {
          state.savedFreeTierDelay =
            res.state.chunking?.request_delay_seconds ?? state.savedFreeTierDelay;
        }
        els.quickLanguageSelect.value = res.state.output_language || "auto";
        renderPreflight(res.state.preflight || null);
        updateSidebar();
        updateOnboardingCard();
        updateQualityPresetHighlights();
      }
      updateAutoSaveStatus("saved");
    } catch {
      updateAutoSaveStatus("error");
    } finally {
      state.settingsSaveInFlight = false;
      if (state.settingsSaveQueued) {
        state.settingsSaveQueued = false;
        flushSettingsAutoSave();
      }
    }
  }

  function scheduleSettingsAutoSave({ immediate = false } = {}) {
    if (state.settingsSaveTimer !== null) {
      clearTimeout(state.settingsSaveTimer);
      state.settingsSaveTimer = null;
    }
    if (immediate) {
      flushSettingsAutoSave();
      return;
    }
    updateAutoSaveStatus("saving");
    state.settingsSaveTimer = setTimeout(() => {
      state.settingsSaveTimer = null;
      flushSettingsAutoSave();
    }, 400);
  }

  async function refreshModels(apiKey) {
    els.loadModelsBtn.disabled = true;
    els.modelsStatusText.textContent = t("settings.loadingModels");
    els.modelsStatusText.style.color = "";
    const res = await window.pywebview.api.refresh_models(
      apiKey,
      els.showPreviewToggle.checked
    );
    els.loadModelsBtn.disabled = false;
    state.models = res.models || [];
    state.modelsStatusCache = { status: res.status || "", isError: Boolean(res.is_error) };
    renderModelOptions(state.models, state.config?.selected_model || "");
    renderSummaryModelOptions(state.models, state.config?.summary_model || "");
    els.modelsStatusText.textContent = res.status || "";
    els.modelsStatusText.style.color = res.is_error ? "var(--danger)" : "";

    const activeId = els.modelSelect.value;
    const matched = state.models.find((m) => m.id === activeId) || null;
    if (state.config && matched) {
      state.config.selected_model_info = matched;
    }
    if (
      state.config &&
      (apiKey.trim() !== (state.config.api_key || "") ||
        activeId !== (state.config.selected_model || ""))
    ) {
      await flushSettingsAutoSave();
    } else {
      updateSidebar();
      updateOnboardingCard();
    }
  }

  function applyStateToUI(cfg) {
    state.config = cfg;
    state.members = cfg.members || [];
    state.outputUsage = cfg.output_usage || {};
    state.outputCosts = cfg.output_costs || {};
    applyTheme(cfg.theme || "dark");
    applyUiLanguageButtons(cfg.ui_language || "en");
    populateLanguageSelects(cfg.supported_languages || [], cfg.output_language);

    els.apiKeyInput.value = cfg.api_key || "";
    els.showPreviewToggle.checked = Boolean(cfg.show_preview_models);
    renderModelOptions(state.models, cfg.selected_model || "");
    renderSummaryModelOptions(state.models, cfg.summary_model || "");

    const chunking = cfg.chunking || {};
    state.savedFreeTierDelay = chunking.request_delay_seconds ?? 65;
    els.chunkingEnabledToggle.checked = Boolean(chunking.enabled ?? true);
    els.chunkMinutesInput.value = String(chunking.chunk_duration_minutes ?? 60);
    els.chunkOverlapInput.value = String(chunking.overlap_seconds ?? 60);
    applyTierUI(chunking.is_free_tier ?? true, state.savedFreeTierDelay);
    els.chunkingFields.classList.toggle("hidden", !els.chunkingEnabledToggle.checked);

    els.overwriteExistingToggle.checked = Boolean(cfg.overwrite_existing);
    els.trimSilenceToggle.checked = Boolean(cfg.trim_silence);
    els.notifyCompleteToggle.checked = Boolean(cfg.notify_on_complete ?? true);
    els.soundCompleteToggle.checked = Boolean(cfg.sound_on_complete ?? true);
    els.phase1ThinkingSelect.value = cfg.phase1_thinking_mode || "low";
    els.phase2ThinkingSelect.value = cfg.phase2_thinking_mode || "default";
    els.chunkPromptTextarea.value = cfg.chunk_prompt || "";
    els.summaryPromptTextarea.value = cfg.summary_prompt || "";
    els.campaignGlossaryTextarea.value = cfg.glossary || "";

    populatePresets();
    renderRosterRows();
    renderInputModeUI(cfg.input_mode || "file");
    renderPreflight(cfg.preflight);
    updateQualityPresetHighlights();
    updateSidebar();
    updateOnboardingCard();
    updateAutoSaveStatus("saved");
  }

  function rerenderDynamicTranslations() {
    if (!state.config) return;
    populateLanguageSelects(
      state.config.supported_languages || [],
      state.config.output_language
    );
    populatePresets();
    renderRosterRows();
    renderModelOptions(state.models, state.config.selected_model || "");
    renderSummaryModelOptions(state.models, state.config.summary_model || "");
    applyTierUI(state.isFreeTier, state.savedFreeTierDelay);
    renderInputModeUI(state.config.input_mode || "file");
    renderPreflight(state.config.preflight);
    els.runStageBadge.textContent = getLocalizedStageLabel(state.lastStage);
    els.toggleKeyVisBtn.textContent =
      els.apiKeyInput.type === "text" ? t("settings.hideKey") : t("settings.showKey");
    setNotesFullscreen(els.notesPreviewCard.classList.contains("is-fullscreen"));
    if (state.activePreviewPath) {
      const usageText = formatUsageBadge(state.outputUsage?.[state.activePreviewPath]);
      els.previewUsageBadge.textContent = usageText;
      els.previewUsageBadge.classList.toggle("hidden", !usageText);
      updateNotesCostBadge(state.outputCosts?.[state.activePreviewPath] || null);
      renderNotesContent(true);
    }
    updateSidebar();
    updateAutoSaveStatus(state.settingsSaveInFlight ? "saving" : "saved");
  }

  async function switchUiLanguage(lang) {
    const normalized = lang === "it" ? "it" : "en";
    if (window.dndI18n && typeof window.dndI18n.setLanguage === "function") {
      await window.dndI18n.setLanguage(normalized);
    }
    applyUiLanguageButtons(normalized);
    if (state.config) {
      state.config.ui_language = normalized;
    }
    rerenderDynamicTranslations();
    const res = await window.pywebview.api.set_ui_language(normalized);
    if (!res.ok) {
      showToast(res.error || t("lang.saveError"), true);
    }
  }

  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    document.querySelectorAll(".subtab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchSettingsTab(btn.dataset.settingsTab));
    });

    els.apiHealthPill.addEventListener("click", () => {
      switchView("settings");
      switchSettingsTab("basic");
    });

    els.onboardSettingsBtn.addEventListener("click", () => {
      switchView("settings");
      switchSettingsTab("basic");
    });

    els.onboardRosterBtn.addEventListener("click", () => switchView("roster"));

    // External URL links (Google AI Studio)
    document.addEventListener("click", (e) => {
      const anchor = e.target.closest("[data-external-url]");
      if (!anchor) return;
      e.preventDefault();
      const url = anchor.getAttribute("data-external-url");
      if (!url) return;
      if (window.pywebview?.api?.open_external_url) {
        window.pywebview.api.open_external_url(url);
      } else {
        window.open(url, "_blank", "noopener,noreferrer");
      }
    });

    // Global capture-phase drag & drop visual glow (works with pywebview stop_propagation)
    window.addEventListener(
      "dragenter",
      (e) => {
        if (state.isRunning) return;
        e.preventDefault();
        state.dragDepth += 1;
        setDragOverVisual(true);
      },
      { capture: true }
    );
    window.addEventListener(
      "dragover",
      (e) => {
        if (state.isRunning) return;
        e.preventDefault();
        if (e.dataTransfer) {
          e.dataTransfer.dropEffect = "copy";
        }
      },
      { capture: true }
    );
    window.addEventListener(
      "dragleave",
      () => {
        state.dragDepth = Math.max(0, state.dragDepth - 1);
        if (state.dragDepth === 0) {
          setDragOverVisual(false);
        }
      },
      { capture: true }
    );
    window.addEventListener(
      "drop",
      (e) => {
        state.dragDepth = 0;
        setDragOverVisual(false);
        if (state.isRunning) return;
        const dt = e.dataTransfer;
        const hasFiles =
          dt &&
          (Array.from(dt.types || []).includes("Files") ||
            (dt.files && dt.files.length > 0));
        if (hasFiles) {
          setInputLoading(true);
        }
      },
      { capture: true }
    );

    // Escape exits fullscreen Notes Reader
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && els.notesPreviewCard.classList.contains("is-fullscreen")) {
        setNotesFullscreen(false);
      }
    });

    const handleThemeClick = async (theme) => {
      applyTheme(theme);
      if (state.config) {
        state.config.theme = theme;
      }
      const res = await window.pywebview.api.set_theme(theme);
      if (!res.ok) {
        showToast(res.error || t("theme.saveError"), true);
      }
    };

    els.themeLightBtn.addEventListener("click", () => handleThemeClick("light"));
    els.themeDarkBtn.addEventListener("click", () => handleThemeClick("dark"));

    els.langEnBtn.addEventListener("click", () => switchUiLanguage("en"));
    els.langItBtn.addEventListener("click", () => switchUiLanguage("it"));
    els.settingsUiLanguageSelect.addEventListener("change", () =>
      switchUiLanguage(els.settingsUiLanguageSelect.value)
    );

    // Browse & clear input
    const triggerBrowse = async (mode) => {
      if (state.isRunning) return;
      setInputLoading(true);
      try {
        const res = await window.pywebview.api.browse_input(mode);
        if (res.cancelled) return;
        if (!res.ok && res.error) {
          showToast(res.error, true);
          return;
        }
        applySelectedInputPayload(res);
      } finally {
        setInputLoading(false);
      }
    };

    els.browseFileBtn.addEventListener("click", () => triggerBrowse("file"));
    els.browseFolderBtn.addEventListener("click", () => triggerBrowse("folder"));

    els.clearInputBtn.addEventListener("click", async () => {
      if (state.isRunning) return;
      const res = await window.pywebview.api.clear_input();
      if (!res.ok) {
        showToast(res.error || t("errors.run_in_progress"), true);
        return;
      }
      state.fileStatuses = {};
      if (state.config) {
        state.config.input_mode = "file";
        state.config.selected_input_path = "";
        state.config.preflight = null;
      }
      renderInputModeUI("file");
      renderPreflight(null);
    });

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
        showToast(t("preflight.chunkingEnabledToast"));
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
    els.settingsLanguageSelect.addEventListener("change", () =>
      scheduleSettingsAutoSave({ immediate: true })
    );

    const handlePresetSwitch = async (presetName) => {
      const res = await window.pywebview.api.select_preset(presetName);
      if (res.ok && state.config) {
        state.config.active_preset = res.active_preset;
        state.config.glossary = res.glossary || "";
        state.members = res.members || [];
        els.presetSelect.value = res.active_preset || "";
        els.quickPresetSelect.value = res.active_preset || "";
        els.presetNameInput.value = res.active_preset || "";
        els.campaignGlossaryTextarea.value = res.glossary || "";
        renderRosterRows();
      }
    };

    els.presetSelect.addEventListener("change", () =>
      handlePresetSwitch(els.presetSelect.value)
    );
    els.quickPresetSelect.addEventListener("change", () =>
      handlePresetSwitch(els.quickPresetSelect.value)
    );

    // Run controls
    els.startBtn.addEventListener("click", async () => {
      state.fileStatuses = {};
      updateStepper("");
      els.progressFill.style.width = "0%";
      const res = await window.pywebview.api.start_transcription(state.members);
      if (!res.ok) {
        if (res.navigate === "settings") {
          showModal(t("errors.configRequired"), res.error);
          switchView("settings");
          switchSettingsTab("basic");
        } else {
          showToast(res.error || t("errors.unableToStart"), true);
        }
        return;
      }
      setRunningUI(true);
      startElapsedTimer();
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
        showToast(t("pipeline.logEmpty"));
        return;
      }
      try {
        await navigator.clipboard.writeText(text);
        showToast(t("pipeline.logCopied"));
      } catch {
        showToast(t("errors.clipboardUnavailable"), true);
      }
    });

    els.clearLogsBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      els.logStream.innerHTML = "";
    });

    // Enhanced Notes Reader actions
    els.notesSectionTabs.querySelectorAll(".section-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.disabled) return;
        state.activeNotesTab = btn.dataset.section || "summary";
        renderSectionTabs();
        applySearchHighlights(els.notesSearchInput.value, false);
      });
    });

    els.notesSearchInput.addEventListener("input", () =>
      applySearchHighlights(els.notesSearchInput.value, false)
    );
    els.notesSearchPrevBtn.addEventListener("click", () =>
      focusSearchMatch(state.activeSearchIndex - 1, true)
    );
    els.notesSearchNextBtn.addEventListener("click", () =>
      focusSearchMatch(state.activeSearchIndex + 1, true)
    );
    els.notesSearchClearBtn.addEventListener("click", () => {
      els.notesSearchInput.value = "";
      applySearchHighlights("", false);
    });

    els.toggleQuickfixBtn.addEventListener("click", () => {
      els.quickfixPanel.classList.toggle("hidden");
      if (!els.quickfixPanel.classList.contains("hidden")) {
        updateQuickFixCount();
        els.quickfixFindInput.focus();
      }
    });
    els.quickfixFindInput.addEventListener("input", updateQuickFixCount);
    els.quickfixCaseCheck.addEventListener("change", updateQuickFixCount);
    els.quickfixWholeWordCheck.addEventListener("change", updateQuickFixCount);

    els.quickfixApplyBtn.addEventListener("click", async () => {
      if (!state.activePreviewPath || state.isRunning) return;
      const findText = els.quickfixFindInput.value;
      const replaceText = els.quickfixReplaceInput.value;
      if (!findText) return;
      els.quickfixApplyBtn.disabled = true;
      const res = await window.pywebview.api.replace_in_notes(
        state.activePreviewPath,
        findText,
        replaceText,
        els.quickfixCaseCheck.checked,
        els.quickfixWholeWordCheck.checked
      );
      if (!res.ok) {
        updateQuickFixCount();
        showToast(res.error || t("notes.quickfixFailed"), true);
        return;
      }
      state.activePreviewMarkdown = res.content || "";
      state.activePreviewSummary = res.summary_markdown || "";
      state.activePreviewTranscript = res.transcript_markdown || "";
      state.glossarySuggestions = res.glossary_suggestions || [];
      renderNotesContent(true);
      if (res.replacements > 0) {
        showToast(t("notes.quickfixSuccess", { count: res.replacements }));
      } else {
        showToast(t("notes.quickfixZero"));
      }
    });

    els.addAllGlossaryBtn.addEventListener("click", async () => {
      const terms = [...state.glossarySuggestions];
      if (!terms.length) return;
      els.addAllGlossaryBtn.disabled = true;
      const res = await window.pywebview.api.add_glossary_terms(terms);
      els.addAllGlossaryBtn.disabled = false;
      if (!res.ok) {
        showToast(res.error || t("notes.glossaryAddFailed"), true);
        return;
      }
      if (state.config) state.config.glossary = res.glossary;
      els.campaignGlossaryTextarea.value = res.glossary || "";
      state.glossarySuggestions = [];
      renderGlossarySuggestions();
      showToast(t("notes.glossaryAdded", { count: terms.length }));
    });

    els.copyRecapBtn.addEventListener("click", async () => {
      const recap = state.activePreviewSummary || state.activePreviewMarkdown;
      if (!recap) return;
      try {
        await navigator.clipboard.writeText(recap);
        showToast(t("notes.recapCopied"));
      } catch {
        showToast(t("errors.clipboardUnavailable"), true);
      }
    });

    els.copyNotesBtn.addEventListener("click", async () => {
      if (!state.activePreviewMarkdown) return;
      try {
        await navigator.clipboard.writeText(state.activePreviewMarkdown);
        showToast(t("notes.markdownCopied"));
      } catch {
        showToast(t("errors.clipboardUnavailable"), true);
      }
    });

    els.regenerateSummaryBtn.addEventListener("click", async () => {
      if (!state.activePreviewPath) return;
      setRunningUI(true);
      startElapsedTimer();
      updateStepper("synthesizing");
      const res = await window.pywebview.api.regenerate_summary(
        state.activePreviewPath,
        state.members
      );
      if (!res.ok) {
        setRunningUI(false);
        stopElapsedTimer(true);
        showToast(res.error || t("notes.regenerateFailed"), true);
        if (res.navigate) switchView(res.navigate);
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

    els.fullscreenNotesBtn.addEventListener("click", () => {
      setNotesFullscreen(!els.notesPreviewCard.classList.contains("is-fullscreen"));
    });

    // Roster actions
    els.addMemberBtn.addEventListener("click", () => {
      state.members.push({ player_name: "", character_name: "", is_dm: false });
      renderRosterRows();
    });

    els.campaignGlossaryTextarea.addEventListener("input", () => {
      if (state.glossarySaveTimer) clearTimeout(state.glossarySaveTimer);
      state.glossarySaveTimer = setTimeout(async () => {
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
      showToast(t("roster.presetSaved", { name: res.active_preset }));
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
      showToast(t("roster.presetDeleted"));
    });

    // Settings actions & Auto-Save
    els.toggleKeyVisBtn.addEventListener("click", () => {
      const showing = els.apiKeyInput.type === "text";
      els.apiKeyInput.type = showing ? "password" : "text";
      els.toggleKeyVisBtn.textContent = showing
        ? t("settings.showKey")
        : t("settings.hideKey");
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

    // Debounced auto-save for text/number/prompt fields (never calls refresh_models)
    [
      els.apiKeyInput,
      els.chunkMinutesInput,
      els.chunkOverlapInput,
      els.chunkDelayInput,
      els.chunkPromptTextarea,
      els.summaryPromptTextarea,
    ].forEach((input) => {
      input.addEventListener("input", () =>
        scheduleSettingsAutoSave({ immediate: false })
      );
    });

    // Sync Phase 1 model selector between Basic and Advanced tabs
    els.modelSelect.addEventListener("change", () => {
      if (els.advancedModelSelect) {
        els.advancedModelSelect.value = els.modelSelect.value;
      }
      scheduleSettingsAutoSave({ immediate: true });
    });
    els.advancedModelSelect.addEventListener("change", () => {
      els.modelSelect.value = els.advancedModelSelect.value;
      scheduleSettingsAutoSave({ immediate: true });
    });

    // Immediate auto-save for selects & toggles
    [
      els.summaryModelSelect,
      els.phase1ThinkingSelect,
      els.phase2ThinkingSelect,
      els.trimSilenceToggle,
    ].forEach((ctrl) => {
      ctrl.addEventListener("change", () =>
        scheduleSettingsAutoSave({ immediate: true })
      );
    });

    els.chunkingEnabledToggle.addEventListener("change", () => {
      els.chunkingFields.classList.toggle("hidden", !els.chunkingEnabledToggle.checked);
      scheduleSettingsAutoSave({ immediate: true });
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
        els.modelsStatusText.style.color = res.is_error ? "var(--danger)" : "";
      }
      scheduleSettingsAutoSave({ immediate: true });
    });

    const handleNotificationToggle = async () => {
      updateAutoSaveStatus("saving");
      const res = await window.pywebview.api.set_notifications(
        els.notifyCompleteToggle.checked,
        els.soundCompleteToggle.checked
      );
      if (!res.ok) {
        updateAutoSaveStatus("error");
        showToast(res.error || t("settings.notifySaveError"), true);
        return;
      }
      if (state.config) {
        state.config.notify_on_complete = res.notify_on_complete;
        state.config.sound_on_complete = res.sound_on_complete;
      }
      updateAutoSaveStatus("saved");
    };

    els.notifyCompleteToggle.addEventListener("change", handleNotificationToggle);
    els.soundCompleteToggle.addEventListener("change", handleNotificationToggle);

    const setPlanSelection = async (isFreeTier) => {
      applyTierUI(isFreeTier, state.savedFreeTierDelay);
      if (state.config?.chunking) {
        state.config.chunking.is_free_tier = state.isFreeTier;
      }
      if (state.isFreeTier) {
        state.outputCosts = {};
        updateNotesCostBadge(null);
      }
      updateAutoSaveStatus("saving");
      const res = await window.pywebview.api.set_api_plan(state.isFreeTier);
      if (!res.ok) {
        updateAutoSaveStatus("error");
        showToast(res.error || t("settings.planSaveError"), true);
        return;
      }
      if (state.config) {
        state.config.preflight = res.preflight || null;
      }
      renderPreflight(res.preflight || null);
      updateQualityPresetHighlights();
      updateAutoSaveStatus("saved");
    };

    els.planFreeBtn.addEventListener("click", () => setPlanSelection(true));
    els.planPaidBtn.addEventListener("click", () => setPlanSelection(false));

    // One-click quality presets
    document.querySelectorAll(".quality-preset-card").forEach((card) => {
      card.addEventListener("click", async () => {
        const presetId = card.dataset.qualityPreset;
        if (!presetId) return;
        updateAutoSaveStatus("saving");
        const res = await window.pywebview.api.apply_quality_preset(presetId);
        if (!res.ok || !res.state) {
          updateAutoSaveStatus("error");
          showToast(res.error || t("settings.presetFailed"), true);
          return;
        }
        applyStateToUI(res.state);
        const labelKey =
          presetId === "free_tier"
            ? "settings.presetFreeTitle"
            : presetId === "max_quality"
              ? "settings.presetMaxTitle"
              : "settings.presetBalancedTitle";
        showToast(t("settings.presetApplied", { preset: t(labelKey) }));
      });
    });

    els.resetChunkPromptBtn.addEventListener("click", () => {
      els.chunkPromptTextarea.value = state.config?.default_chunk_prompt || "";
      scheduleSettingsAutoSave({ immediate: true });
      showToast(t("settings.chunkPromptReset"));
    });

    els.resetSummaryPromptBtn.addEventListener("click", () => {
      els.summaryPromptTextarea.value = state.config?.default_summary_prompt || "";
      scheduleSettingsAutoSave({ immediate: true });
      showToast(t("settings.summaryPromptReset"));
    });

    els.modalCloseBtn.addEventListener("click", () =>
      els.errorModal.classList.add("hidden")
    );
  }

  async function initApp() {
    [
      ["apiHealthPill", "api-health-pill"],
      ["apiHealthDot", "api-health-dot"],
      ["apiHealthText", "api-health-text"],
      ["rosterCountPill", "roster-count-pill"],
      ["themeLightBtn", "theme-light-btn"],
      ["themeDarkBtn", "theme-dark-btn"],
      ["langEnBtn", "lang-en-btn"],
      ["langItBtn", "lang-it-btn"],
      ["onboardingCard", "onboarding-card"],
      ["onboardStepKey", "onboard-step-key"],
      ["onboardStepModel", "onboard-step-model"],
      ["onboardStepRoster", "onboard-step-roster"],
      ["onboardSettingsBtn", "onboard-settings-btn"],
      ["onboardRosterBtn", "onboard-roster-btn"],
      ["quickPresetSelect", "quick-preset-select"],
      ["quickLanguageSelect", "quick-language-select"],
      ["dropzone", "dropzone"],
      ["dropzoneLoading", "dropzone-loading"],
      ["dropzoneLoadingText", "dropzone-loading-text"],
      ["dropzoneIdle", "dropzone-idle"],
      ["dropzoneSelected", "dropzone-selected"],
      ["browseFileBtn", "browse-file-btn"],
      ["browseFolderBtn", "browse-folder-btn"],
      ["clearInputBtn", "clear-input-btn"],
      ["selectedModeBadge", "selected-mode-badge"],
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
      ["preflightCheckpoints", "preflight-checkpoints"],
      ["preflightQueueList", "preflight-queue-list"],
      ["startBtn", "start-btn"],
      ["cancelBtn", "cancel-btn"],
      ["runElapsedTimer", "run-elapsed-timer"],
      ["runStageBadge", "run-stage-badge"],
      ["runFileCounter", "run-file-counter"],
      ["pipelineStepper", "pipeline-stepper"],
      ["progressFill", "progress-fill"],
      ["cooldownBanner", "cooldown-banner"],
      ["logDetails", "log-details"],
      ["logStream", "log-stream"],
      ["copyLogsBtn", "copy-logs-btn"],
      ["clearLogsBtn", "clear-logs-btn"],
      ["notesPreviewCard", "notes-preview-card"],
      ["previewFilePath", "preview-file-path"],
      ["previewUsageBadge", "preview-usage-badge"],
      ["previewCostBadge", "preview-cost-badge"],
      ["copyRecapBtn", "copy-recap-btn"],
      ["copyNotesBtn", "copy-notes-btn"],
      ["regenerateSummaryBtn", "regenerate-summary-btn"],
      ["openFileBtn", "open-file-btn"],
      ["openFolderBtn", "open-folder-btn"],
      ["fullscreenNotesBtn", "fullscreen-notes-btn"],
      ["previewTabs", "preview-tabs"],
      ["notesSectionTabs", "notes-section-tabs"],
      ["notesSearchInput", "notes-search-input"],
      ["notesSearchCount", "notes-search-count"],
      ["notesSearchPrevBtn", "notes-search-prev-btn"],
      ["notesSearchNextBtn", "notes-search-next-btn"],
      ["notesSearchClearBtn", "notes-search-clear-btn"],
      ["toggleQuickfixBtn", "toggle-quickfix-btn"],
      ["quickfixPanel", "quickfix-panel"],
      ["quickfixFindInput", "quickfix-find-input"],
      ["quickfixReplaceInput", "quickfix-replace-input"],
      ["quickfixCaseCheck", "quickfix-case-check"],
      ["quickfixWholeWordCheck", "quickfix-word-check"],
      ["quickfixMatchCount", "quickfix-match-count"],
      ["quickfixApplyBtn", "quickfix-apply-btn"],
      ["markdownPreview", "markdown-preview"],
      ["glossarySuggestionsBox", "glossary-suggestions-box"],
      ["glossarySuggestionsList", "glossary-suggestions-list"],
      ["addAllGlossaryBtn", "add-all-glossary-btn"],
      ["addMemberBtn", "add-member-btn"],
      ["presetSelect", "preset-select"],
      ["presetNameInput", "preset-name-input"],
      ["savePresetBtn", "save-preset-btn"],
      ["deletePresetBtn", "delete-preset-btn"],
      ["rosterRows", "roster-rows"],
      ["campaignGlossaryTextarea", "campaign-glossary-textarea"],
      ["autosaveStatus", "autosave-status"],
      ["settingsTabBasic", "settings-tab-basic"],
      ["settingsTabAdvanced", "settings-tab-advanced"],
      ["apiKeyInput", "api-key-input"],
      ["toggleKeyVisBtn", "toggle-key-vis-btn"],
      ["loadModelsBtn", "load-models-btn"],
      ["modelsStatusText", "models-status-text"],
      ["modelSelect", "model-select"],
      ["advancedModelSelect", "advanced-model-select"],
      ["summaryModelSelect", "summary-model-select"],
      ["showPreviewToggle", "show-preview-toggle"],
      ["settingsUiLanguageSelect", "settings-ui-language-select"],
      ["settingsLanguageSelect", "settings-language-select"],
      ["notifyCompleteToggle", "notify-complete-toggle"],
      ["soundCompleteToggle", "sound-complete-toggle"],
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
    try {
      bindEvents();

      const cfg = await window.pywebview.api.get_initial_state();
      if (window.dndI18n && typeof window.dndI18n.load === "function") {
        await window.dndI18n.load(cfg.ui_language || "en");
      }
      applyStateToUI(cfg);
      if (cfg.load_error) {
        showModal(t("errors.configError"), cfg.load_error);
      }
      appendLog("Ready. Drop a recording or session folder to inspect and transcribe.", "info");

      if (cfg.api_key) {
        await refreshModels(cfg.api_key);
      }
    } catch (err) {
      console.error("DnD Scribe initApp failed:", err);
      if (els.errorModal && els.modalTitle && els.modalMessage) {
        showModal(t("common.error"), String(err?.message || err));
      }
    }
  }

  let appBooted = false;
  function bootApp() {
    if (appBooted) return;
    appBooted = true;
    initApp();
  }

  if (window.pywebview && window.pywebview.api) {
    bootApp();
  } else {
    window.addEventListener("pywebviewready", bootApp, { once: true });
  }
})();
