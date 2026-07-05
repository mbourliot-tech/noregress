"""LLM provider factory — creates the appropriate provider from LLMConfig.

Uses ``litellm`` as the unified backend, which supports Ollama (local),
OpenAI, Anthropic, and many other APIs through a single interface.

Authentication is resolved at provider creation time based on
``LLMConfig.auth_method``:
- "none"   → no key (local Ollama).
- "api_key"→ key retrieved from the OS keychain via ``llm.secrets``.
- "env_var"→ key read from the named environment variable.

Some models (Claude Opus 4.8 thinking, o-series reasoning, etc.) do not
support ``temperature``. We set ``litellm.drop_params = True`` so litellm
silently drops unsupported parameters instead of raising an error.
"""

from __future__ import annotations

import logging
import os
import time

from noregress.config.settings import LLMConfig
from noregress.core.impact.analyzer import Severity, Verdict
from noregress.llm.base import LLMProvider, LLMResponse
from noregress.llm.prompts import SYSTEM_PROMPT, parse_llm_response
from noregress.llm.secrets import get_api_key, store_api_key

logger = logging.getLogger(__name__)

# Enable litellm to silently drop unsupported parameters (e.g. temperature
# on Claude thinking models, o-series reasoning models). This prevents
# UnsupportedParamsError at call time.
# Done at import time so it applies to all litellm.completion calls.
try:
    import litellm

    litellm.drop_params = True
    # Also suppress verbose litellm logging unless we're at DEBUG level
    litellm.set_verbose = False
except ImportError:
    pass  # litellm not installed — will fail later when actually used

# Default environment variable names per provider — used when env_var_name
# is empty but auth_method is "env_var".
_DEFAULT_ENV_VARS: dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "groq": "GROQ_API_KEY",
    "together_ai": "TOGETHERAI_API_KEY",
    "azure": "AZURE_API_KEY",
    "cohere": "COHERE_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "huggingface": "HUGGINGFACE_API_KEY",
    "vertex_ai": "VERTEX_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "perplexity": "PERPLEXITY_API_KEY",
    "xai": "XAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}

# Default API base URLs per provider (when not overridden by the user)
_DEFAULT_API_BASES: dict[str, str] = {
    "ollama": "http://localhost:11434",
    "openai": "",  # litellm uses the default endpoint
    "anthropic": "",
    "groq": "",
    "together_ai": "",
}

# Models that do NOT support the temperature parameter.
# These are reasoning/thinking models where temperature is fixed at 1.
# When selected, the settings dialog will disable the temperature control
# and litellm will drop the parameter anyway via drop_params.
_MODELS_NO_TEMPERATURE: set[str] = {
    # Anthropic — thinking models (adaptive thinking, temperature=1 only)
    "claude-opus-4-8",
    "claude-opus-4-7",
    "claude-fable-5",
    # OpenAI — o-series reasoning models (no temperature)
    "o3",
    "o3-mini",
    "o3-pro",
    "o1",
    "o1-mini",
    "o1-pro",
    # DeepSeek — reasoner (thinking mode)
    "deepseek-reasoner",
}


# Retry policy for transient LLM failures (network, timeout, rate limit).
_MAX_ATTEMPTS = 3
_RETRY_BASE_DELAY = 2.0  # seconds, doubled at each attempt


