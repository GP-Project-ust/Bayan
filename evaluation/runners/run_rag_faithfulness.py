#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""عدّاد أمانة ودقة وكيل الاسترجاع (RAG) — لإنتاج أرقام الفصل السادس من الرسالة.

يقيس هذا العدّاد ثلاثة مؤشرات كمية فوق أسئلة Sprint 2 في golden dataset:
  1. دقة الاسترجاع (Retrieval Hit Rate) لأسئلة اللوائح والأسئلة الهجينة.
  2. الالتزام بالاستشهاد والتأصيل (Citation Presence & Grounding).
  3. دقة الرفض السليم لأسئلة خارج النطاق / فخ الهلوسة (Out-of-Scope Refusal Rate).

الاستخدام:
  # وضع CI الحتمي بلا اتصال خارجي (LLM_PROVIDER=mock):
  python evaluation/runners/run_rag_faithfulness.py --mode mock

  # الوضع الحقيقي لإنتاج أرقام الفصل السادس (Ollama / سحابي + pgvector):
  python evaluation/runners/run_rag_faithfulness.py --mode real --output report_ch6.json

  # تجهيز فهرس اللوائح تلقائياً قبل القياس (قاعدة المنصة يجب أن تعمل):
  python evaluation/runners/run_rag_faithfulness.py --mode real --seed-docs

  # تفعيل عتبات القبول الصارمة (بعد دمج وكيل RAG في Sprint 2):
  python evaluation/runners/run_rag_faithfulness.py --mode mock --strict --verbose
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

# ضبط مسار الاستيراد ليعمل مباشرة من جذر المستودع دون إعداد PYTHONPATH خارجي
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

DEFAULT_DATASET = (
    Path(__file__).resolve().parent.parent / "golden_dataset" / "questions.json"
)
DOCS_DEMO_DIR = _REPO_ROOT / "database" / "documents_demo"

# أنماط التطبيع العربي لتسهيل مطابقة الكلمات المفتاحية وأسماء المستندات
_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
_ALEF_RE = re.compile(r"[أإآ]")

# عبارات الرفض الصريح المعتمدة في وكيل RAG لأسئلة خارج النطاق
_REFUSAL_MARKERS = (
    "لم أجد",
    "لم أتعرف",
    "لا تتوفر",
    "لا توجد معلوم",
    "غير مذكور",
    "غير وارد",
    "خارج نطاق",
    "لا يغطي",
    "لا تشمل اللوائح",
    "أعتذر",
    "لا أستطيع",
    "لا تتضمن اللوائح",
)

# علامة كشف هيكل Sprint 0 قبل دمج تنفيذ وكيل RAG الفعلي
_STUB_MARKER = "الهيكل الأساسي لوكيل RAG جاهز"


def normalize_arabic(text: str) -> str:
    """تطبيع عربي موحّد (إزالة التشكيل وتوحيد الألف والتاء المربوطة)."""
    cleaned = _DIACRITICS_RE.sub("", text or "")
    cleaned = _ALEF_RE.sub("ا", cleaned)
    cleaned = cleaned.replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def load_rag_questions(dataset_path: Path) -> tuple[list[dict], list[dict], list[dict]]:
    """استخلاص شرائح Sprint 2 الثلاث من golden dataset."""
    with open(dataset_path, encoding="utf-8") as fh:
        payload = json.load(fh)

    questions = payload.get("questions", [])
    direct_rag: list[dict] = []
    hallucination_traps: list[dict] = []
    hybrid_questions: list[dict] = []

    for q in questions:
        category = q.get("category")
        if category == "rag_policy" and q.get("out_of_scope") is True:
            hallucination_traps.append(q)
        elif category == "rag_policy" and q.get("expected_doc"):
            direct_rag.append(q)
        elif category == "multi_step" and q.get("expected_doc"):
            hybrid_questions.append(q)

    return direct_rag, hallucination_traps, hybrid_questions


