/**
 * عقد هندسة أوامر الوكلاء — مطابق لعقد خدمة
 * ‎/api/v1/ai/agent-instructions حصراً.
 */

/** عرض توجيهات وكيل واحد كما تعيده الخدمة. */
export interface AgentInstructionView {
  agent_key: string;
  name: string;
  description: string;
  applies_to: string;
  instructions: string;
  default_instructions: string;
  is_default: boolean;
  can_persist: boolean;
  updated_at: string | null;
  updated_by: string | null;
}

/** عرض السجل الكامل لكل الوكلاء. */
export interface AgentInstructionsCatalog {
  agents: AgentInstructionView[];
  can_persist: boolean;
}

/** حمولة تحديث توجيهات وكيل واحد. */
export interface AgentInstructionUpdate {
  instructions: string;
}
