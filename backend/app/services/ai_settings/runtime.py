"""طلب-محلي لإعدادات مزوّد الذكاء الخاصة بمؤسسة معينة.

يُضبط بواسطة مسارات المحادثة قبل استدعاء المخطط، فتقرأه مصانع النموذج
والتضمين في نفس الطلب فقط. لا يغيّر الإعدادات العامة للمنصة ولا يتسرب بين
المؤسسات أو الطلبات المتزامنة.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator, Optional


@dataclass(frozen=True)
class RuntimeAIConfig:
    provider: str
    llm_model: str
    embedding_model: str
    embedding_dimensions: int
    ollama_base_url: str = "http://localhost:11434"
    openai_base_url: str = ""
    rag_score_threshold: float = 0.35
    api_key: str = ""


_CURRENT: ContextVar[Optional[RuntimeAIConfig]] = ContextVar(
    "bayan_runtime_ai_config", default=None
)
_GLOBAL_KEYS: dict[str, str] = {}


def set_runtime_key(provider: str, api_key: str) -> None:
    value = str(api_key or "").strip()
    if value:
        _GLOBAL_KEYS[str(provider).strip().lower()] = value


def clear_runtime_key(provider: str) -> None:
    _GLOBAL_KEYS.pop(str(provider).strip().lower(), None)


def runtime_key(provider: str) -> str:
    return _GLOBAL_KEYS.get(str(provider).strip().lower(), "")


def current_ai_config() -> Optional[RuntimeAIConfig]:
    return _CURRENT.get()


@contextmanager
def use_ai_config(config: Optional[RuntimeAIConfig]) -> Iterator[None]:
    if config is None:
        yield
        return
    token = _CURRENT.set(config)
    try:
        yield
    finally:
        _CURRENT.reset(token)