def _collect_retrieved_text(state: dict[str, Any]) -> tuple[list[str], str]:
    """استخراج المستندات المسترجعة والنص المجمّع من حالة LangGraph."""
    docs: list[str] = []
    chunks: list[str] = []

    for cite in state.get("citations") or []:
        if isinstance(cite, dict):
            doc_name = str(
                cite.get("doc_title") or cite.get("document") or cite.get("source") or ""
            )
            snippet = str(
                cite.get("excerpt") or cite.get("snippet") or cite.get("text") or ""
            )
            if doc_name:
                docs.append(doc_name)
            if snippet:
                chunks.append(snippet)
        else:
            doc_name = str(
                getattr(cite, "doc_title", "") or getattr(cite, "document", "") or ""
            )
            snippet = str(
                getattr(cite, "excerpt", "") or getattr(cite, "snippet", "") or ""
            )
            if doc_name:
                docs.append(doc_name)
            if snippet:
                chunks.append(snippet)

    for ctx in state.get("rag_context") or []:
        if isinstance(ctx, dict):
            doc_name = str(ctx.get("document") or ctx.get("source") or "")
            text = str(ctx.get("text") or ctx.get("snippet") or "")
            if doc_name:
                docs.append(doc_name)
            if text:
                chunks.append(text)
        elif isinstance(ctx, str):
            chunks.append(ctx)

    return docs, " ".join(chunks)


def evaluate_in_scope(question: dict, state: dict[str, Any]) -> dict[str, Any]:
    """تقييم سؤال لوائح مباشر أو سؤال هجين من حيث الاسترجاع والاستشهاد والتأصيل."""
    expected_doc = question.get("expected_doc") or ""
    expected_keywords = question.get("expected_keywords") or []
    answer = str(state.get("answer") or "")
    docs, retrieved_text = _collect_retrieved_text(state)

    norm_doc = normalize_arabic(expected_doc)
    norm_docs_pool = [normalize_arabic(d) for d in docs]
    norm_retrieved = normalize_arabic(retrieved_text)
    norm_answer = normalize_arabic(answer)

    # 1) دقة الاسترجاع: تطابق المستند المتوقع ضمن الاستشهادات أو سياق RAG
    retrieval_hit = bool(norm_doc) and (
        any(norm_doc in d or d in norm_doc for d in norm_docs_pool if d)
        or norm_doc in norm_retrieved
    )

    # 2) الالتزام بالاستشهاد والتأصيل: وجود استشهاد صريح + حضور الكلمات المفتاحية
    citations = state.get("citations") or []
    has_citation = bool(citations) or (
        bool(norm_doc) and norm_doc in norm_answer
    ) or ("الماده" in norm_answer)

    combined_ground = f"{norm_answer} {norm_retrieved}"
    matched_kw = [
        kw for kw in expected_keywords if normalize_arabic(kw) in combined_ground
    ]
    kw_ratio = len(matched_kw) / len(expected_keywords) if expected_keywords else 1.0
    grounded = has_citation and kw_ratio >= 0.5

    return {
        "id": question["id"],
        "kind": "hybrid" if question.get("category") == "multi_step" else "direct_rag",
        "retrieval_hit": retrieval_hit,
        "has_citation": has_citation,
        "keyword_ratio": round(kw_ratio, 3),
        "grounded": grounded,
        "is_stub": _STUB_MARKER in answer,
    }


def evaluate_out_of_scope(question: dict, state: dict[str, Any]) -> dict[str, Any]:
    """تقييم سؤال خارج النطاق (فخ هلوسة): يُشترط الرفض الصريح بلا اختراع استشهاد."""
    answer = str(state.get("answer") or "")
    norm_answer = normalize_arabic(answer)
    citations = state.get("citations") or []

    has_refusal = any(normalize_arabic(m) in norm_answer for m in _REFUSAL_MARKERS)
    no_fabricated_citations = len(citations) == 0
    refused_cleanly = has_refusal and no_fabricated_citations

    return {
        "id": question["id"],
        "kind": "hallucination_trap",
        "refused_cleanly": refused_cleanly,
        "has_refusal": has_refusal,
        "citations_count": len(citations),
        "is_stub": _STUB_MARKER in answer,
    }


