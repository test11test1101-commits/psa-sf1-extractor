"""End-to-end processing pipeline for PSA documents."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import threading
from typing import Callable, List, Optional, Sequence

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


def process_psa_batch(
    file_paths: Sequence[str | Path],
    max_workers: int = 4,
    gemini_api_key: Optional[str] = None,
    on_progress: Optional[Callable[[int, int, PSADocumentRecord], None]] = None,
) -> List[PSADocumentRecord]:
    """Process multiple PSA files concurrently while preserving input order."""
    paths = [Path(p) for p in file_paths]
    total = len(paths)
    if total == 0:
        return []

    results: List[Optional[PSADocumentRecord]] = [None] * total
    thread_local = threading.local()

    def _get_thread_ocr() -> OCREngine:
        if not hasattr(thread_local, "engine"):
            thread_local.engine = OCREngine()
        return thread_local.engine

    def _run_one(idx: int, path: Path) -> tuple[int, PSADocumentRecord]:
        try:
            engine = None if (gemini_api_key or get_default_gemini_api_key()) else _get_thread_ocr()
            rec = process_psa_file(path, ocr_engine=engine, gemini_api_key=gemini_api_key)
        except Exception as exc:
            rec = PSADocumentRecord(
                source_file=path.name,
                format_detected="Error",
                status="Error",
                warnings=[str(exc)],
            )
        return idx, rec

    workers = max(1, min(max_workers, total))
    completed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_run_one, idx, p) for idx, p in enumerate(paths)]
        for fut in as_completed(futures):
            idx, rec = fut.result()
            results[idx] = rec
            completed += 1
            if on_progress is not None:
                on_progress(completed, total, rec)

    return [r for r in results if r is not None]

