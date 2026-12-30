"""Video generation providers."""

from app.providers.base import VideoProvider
from app.providers.registry import get_provider, register_provider, list_provider_ids
from app.providers.sora import sora_provider
from app.providers.veo3 import veo3_provider
from app.providers.xai_video import xai_video_provider
from app.providers.wan_video import wan_i2v_provider, wan22_i2v_provider
from app.providers.modelslab_video import grok_i2v_provider
from app.providers.seedance import seedance_provider
from app.providers.happywan import HappyWanProvider

# Register all providers
# Note: wan_i2v_provider (WAN 2.1) is kept for backward compatibility with existing jobs
# but is not registered here so it does not appear as an available option
register_provider(sora_provider)
register_provider(veo3_provider)
register_provider(xai_video_provider)
register_provider(wan22_i2v_provider)
register_provider(grok_i2v_provider)
register_provider(seedance_provider)

__all__ = [
    "VideoProvider",
    "get_provider",
    "register_provider",
    "list_provider_ids",
    "sora_provider",
    "veo3_provider",
    "xai_video_provider",
    "wan_i2v_provider",
    "wan22_i2v_provider",
    "grok_i2v_provider",
    "seedance_provider",
    "HappyWanProvider",  # RC3 only: not registered, so the older video screens do not offer it
]