def _is_transient_error(exc: Exception) -> bool:
    """True for errors worth retrying — never auth/quota/bad-request."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    try:
        import litellm

        return isinstance(exc, (
            litellm.exceptions.Timeout,
            litellm.exceptions.APIConnectionError,
            litellm.exceptions.RateLimitError,
            litellm.exceptions.InternalServerError,
            litellm.exceptions.ServiceUnavailableError,
        ))
    except (ImportError, AttributeError):
        return False


def supports_temperature(provider: str, model: str) -> bool:
    """Check whether a model supports the temperature parameter.

    Returns False for reasoning/thinking models that fix temperature at 1.
    """
    # Strip any provider prefix from the model name
    bare_model = model.split("/")[-1] if "/" in model else model
    return bare_model not in _MODELS_NO_TEMPERATURE


def resolve_api_key(config: LLMConfig) -> str:
    """Resolve the API key based on the configured auth method.

    This is the single entry point for key resolution — called by the
    factory and the settings dialog health check.

    Returns an empty string if no key is available (e.g. Ollama with
    auth_method="none").
    """
    if config.auth_method == "none":
        return ""

    if config.auth_method == "api_key":
        # Try keyring first, then fall back to the transient config value
        key = get_api_key(config.provider)
        if key:
            return key
        # The key might still be in the transient field (not yet saved to keyring)
        return config.api_key

    if config.auth_method == "env_var":
        env_var = config.env_var_name or _DEFAULT_ENV_VARS.get(config.provider, "")
        if not env_var:
            logger.warning("No env var name configured for provider '%s'", config.provider)
            return ""
        key = os.environ.get(env_var, "")
        if not key:
            logger.warning("Environment variable '%s' is not set or empty", env_var)
        return key

    logger.warning("Unknown auth_method '%s' — treating as no auth", config.auth_method)
    return ""


class LiteLLMProvider(LLMProvider):
    """LLM provider backed by ``litellm`` — supports Ollama + external APIs.

    The provider is determined by ``LLMConfig.provider``:
    - "ollama" → local model via Ollama API base.
    - "openai", "anthropic", etc. → external API with resolved key.
    """

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self._model = self._build_model_string()
        # Resolve the API key once at construction time
        self._api_key = resolve_api_key(config)
        # Check if this model supports temperature
        self._supports_temp = supports_temperature(config.provider, config.model)

    def _build_model_string(self) -> str:
        """Build the litellm model identifier from provider + model name.

        litellm uses prefixes like "ollama/", "openai/", "anthropic/".
        """
        provider = self.config.provider
        model = self.config.model

        # If the model already has a provider prefix, use as-is
        if "/" in model:
            return model

        return f"{provider}/{model}"

    def _build_kwargs(self, messages: list[dict], **extra) -> dict:
        """Build the kwargs dict for a litellm.completion call.

        Centralizes auth and API base injection so both ``analyze`` and
        ``health_check`` share the same logic. Drops temperature for
        models that don't support it (even though drop_params=True
        handles this at the litellm level, we also skip it here for
        cleaner logging).
        """
        kwargs = {
            "model": self._model,
            "messages": messages,
            "max_tokens": self.config.max_tokens,
            "timeout": self.config.timeout,
            **extra,
        }

        # Only include temperature if the model supports it
        if self._supports_temp:
            kwargs["temperature"] = self.config.temperature

        # Inject API base if configured
        if self.config.api_base:
            kwargs["api_base"] = self.config.api_base

        # Inject API key if resolved
        if self._api_key:
            kwargs["api_key"] = self._api_key

        temp_display = self.config.temperature if self._supports_temp else "N/A (unsupported)"
        logger.debug(
            "LLM call: model=%s, temperature=%s, max_tokens=%s, timeout=%ss",
            self._model,
            temp_display,
            kwargs.get("max_tokens"),
            kwargs.get("timeout"),
        )

        return kwargs

    def analyze(self, prompt: str) -> LLMResponse:
        """Send the prompt to the LLM and return a structured response.

        Transient failures (timeout, network, rate limit) are retried up to
        ``_MAX_ATTEMPTS`` times with exponential backoff; other errors
        (auth, bad request) are raised immediately.
        """
        import litellm

        kwargs = self._build_kwargs(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ]
        )
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                response = litellm.completion(**kwargs)
                break
            except Exception as exc:
                if attempt >= _MAX_ATTEMPTS or not _is_transient_error(exc):
                    raise
                delay = _RETRY_BASE_DELAY * (2 ** (attempt - 1))
                logger.warning(
                    "LLM call failed (attempt %d/%d): %s — retrying in %.0fs",
                    attempt, _MAX_ATTEMPTS, exc, delay,
                )
                time.sleep(delay)
        raw_text = response.choices[0].message.content

        # Parse structured JSON from the response.
        # parse_llm_response returns {"raw": ...} alone when no JSON could
        # be extracted — surface that as parsed_ok=False instead of a
        # silently empty response.
        parsed = parse_llm_response(raw_text)
        parsed_ok = list(parsed.keys()) != ["raw"]

        severity = None
        if "severity" in parsed:
            try:
                severity = Severity(parsed["severity"])
            except ValueError:
                pass

        verdict = None
        if "verdict" in parsed:
            try:
                verdict = Verdict(parsed["verdict"])
            except ValueError:
                pass

        return LLMResponse(
            reasoning=parsed.get("reasoning", ""),
            severity=severity,
            verdict=verdict,
            summary=parsed.get("summary", ""),
            recommendations=parsed.get("recommendations", []),
            manual_checks=parsed.get("manual_checks", []),
            suggested_tests=parsed.get("suggested_tests", []),
            affected_locations=parsed.get("affected_locations", []),
            raw=raw_text,
            parsed_ok=parsed_ok,
        )

    def chat(self, prompt: str) -> str:
        """Single-turn free-form chat used by the chat dialog."""
        import litellm

        kwargs = self._build_kwargs([{"role": "user", "content": prompt}])
        response = litellm.completion(**kwargs)
        return response.choices[0].message.content

    def health_check(self) -> bool:
        """Verify the provider is reachable with a minimal completion call."""
        try:
            import litellm

            kwargs = self._build_kwargs(
                [{"role": "user", "content": "ping"}],
                max_tokens=1,
                timeout=10,
            )
            litellm.completion(**kwargs)
            return True
        except Exception as exc:
            logger.warning("LLM health check failed: %s", exc)
            return False


def create_provider(config: LLMConfig) -> LLMProvider:
    """Factory: create an LLM provider from a LLMConfig.

    If the config has a transient ``api_key`` (e.g. just typed by the user
    in the settings dialog), it is persisted to keyring before creating
    the provider, so subsequent calls don't need the transient value.
    """
    # Persist any transient API key to keyring
    if config.auth_method == "api_key" and config.api_key:
        store_api_key(config.provider, config.api_key)

    return LiteLLMProvider(config)
