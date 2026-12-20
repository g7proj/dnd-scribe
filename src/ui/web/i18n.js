(() => {
  "use strict";

  const EMBEDDED_FALLBACK_EN = {
    brand: { title: "DnD Scribe", subtitle: "Session Chronicler" },
    nav: { transcribe: "Transcribe", roster: "Party Roster", settings: "Settings" },
    common: { ok: "OK", error: "Error", notice: "Notice" },
    settings: {
      autoSaveSaved: "Saved",
      autoSaveSaving: "Saving...",
      autoSaveError: "Save error",
    },
  };

  const bundles = {};
  let currentLang = "en";

  function normalizeLang(lang) {
    return String(lang || "").trim().toLowerCase().startsWith("it") ? "it" : "en";
  }

  function lookupKey(obj, key) {
    if (!obj || typeof obj !== "object") return undefined;
    const parts = String(key || "").split(".");
    let cur = obj;
    for (const part of parts) {
      if (cur == null || typeof cur !== "object" || !(part in cur)) {
        return undefined;
      }
      cur = cur[part];
    }
    return typeof cur === "string" ? cur : undefined;
  }

  async function fetchBundle(lang) {
    const code = normalizeLang(lang);
    if (bundles[code]) return bundles[code];
    try {
      const response = await fetch(`./locales/${code}.json`, { cache: "no-store" });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const parsed = await response.json();
      if (parsed && typeof parsed === "object") {
        bundles[code] = parsed;
        return parsed;
      }
    } catch {
      // Fallback handled cleanly by lookup order below.
    }
    return null;
  }

  function interpolate(template, params) {
    if (!params || typeof params !== "object") return template;
    return template.replace(/\{(\w+)\}/g, (match, name) => {
      if (Object.prototype.hasOwnProperty.call(params, name)) {
        return String(params[name]);
      }
      return match;
    });
  }

  function t(key, params) {
    const active = lookupKey(bundles[currentLang], key);
    if (active !== undefined) return interpolate(active, params);
    const en = lookupKey(bundles.en, key);
    if (en !== undefined) return interpolate(en, params);
    const fallback = lookupKey(EMBEDDED_FALLBACK_EN, key);
    if (fallback !== undefined) return interpolate(fallback, params);
    return String(key || "");
  }

  function applyTranslations(root = document) {
    document.documentElement.lang = currentLang;
    const scope = root && typeof root.querySelectorAll === "function" ? root : document;

    scope.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (key) {
        el.textContent = t(key);
      }
    });
    scope.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const key = el.getAttribute("data-i18n-placeholder");
      if (key) {
        el.setAttribute("placeholder", t(key));
      }
    });
    scope.querySelectorAll("[data-i18n-title]").forEach((el) => {
      const key = el.getAttribute("data-i18n-title");
      if (key) {
        el.setAttribute("title", t(key));
      }
    });
    scope.querySelectorAll("[data-i18n-aria-label]").forEach((el) => {
      const key = el.getAttribute("data-i18n-aria-label");
      if (key) {
        el.setAttribute("aria-label", t(key));
      }
    });
  }

  async function load(lang) {
    await fetchBundle("en");
    const target = normalizeLang(lang);
    if (target !== "en") {
      await fetchBundle(target);
    }
    currentLang = bundles[target] ? target : "en";
    applyTranslations(document);
    return currentLang;
  }

  async function setLanguage(lang) {
    const target = normalizeLang(lang);
    if (!bundles.en) {
      await fetchBundle("en");
    }
    if (!bundles[target]) {
      await fetchBundle(target);
    }
    currentLang = bundles[target] ? target : "en";
    applyTranslations(document);
    return currentLang;
  }

  function getLanguage() {
    return currentLang;
  }

  window.dndI18n = {
    load,
    setLanguage,
    t,
    applyTranslations,
    getLanguage,
  };
})();
