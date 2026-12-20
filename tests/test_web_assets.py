"""Static integrity tests for offline web UI DOM bindings, i18n keys, and bridge calls."""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.ui.bridge import DesktopBridge

WEB_DIR = Path(__file__).resolve().parent.parent / "src" / "ui" / "web"
INDEX_HTML = WEB_DIR / "index.html"
APP_JS = WEB_DIR / "app.js"
LOCALES_DIR = WEB_DIR / "locales"


def _has_nested_key(data: dict[str, object], dotted_key: str) -> bool:
    current: object = data
    for part in dotted_key.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return isinstance(current, str)


def test_app_js_dom_bindings_match_index_html() -> None:
    """Every DOM binding in app.js must exist in index.html, and every els.* use must be bound."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    js = APP_JS.read_text(encoding="utf-8")

    html_ids = set(re.findall(r'id="([^"]+)"', html))
    js_pairs = re.findall(r'\["(\w+)",\s*"([^"]+)"\]', js)
    assert js_pairs, "Expected DOM element binding pairs in app.js."

    missing_ids = [(key, dom_id) for key, dom_id in js_pairs if dom_id not in html_ids]
    assert missing_ids == [], f"DOM IDs referenced in app.js missing from index.html: {missing_ids}"

    defined_keys = {key for key, _ in js_pairs}
    used_keys = set(re.findall(r"\bels\.(\w+)", js))
    undefined_keys = sorted(used_keys - defined_keys)
    assert undefined_keys == [], f"els.* keys used without binding in app.js: {undefined_keys}"


def test_html_and_js_i18n_keys_exist_in_all_locales() -> None:
    """Every static i18n key in index.html and app.js must exist in en.json and it.json."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    js = APP_JS.read_text(encoding="utf-8")

    en_bundle = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
    it_bundle = json.loads((LOCALES_DIR / "it.json").read_text(encoding="utf-8"))

    html_keys = set(re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', html))
    js_keys = set(re.findall(r'\bt\("([^"]+)"', js))
    all_keys = sorted(html_keys | js_keys)
    assert all_keys, "Expected static i18n keys in index.html and app.js."

    missing_en = [key for key in all_keys if not _has_nested_key(en_bundle, key)]
    missing_it = [key for key in all_keys if not _has_nested_key(it_bundle, key)]
    assert missing_en == [], f"Missing keys in en.json: {missing_en}"
    assert missing_it == [], f"Missing keys in it.json: {missing_it}"


def test_app_js_bridge_api_calls_exist_on_desktop_bridge() -> None:
    """Every window.pywebview.api.<method> call in app.js must exist on DesktopBridge."""
    js = APP_JS.read_text(encoding="utf-8")
    api_calls = sorted(set(re.findall(r"pywebview\.api\.([a-zA-Z0-9_]+)", js)))
    assert api_calls, "Expected pywebview.api.* calls in app.js."

    missing_methods = [
        name
        for name in api_calls
        if name.startswith("_") or not callable(getattr(DesktopBridge, name, None))
    ]
    assert missing_methods == [], (
        f"Bridge methods called from app.js missing on DesktopBridge: {missing_methods}"
    )
