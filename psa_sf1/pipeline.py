"""End-to-end processing pipeline for PSA documents."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from .gemini_extractor import extract_with_gemini, get_default_gemini_api_key
from .image_processor import clean_image_for_ocr, load_images_from_file
from .models import PSADocumentRecord
from .ocr_engine import OCREngine
from .psa_parser import parse_psa_document


def process_psa_file(
    file_path: str | Path,
    ocr_engine: Optional[OCREngine] = None,
    gemini_api_key: Optional[str] = None,
) -> PSADocumentRecord:
    """Load a .jpg/.pdf PSA file, clean with OpenCV, run Gemini Vision (if key available) or offline OCR."""
    path = Path(file_path)
    images = load_images_from_file(path)
    cleaned = clean_image_for_ocr(images[0])

    effective_key = (gemini_api_key or get_default_gemini_api_key()).strip()
    if effective_key:
        try:
            return extract_with_gemini(cleaned, path.name, api_key=effective_key)
        except Exception as exc:
            engine = ocr_engine or OCREngine()
            blocks, full_text = engine.extract(cleaned)
            rec = parse_psa_document(path.name, blocks, full_text)
            rec.warnings.append(f"Gemini unavailable ({exc}); used offline OCR.")
            if rec.status == "OK":
                rec.status = "Check"
            return rec

    engine = ocr_engine or OCREngine()
    blocks, full_text = engine.extract(cleaned)
    return parse_psa_document(path.name, blocks, full_text)

