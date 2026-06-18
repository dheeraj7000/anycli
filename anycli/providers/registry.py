"""Provider registry — maps names to provider classes."""
from typing import Type

from anycli.providers.base import ChatProvider


def _lazy_providers() -> dict[str, Type[ChatProvider]]:
    """Import providers lazily to avoid circular imports."""
    from anycli.providers.deepseek import DeepSeekProvider
    from anycli.providers.chatgpt import ChatGPTProvider
    from anycli.providers.gemini import GeminiProvider
    from anycli.providers.duckduckgo import DuckDuckGoProvider
    from anycli.providers.huggingchat import HuggingChatProvider
    from anycli.providers.copilot import CopilotProvider
    from anycli.providers.qwen import QwenProvider
    from anycli.providers.perplexity import PerplexityProvider
    from anycli.providers.you import YouProvider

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
