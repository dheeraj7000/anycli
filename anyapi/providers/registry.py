"""Provider registry — maps names to provider classes."""
from typing import Type

from anyapi.providers.base import ChatProvider


def _lazy_providers() -> dict[str, Type[ChatProvider]]:
    """Import providers lazily to avoid circular imports."""
    from anyapi.providers.deepseek import DeepSeekProvider
    from anyapi.providers.chatgpt import ChatGPTProvider
    from anyapi.providers.gemini import GeminiProvider
    from anyapi.providers.duckduckgo import DuckDuckGoProvider
    from anyapi.providers.huggingchat import HuggingChatProvider
    from anyapi.providers.copilot import CopilotProvider
    from anyapi.providers.qwen import QwenProvider
    from anyapi.providers.perplexity import PerplexityProvider
    from anyapi.providers.you import YouProvider

    return {
        "deepseek": DeepSeekProvider,
        "chatgpt": ChatGPTProvider,
        "gemini": GeminiProvider,
        "duckduckgo": DuckDuckGoProvider,
        "ddg": DuckDuckGoProvider,  # alias
        "huggingchat": HuggingChatProvider,
        "hf": HuggingChatProvider,  # alias
        "copilot": CopilotProvider,
        "qwen": QwenProvider,
        "perplexity": PerplexityProvider,
        "you": YouProvider,
    }


# Cached after first access
_PROVIDERS: dict[str, Type[ChatProvider]] | None = None


def get_providers() -> dict[str, Type[ChatProvider]]:
    global _PROVIDERS
    if _PROVIDERS is None:
        _PROVIDERS = _lazy_providers()
    return _PROVIDERS


def get_provider_class(name: str) -> Type[ChatProvider]:
    """Get a provider class by name. Raises KeyError if not found."""
    providers = get_providers()
    key = name.lower().strip()
    if key not in providers:
        available = sorted(set(providers.keys()) - {"ddg", "hf"})  # Hide aliases in error
        raise KeyError(
            f"Unknown provider: {name!r}. Available: {', '.join(available)}"
        )
    return providers[key]


# Public list of canonical provider names (no aliases)
PROVIDERS = [
    "deepseek",
    "chatgpt",
    "gemini",
    "duckduckgo",
    "huggingchat",
    "copilot",
    "qwen",
    "perplexity",
    "you",
]
