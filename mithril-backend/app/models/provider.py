"""Provider request/response models."""

from typing import Literal

from pydantic import BaseModel


AspectRatio = Literal["16:9", "9:16"]


class PollingConfig(BaseModel):
    """Polling configuration for status checks."""

    interval_ms: int
    max_attempts: int


class ProviderConstraints(BaseModel):
    """Provider-specific constraints and configuration."""

    durations: list[int]
    sizes: dict[str, str]  # AspectRatio -> "1280x720"
    polling: PollingConfig
    supports_image_to_video: bool = True


class VideoSubmitRequest(BaseModel):
    """Request to submit a video generation job."""

    prompt: str
    image_base64: str | None = None
    image_url: str | None = None  # Alternative to base64
    image_end_url: str | None = None  # Optional end frame
    reference_image_urls: list[str] = []  # Extra reference images (Seedance accepts several)
    duration: int
    aspect_ratio: AspectRatio
    reference_video_url: str | None = None  # Reference video for style transfer
    reference_audio_url: str | None = None  # Reference audio for audio-guided generation
    generate_audio: bool = False  # Whether to generate audio in the output
    # Explicit opt-in to putting reference_audio_url in the provider payload as a
    # reference_audio content item (#799). Deliberately separate from
    # reference_audio_url being set: restyle jobs populate that field with the
    # source clip's audio and must keep their existing behaviour, where the URL is
    # carried but never sent. Only the re-voice path sets this.
    send_reference_audio: bool = False
    # #1041 D5: one reference_audio item per speaker, in order. Beside the single URL, which
    # trailer/restyle keep; when set (and send_reference_audio) it is sent instead of that URL.
    reference_audio_urls: list[str] = []
    model_override: str | None = None  # Override the default provider model
    # Send `duration` as given when it is a whole second the model accepts (Seedance 2.0: 4-15),
    # instead of snapping it to the provider grid. RC3 sets it: its plan already chose the length.
    exact_duration: bool = False
    # Seedance 2.0 first-frame mode: `image_url` is sent as the clip's first frame (and
    # `image_end_url`, if set, as its last frame) instead of as reference images. The provider's
    # first-frame and multi-reference modes cannot be mixed, so a bound request must carry no
    # reference images, video or audio (ModelArk API reference, read 2026-11-13).
    bind_frames: bool = False
    # Ask Seedance 2.0 to return the clip's last frame (`content.last_frame_url`, valid 24 h).
    return_last_frame: bool = False


class VideoSubmitResult(BaseModel):
    """Result of submitting a video generation job."""

    job_id: str
    status: Literal["pending"] = "pending"


class VideoStatusResult(BaseModel):
    """Result of checking video generation status."""

    job_id: str
    status: Literal["pending", "running", "completed", "failed"]
    video_url: str | None = None
    s3_file_name: str | None = None
    error: str | None = None
    total_tokens: int | None = None  # Populated by token-priced providers (e.g. Seedance)
    # Seedance 2.0 with return_last_frame: the last frame's image URL (expires after 24 h).
    last_frame_url: str | None = None
