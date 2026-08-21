"""Provider registry for looking up video providers."""

from app.providers.base import VideoProvider
from app.services.provider_metrics import ProviderMetricsProxy

# Registry of all available providers
_providers: dict[str, VideoProvider] = {}


def register_provider(provider: VideoProvider) -> None:
    """Register a provider in the registry."""
    _providers[provider.id] = provider


def get_provider(provider_id: str) -> VideoProvider | None:
    """
    Get a provider by ID, wrapped for per-provider health metrics (#787).

    Every caller goes through this one function (the video handler's only
    call site), so wrapping here — rather than at each provider
    implementation — times and counts submit_job/check_status/download_video
    uniformly with no per-provider instrumentation to keep in sync.

    Args:
        provider_id: Provider ID (e.g., 'sora', 'veo3')

    Returns:
        A metrics-wrapped VideoProvider instance, or None if not found
    """
    provider = _providers.get(provider_id)
    if provider is None:
        return None
    return ProviderMetricsProxy(provider)


def get_all_providers() -> dict[str, VideoProvider]:
    """Get all registered providers."""
    return _providers.copy()


def list_provider_ids() -> list[str]:
    """Get list of all registered provider IDs."""
    return list(_providers.keys())
