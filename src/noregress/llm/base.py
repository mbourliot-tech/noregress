"""LLM provider base — abstract interface for all LLM backends.

Every provider (Ollama, OpenAI, Anthropic, ...) implements this interface.
The impact analyzer depends only on this abstraction, not on any specific backend.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from noregress.core.impact.analyzer import Severity, Verdict


@dataclass
class LLMResponse:
    """Structured response from an LLM analysis call."""

    reasoning: str = ""
    severity: Severity | None = None
    verdict: Verdict | None = None  # "regression" | "risk" | "safe"
    summary: str = ""
    recommendations: list[str] = field(default_factory=list)
    # Plan de recette : tests fonctionnels manuels ciblés sur le changement
    manual_checks: list[str] = field(default_factory=list)
    # Cas de test automatisés suggérés (symboles modifiés jamais exécutés)
    suggested_tests: list[str] = field(default_factory=list)
    affected_locations: list[str] = field(default_factory=list)
    raw: str = ""  # Raw model output for debugging
    parsed_ok: bool = True  # False when the model's output was not valid JSON


class LLMProvider(ABC):
    """Abstract base class for LLM providers.

    Implementations must provide ``analyze``, which receives a structured prompt
    and returns a typed LLMResponse with severity, reasoning, and recommendations.
    """

    @abstractmethod
    def analyze(self, prompt: str) -> LLMResponse:
        """Run an analysis prompt and return a structured response."""
        ...

    def chat(self, prompt: str) -> str:
        """Free-form single-turn chat — returns the raw model text.

        Public API used by the chat dialog worker; providers that only
        support structured analysis may leave the default.
        """
        raise NotImplementedError(f"{type(self).__name__} does not support chat")

    def health_check(self) -> bool:
        """Check if the provider is reachable and ready. Default: assume yes."""
        return True
