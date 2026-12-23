"""Deterministic report intent, shared by routing and document creation."""

import re

_REPORT = re.compile(
    r"تقر[يى]ر|تقارير|ملخص شامل|صيغة رسمية|"
    r"\breport\b|\bpdf\b|\bexcel\b|\bxlsx\b|\bcsv\b|\bdocx\b",
    re.I,
)


def report_requested(question: str) -> bool:
    return bool(_REPORT.search(question or ""))


def report_format(question: str) -> str:
    text = question.casefold()
    if "pdf" in text or "بي دي إف" in text:
        return "pdf"
    if "xlsx" in text or "excel" in text or "إكسل" in text or "اكسل" in text:
        return "xlsx"
    return "csv" if "csv" in text else "docx"
