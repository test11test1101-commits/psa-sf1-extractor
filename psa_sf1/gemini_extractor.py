"""Optional Gemini Vision API extractor for high-accuracy PSA Birth Certificate reading."""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .models import PSADocumentRecord


def get_default_gemini_api_key() -> str:
    """Load default Gemini API key from GEMINI_API_KEY env var or local .gemini_key file."""
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    search_dirs = [Path(__file__).resolve().parent.parent]
    if hasattr(sys, "_MEIPASS"):
        search_dirs.insert(0, Path(sys._MEIPASS))
    if getattr(sys, "frozen", False):
        search_dirs.insert(0, Path(sys.executable).resolve().parent)
    for directory in search_dirs:
        key_file = directory / ".gemini_key"
        if key_file.is_file():
            return key_file.read_text(encoding="utf-8").strip()
    return ""


def check_gemini_connected(api_key: Optional[str] = None, timeout: float = 4.0) -> bool:
    """Return True if a Gemini API key is configured and reachable online."""
    key = (api_key or get_default_gemini_api_key()).strip()
    if not key:
        return False
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={key}&pageSize=1"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


GEMINI_PROMPT = """You are reading a Philippine PSA / NSO / Local Civil Registrar (LCR) Certificate of Live Birth (any format or era: 1993, pre-2007, 2007, 2016, current, printed, typewritten, or handwritten, even with faded text or blotted ink).
First check if this is a Birth Certificate (not a Certificate of Marriage or Certificate of Death):
- If it is a Certificate of Marriage or Certificate of Death, set "is_supported_birth_cert" to false and explain in "warning".
- Otherwise set "is_supported_birth_cert" to true and extract ONLY these 5 fields:
  1. "name": Child's full name in "FIRST MIDDLE LAST" uppercase format (Item 1. NAME / Name of Child).
  2. "birthdate": Child's date of birth normalized to "MM/DD/YYYY" (Item 3. DATE OF BIRTH).
  3. "sex": "M" for Male or "F" for Female (Item 2. SEX).
  4. "father_name": Father's full name in "FIRST MIDDLE LAST" uppercase format (Father's Name / Item 14. NAME).
  5. "mother_maiden_name": Mother's maiden name in "FIRST MIDDLE LAST" uppercase format (Mother's Maiden Name / Item 7. MAIDEN NAME).
  6. "format_detected": e.g. "Pre-2007 (NSO/LCR)", "2007 (NSO/PSA)", or "Current (PSA)".

Return ONLY valid JSON with keys:
is_supported_birth_cert, format_detected, name, birthdate, sex, father_name, mother_maiden_name, warning
Leave any unreadable field as ""."""


def extract_with_gemini(
    cleaned_image: np.ndarray,
    source_file: str,
    api_key: Optional[str] = None,
    model: str = "gemini-3.8-flash",
) -> PSADocumentRecord:
    """Send an OpenCV-cleaned PSA image to Gemini Vision API and return a PSADocumentRecord."""
    key = (api_key or get_default_gemini_api_key()).strip()
    if not key:
        raise ValueError("Gemini API key is required.")

    ok, buf = cv2.imencode(".jpg", cleaned_image, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        raise ValueError("Failed to encode image for Gemini API.")
    b64_img = base64.b64encode(buf.tobytes()).decode("ascii")

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": GEMINI_PROMPT},
                    {"inline_data": {"mime_type": "image/jpeg", "data": b64_img}},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }
    body_bytes = json.dumps(payload).encode("utf-8")

    candidates = [
        model,
        "gemini-3-flash-preview",
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.0-flash",
    ]
    seen = set()
    raw = None
    last_err: Optional[Exception] = None
    for candidate_model in candidates:
        if candidate_model in seen:
            continue
        seen.add(candidate_model)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate_model}:generateContent?key={key}"
        req = urllib.request.Request(
            url,
            data=body_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=18) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
                break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            last_err = RuntimeError(f"Gemini API error ({exc.code}): {detail[:220]}")
            if exc.code in (404, 429, 500, 503):
                continue
            raise last_err from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_err = RuntimeError(f"Gemini API timeout/network error: {exc}")
            continue

    if raw is None:
        raise last_err or RuntimeError("Gemini API request failed.")

    text_out = raw["candidates"][0]["content"]["parts"][0]["text"]
    data = json.loads(text_out)

    warnings = []
    if not data.get("is_supported_birth_cert", True):
        warnings.append(data.get("warning") or "Unsupported PSA document format.")
        return PSADocumentRecord(
            source_file=source_file,
            format_detected=data.get("format_detected", "Unsupported"),
            status="Check",
            warnings=warnings,
        )

    name = str(data.get("name", "")).strip().upper()
    birthdate = str(data.get("birthdate", "")).strip()
    sex = str(data.get("sex", "")).strip().upper()
    father_name = str(data.get("father_name", "")).strip().upper()
    mother_maiden_name = str(data.get("mother_maiden_name", "")).strip().upper()

    missing = [
        label
        for label, val in [
            ("Name", name),
            ("Birthdate", birthdate),
            ("Sex", sex),
            ("Father's Name", father_name),
            ("Mother's Maiden Name", mother_maiden_name),
        ]
        if not val
    ]
    if missing:
        warnings.append(f"Missing/unreadable: {', '.join(missing)}")

    return PSADocumentRecord(
        source_file=source_file,
        name=name,
        birthdate=birthdate,
        sex=sex,
        father_name=father_name,
        mother_maiden_name=mother_maiden_name,
        format_detected=str(data.get("format_detected", "PSA (Gemini)")),
        status="OK" if not warnings else "Check",
        warnings=warnings,
    )