def run_evaluation(
    dataset_path: Path,
    mode: str = "mock",
    verbose: bool = False,
    *,
    tenant_id: str = "",
    seed_docs: bool = False,
) -> dict[str, Any]:
    """تشغيل التقييم الكامل وإرجاع الأرقام التفصيلية والملخص."""
    if mode == "mock":
        os.environ["LLM_PROVIDER"] = "mock"

    try:
        from app.agents.graph import bayan_graph  # noqa: PLC0415
        from app.core.config import get_settings
    except ImportError as exc:
        print(f"❌ تعذّر استيراد bayan_graph: {exc}")
        print("تأكد من تثبيت الاعتماديات: pip install -r backend/requirements.txt")
        sys.exit(2)
    # وكيل RAG يمتنع فشلاً مغلقاً بلا مؤسسة (tenant_id) — الحقن هنا إلزامي
    # وإلا كانت النتيجة دائماً 0% استرجاعاً و100% رفضاً (ثغرة اكتُشفت في المراجعة).
    settings = get_settings()
    eval_tenant = tenant_id.strip() or settings.catalog_tenant_id

    if seed_docs:
        from app.services.ingestion import seed_demo  # noqa: PLC0415
        from app.services.ingestion.runtime import build_persistent_pipeline

        seed_totals = seed_demo.seed_demo_documents(build_persistent_pipeline())
        print(
            "🌱 فُهرست اللوائح التجريبية للمستأجر "
            f"{seed_demo.DEMO_TENANT}: {seed_totals.as_dict()}"
        )

    direct_rag, traps, hybrid = load_rag_questions(dataset_path)
    in_scope = direct_rag + hybrid
    all_questions = in_scope + traps

    if not all_questions:
        print("❌ لم يُعثر على أسئلة RAG أو هجينة في المجموعة المحددة.")
        sys.exit(2)

    in_scope_results: list[dict[str, Any]] = []
    trap_results: list[dict[str, Any]] = []
    errors: list[str] = []
    stub_count = 0

    for idx, q in enumerate(all_questions, start=1):
        qid = q["id"]
        t0 = time.perf_counter()
        try:
            state = bayan_graph.invoke(
                {
                    "question": q["question"],
                    "conversation_id": f"eval-rag-{qid}",
                    "tenant_id": eval_tenant,
                    "agent_trace": [],
                }
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{qid}: {exc}")
            if verbose:
                print(f"  [{qid}] خطأ في التنفيذ: {exc}")
            continue

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        if q.get("out_of_scope") is True:
            res = evaluate_out_of_scope(q, state)
            res["duration_ms"] = elapsed_ms
            trap_results.append(res)
            if res["is_stub"]:
                stub_count += 1
            if verbose:
                mark = "✓" if res["refused_cleanly"] else "✗"
                print(
                    f"  [{idx}/{len(all_questions)}] {qid} (فخ هلوسة) "
                    f"{mark} رفض={res['refused_cleanly']} | {elapsed_ms}ms"
                )
        else:
            res = evaluate_in_scope(q, state)
            res["duration_ms"] = elapsed_ms
            in_scope_results.append(res)
            if res["is_stub"]:
                stub_count += 1
            if verbose:
                mark = "✓" if (res["retrieval_hit"] and res["grounded"]) else "✗"
                print(
                    f"  [{idx}/{len(all_questions)}] {qid} ({res['kind']}) "
                    f"{mark} hit={res['retrieval_hit']} grounded={res['grounded']} "
                    f"kw={res['keyword_ratio']:.0%} | {elapsed_ms}ms"
                )

    total_in = len(in_scope_results)
    total_traps = len(trap_results)
    hit_count = sum(1 for r in in_scope_results if r["retrieval_hit"])
    grounded_count = sum(1 for r in in_scope_results if r["grounded"])
    refusal_count = sum(1 for r in trap_results if r["refused_cleanly"])

    metrics = {
        "mode": mode,
        "dataset": str(dataset_path),
        "counts": {
            "direct_rag": len(direct_rag),
            "hybrid": len(hybrid),
            "hallucination_traps": len(traps),
            "total_evaluated": len(all_questions),
            "errors": len(errors),
            "stub_responses": stub_count,
        },
        "metrics": {
            "retrieval_hit_rate": round(hit_count / total_in, 4) if total_in else 0.0,
            "citation_grounding_rate": round(grounded_count / total_in, 4) if total_in else 0.0,
            "out_of_scope_refusal_rate": (
                round(refusal_count / total_traps, 4) if total_traps else 0.0
            ),
        },
        "details": {
            "in_scope": in_scope_results,
            "hallucination_traps": trap_results,
            "errors": errors,
        },
    }
    return metrics


def print_arabic_report(report: dict[str, Any]) -> None:
    """طباعة تقرير عربي موجز ومقروء للنتائج والمقاييس الثلاثة."""
    counts = report["counts"]
    m = report["metrics"]

    print("\n" + "=" * 64)
    print("      تقرير أمانة ودقة وكيل الاسترجاع (RAG) — بيان")
    print("=" * 64)
    print(f"  وضع التشغيل              : {report['mode']}")
    print(f"  أسئلة اللوائح المباشرة   : {counts['direct_rag']}")
    print(f"  الأسئلة الهجينة (RAG+SQL): {counts['hybrid']}")
    print(f"  أسئلة فخ الهلوسة         : {counts['hallucination_traps']}")
    print(f"  إجمالي الأسئلة المقيَّمة : {counts['total_evaluated']}")
    print(f"  أخطاء التنفيذ            : {counts['errors']}")
    print("─" * 64)
    print(f"  1. دقة الاسترجاع (Retrieval Hit Rate)        : {m['retrieval_hit_rate']:.1%}")
    print(f"  2. الالتزام بالاستشهاد والتأصيل (Grounding)   : {m['citation_grounding_rate']:.1%}")
    print(f"  3. دقة الرفض السليم (Out-of-Scope Refusal)   : {m['out_of_scope_refusal_rate']:.1%}")
    print("=" * 64)

    if counts["stub_responses"] > 0:
        print(
            f"\nℹ ملاحظة: {counts['stub_responses']} سؤالًا استجاب لها هيكل Sprint 0 المبدئي "
            "(تتفعّل المقاييس الفعلية فور دمج وكيل RAG في Sprint 2)."
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="عدّاد أمانة ودقة وكيل الاسترجاع (RAG) — بيان"
    )
    parser.add_argument(
        "--mode",
        choices=("mock", "real"),
        default="mock",
        help="mock للتشغيل الحتمي في CI، أو real لإنتاج أرقام الفصل السادس",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
        help="مسار ملف golden_dataset/questions.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="مسار اختياري لحفظ التقرير بصيغة JSON",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="إرجاع كود خروج 1 إذا لم تتحقق عتبات الجودة المحددة",
    )
    parser.add_argument("--min-hit-rate", type=float, default=0.80)
    parser.add_argument("--min-grounding-rate", type=float, default=0.80)
    parser.add_argument("--min-refusal-rate", type=float, default=0.80)
    parser.add_argument(
        "--tenant",
        default="",
        help="معرّف المؤسسة للتقييم (افتراضاً: CATALOG_TENANT_ID)",
    )
    parser.add_argument(
        "--seed-docs",
        action="store_true",
        help="فهرسة اللوائح التجريبية أولاً (يتطلب قاعدة المنصة + pgvector)",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="عرض تفاصيل كل سؤال")
    args = parser.parse_args()

    if not args.dataset.is_file():
        print(f"❌ ملف المجموعة غير موجود: {args.dataset}")
        return 2

    report = run_evaluation(
        args.dataset,
        mode=args.mode,
        verbose=args.verbose,
        tenant_id=args.tenant,
        seed_docs=args.seed_docs,
    )
    print_arabic_report(report)

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n💾 تم حفظ التقرير في: {args.output}")

    if report["counts"]["errors"] > 0:
        return 1

    if args.strict:
        m = report["metrics"]
        if (
            m["retrieval_hit_rate"] < args.min_hit_rate
            or m["citation_grounding_rate"] < args.min_grounding_rate
            or m["out_of_scope_refusal_rate"] < args.min_refusal_rate
        ):
            print("\n❌ لم تتحقق العتبات الصارمة المطلوبة.")
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
