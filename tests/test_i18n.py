"""Unit tests verifying offline UI locale bundle integrity and parity."""

from __future__ import annotations

import json
import re
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parent.parent / "src" / "ui" / "web" / "locales"
_PLACEHOLDER_PATTERN = re.compile(r"\{(\w+)\}")


def _flatten_locale(node: dict[str, object], prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in node.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten_locale(value, full_key))
        elif isinstance(value, str):
            flat[full_key] = value
        else:
            raise AssertionError(f"Locale value for '{full_key}' must be a string or object.")
    return flat


def test_locale_bundles_exist_and_share_exact_keys_and_placeholders() -> None:
    """en.json and it.json must have identical key sets, placeholders, and non-empty strings."""
    en_path = LOCALES_DIR / "en.json"
    it_path = LOCALES_DIR / "it.json"
    assert en_path.is_file()
    assert it_path.is_file()

    en_raw = json.loads(en_path.read_text(encoding="utf-8"))
    it_raw = json.loads(it_path.read_text(encoding="utf-8"))
    assert isinstance(en_raw, dict)
    assert isinstance(it_raw, dict)

    en_flat = _flatten_locale(en_raw)
    it_flat = _flatten_locale(it_raw)

    assert set(en_flat.keys()) == set(it_flat.keys())

    for key in sorted(en_flat):
        en_val = en_flat[key]
        it_val = it_flat[key]
        assert en_val.strip(), f"Empty English translation for '{key}'"
        assert it_val.strip(), f"Empty Italian translation for '{key}'"
        assert "notebooklm" not in en_val.lower(), f"Forbidden mention in en.json '{key}'"
        assert "notebooklm" not in it_val.lower(), f"Forbidden mention in it.json '{key}'"
        assert set(_PLACEHOLDER_PATTERN.findall(en_val)) == set(
            _PLACEHOLDER_PATTERN.findall(it_val)
        ), f"Mismatched placeholders for '{key}'"
