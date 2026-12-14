"""عقود هندسة أوامر الوكلاء: التحقق الصارم قبل أي تخزين أو تطبيق."""

from __future__ import annotations

from pydantic import BaseModel, Field

MIN_INSTRUCTIONS_LENGTH = 10
MAX_INSTRUCTIONS_LENGTH = 6000


class AgentInstructionUpdate(BaseModel):
    """حمولة تحديث توجيهات وكيل واحد."""

    instructions: str = Field(
        min_length=MIN_INSTRUCTIONS_LENGTH,
        max_length=MAX_INSTRUCTIONS_LENGTH,
        description="التوجيهات الجديدة للوكيل (تُلحق بالبرومبت الأساسي)",
    )


class AgentInstructionView(BaseModel):
    """عرض توجيهات وكيل واحد للقراءة من الواجهات."""

    agent_key: str
    name: str
    description: str
    applies_to: str
    instructions: str
    default_instructions: str
    is_default: bool
    can_persist: bool
    updated_at: str | None = None
    updated_by: str | None = None


class AgentInstructionsCatalog(BaseModel):
    """عرض كامل لسجل توجيهات الوكلاء."""

    agents: list[AgentInstructionView]
    can_persist: bool
