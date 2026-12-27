"""Abstract base class for image providers."""

from abc import ABC, abstractmethod
from typing import Literal

from pydantic import BaseModel, Field


class ImageProviderConstraints(BaseModel):
    """Constraints for an image generation provider."""

    aspect_ratios: list[Literal["16:9", "9:16", "1:1"]] = ["16:9", "9:16", "1:1"]
    max_reference_images: int = 10
    supports_reference_images: bool = True


class ImageGenerateRequest(BaseModel):
    """Request model for image generation."""

    prompt: str
    style_prompt: str | None = None
    anchor_images: list[bytes] = []       # Style anchors — define target visual style (Gemini: labeled separately)
    identity_anchor_images: list[bytes] = []  # Canonical appearance of THIS character (Gemini only)
    reference_images: list[bytes] = []    # Prop-specific references — define the subject
    reference_labels: list[str] = []      # Optional: what each reference image shows (same order); Gemini names them to the model
    # Role of each reference image (same order; see app/models/reference_roles.py), or empty. Used only
    # when IMAGE_REFERENCE_ROLES_ENABLED is on. (Gemini only)
    reference_roles: list[str] = []
    # Name the references by role even with IMAGE_REFERENCE_ROLES_ENABLED off: RC3 keyframes under
    # RC3_KEYFRAME_CONSISTENCY_ENABLED (intent rc3-keyframes-drift-from-their-sheets). (Gemini only)
    reference_roles_always: bool = False
    # The longest reference label sent (None: ``MAX_LABEL_CHARS``). RC3's render contract composes its own labels (what a
    # picture shows and what must not be copied from it) and sets a longer one; a user's label keeps the short limit.
    # Not part of the request's record (``model_dump``): only how long a label may be when it is sent.
    reference_label_limit: int | None = Field(default=None, exclude=True)
    # Introduce the references without their numbers: with five pictures of one place, the numbers were drawn into the
    # frame beside the things they show (S04_SH02 of the 2026-12-19 paid test). Not part of the request's record.
    reference_unnumbered: bool = Field(default=False, exclude=True)
    # Send the references right after the prompt, with no header and no line of their own: the prompt already says what
    # each picture is and what to take from it. An RC3 place (#1161) is drawn this way, as the page route drew it; the
    # usual header ("reproduce the subject faithfully", "named references") would contradict its home line. Not part
    # of the request's record.
    reference_bare: bool = Field(default=False, exclude=True)
    negative_reference_images: list[bytes] = []  # Previous failed outputs (Gemini only)
    layout_page_image: bytes | None = None  # Blank page to compose on — suppresses drawn grids (Gemini only)
    # A finished image to EDIT rather than take inspiration from. Sent unlabelled: the
    # reference_images path prefixes a caption that reframes the image as a style/subject
    # reference, which is the wrong instruction for an edit pass. (Gemini only)
    edit_image: bytes | None = None
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = "16:9"
    # Audit P2.2 (VIS-24): False never fell back to another model. Image-model audit IM-3 removed the fallback,
    # so nothing reads this any more; it stays so existing callers remain valid.
    allow_fallback: bool = True
    # RC4 E2-6 V-8: the model for this one request (Gemini only). None keeps the provider's own model, so every
    # existing caller is unchanged.
    model: str | None = None
    # True when the subject is a character. Characters take identity from the prompt text,
    # so their reference images are pose/proportion scaffolds, not subjects to reproduce.
    subject_is_character: bool = False
    stage: str = "image_generation"  # Used for structured AI call logging
    # The version the AI call log records when ``prompt`` is a registered template of its own; None keeps
    # the image wrapper's. (Gemini only)
    prompt_version: str | None = None


class ImageProvider(ABC):
    """
    Abstract base class for image generation providers.

    Image generation is typically synchronous (unlike video),
    so there's no need for polling methods.
    """

    @property
    @abstractmethod
    def id(self) -> str:
        """Provider ID (e.g., 'gemini')."""
        ...

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable provider name."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Provider description."""
        ...

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Model name/version."""
        ...

    @abstractmethod
    def get_constraints(self) -> ImageProviderConstraints:
        """Get provider constraints."""
        ...

    def validate_request(self, request: ImageGenerateRequest) -> str | None:
        """
        Validate an image generation request.

        Returns:
            None if valid, or an error message string if invalid.
        """
        constraints = self.get_constraints()

        if not request.prompt and not request.reference_images:
            return "Prompt or reference images are required"

        if request.aspect_ratio not in constraints.aspect_ratios:
            return f"Invalid aspect ratio: {request.aspect_ratio}"

        if len(request.reference_images) > constraints.max_reference_images:
            return f"Too many reference images (max {constraints.max_reference_images})"

        if request.reference_images and not constraints.supports_reference_images:
            return "Reference images are not supported by this provider"

        return None

    @abstractmethod
    async def generate_image(
        self,
        request: ImageGenerateRequest,
        api_key: str,
    ) -> bytes:
        """
        Generate an image.

        Args:
            request: Image generation request
            api_key: Provider API key

        Returns:
            Image bytes (PNG or JPEG)
        """
        ...
