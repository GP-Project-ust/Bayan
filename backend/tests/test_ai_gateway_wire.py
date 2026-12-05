"""اختبارات النموذج السلكي لبوابة الذكاء الاصطناعي — مخطط قابل لـ Gemini بلا قيود.

Gemini يرفض (400 INVALID_ARGUMENT) مخططات الاستجابة كثيرة حالات التقيد؛
البوابة ترسل نسخة سلكية مجردة ثم تتحقق صارماً ضد النموذج الأصلي.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel, ValidationError

from app.services.onboarding.semantics.ai_gateway import (
    AIDomainClassificationResponse,
    AISemanticResponse,
    _wire_schema_model,
)


def test_wire_model_drops_constraints_but_keeps_shape() -> None:
    wire = _wire_schema_model(AIDomainClassificationResponse)
    # الأسماء نفسها والأنواع الأساسية دون قيود
    assert set(wire.model_fields) == set(AIDomainClassificationResponse.model_fields)
    # حقل confidence يبقى رقماً وdomains قائمة — لكن دون حدود ge/le/max_length
    fields_json = wire.model_json_schema()
    props = fields_json.get("properties", {})
    assert props.get("domains", {}).get("type") == "array"
    # الحقول المتشعبة داخل $defs: confidence رقم (أو Optional رقم) بلا قيود
    item_defs = fields_json.get("$defs", {}).get("AIDomainDefinitionItemWire", {})
    item_props = item_defs.get("properties", {})
    confidence = item_props.get("confidence", {})
    assert confidence.get("type") == "number" or any(
        sub.get("type") == "number" for sub in confidence.get("anyOf", [])
    )
    # لا آثار لقيود الأطوال/الأنماط في المخطط السلكي
    dumped = str(fields_json)
    for banned in ("minLength", "maxLength", "pattern", "minimum", "maximum"):
        assert banned not in dumped, f"القيد {banned} يجب ألا يظهر في المخطط السلكي"


def test_wire_model_accepts_oversized_values() -> None:
    wire = _wire_schema_model(AISemanticResponse)
    long_table = {
        "physical_ref": "public." + "t" * 300,
        "domain_key": "finance",
        "domain_name_ar": "المالية " * 100,
        "domain_description_ar": "وصف طويل جداً " * 100,
        "label_ar": "علامة",
        "description_ar": "وصف",
        "synonyms_ar": ["مرادف"] * 50,
        "entity_type": "business_entity",
    }
    parsed = wire.model_validate({"tables": [long_table]})
    assert len(parsed.tables) == 1


def test_strict_validation_still_enforced_after_wire() -> None:
    # مخرج خارج النموذج الصارم يجب أن يُرفض عند التحقق النهائي بعد النداء
    with pytest.raises(ValidationError):
        AISemanticResponse.model_validate(
            {
                "tables": [
                    {
                        "physical_ref": "public.op_student",
                        "domain_key": "finance",
                        # domain_name_ar لاتيني — يخالف نمط العربية الصارم
                        "domain_name_ar": "Finance Domain",
                        "domain_description_ar": "وصف عربي صالح للنطاق المالي",
                        "label_ar": "الطالب",
                        "description_ar": "وصف عربي صالح",
                        "entity_type": "business_entity",
                    }
                ]
            }
        )


def test_wire_models_are_cached_and_distinct() -> None:
    first = _wire_schema_model(AIDomainClassificationResponse)
    second = _wire_schema_model(AIDomainClassificationResponse)
    other = _wire_schema_model(AISemanticResponse)
    assert first is second
    assert first is not other
    assert issubclass(first, BaseModel)
