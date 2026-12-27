"""Gemini image generation provider using google-genai SDK."""

import asyncio
import logging
import re
import time
from contextvars import ContextVar
from typing import Any

from google import genai
from google.genai import types

from app.config import get_settings
from app.core.errors import ContentPolicyBlockedError
from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
from app.models.reference_roles import MAX_COMPOSED_LABEL_CHARS, MAX_LABEL_CHARS, sanitize_label
from app.core.rate_limiter import distributed_rate_limit
from app.prompts.image import ACTIVE_IMAGE_PROMPT, ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT
from app.providers.image.base import (
    ImageGenerateRequest,
    ImageProvider,
    ImageProviderConstraints,
)
from app.providers.llm.base import now_iso
from app.services.gemini import log_ai_call

logger = logging.getLogger(__name__)

# Which model drew the last image in this task (intent rc3-qa-evidence-can-mislead). Since image-model audit IM-3
# there is no fallback model, so it is always the model the request asked for. Read by callers that record
# evidence; a context variable, so concurrent requests never see each other's value.
IMAGE_MODEL_USED: ContextVar[str | None] = ContextVar("image_model_used", default=None)
# Audit P2.2 (VIS-24): the last image call's model and token usage, for its real cost.
IMAGE_USAGE: ContextVar[dict | None] = ContextVar("image_usage", default=None)

# Candidate finish_reason values that mean the model refused to produce (or was
# forbidden from returning) the image on safety grounds, as opposed to a genuine
# empty/errored response. See google.genai.types.FinishReason. Blocking on these is
# deterministic — the same prompt will be refused again — so callers must treat this
# as non-retryable rather than the generic "no image returned" fallback.
_SAFETY_FINISH_REASONS = {
    "IMAGE_SAFETY",
    "IMAGE_PROHIBITED_CONTENT",
    "PROHIBITED_CONTENT",
    "SPII",
}

# Limit concurrent Gemini API calls per worker to avoid rate-limit errors
_GEMINI_SEMAPHORE = asyncio.Semaphore(5)

# Gemini image constraints
GEMINI_IMAGE_CONSTRAINTS = ImageProviderConstraints(
    aspect_ratios=["16:9", "9:16", "1:1"],
    max_reference_images=10,
    supports_reference_images=True,
)


def named_references(request) -> bool:
    """True when every reference image has a label (labels are all-or-nothing, same order as the images)."""
    labels = getattr(request, "reference_labels", None) or []
    return len(labels) == len(request.reference_images) and any(label.strip() for label in labels)


def role_references(request) -> bool:
    """True when this request should name its references by role (#967).

    Needs the gate, a role for every image, and a non-character subject: character sheets
    (`subject_is_character`) keep their own pose-scaffold wording.
    """
    roles = getattr(request, "reference_roles", None) or []
    return (
        (get_settings().image_reference_roles_enabled or bool(getattr(request, "reference_roles_always", False)))
        and not request.subject_is_character
        and len(roles) == len(request.reference_images) > 0
    )


def reference_intro(index: int, label: str) -> str:
    """The line that names one reference image to the model."""
    text = label.strip() or "reference"
    return f"Reference image {index + 1} — {text}:"


def without_number(intro: str) -> str:
    """A reference's line without its number ("Reference 5 — how the door looks:" -> "Reference — how the door looks:")."""
    return re.sub(r"^(Reference(?: image)?) \d+ — ", r"\1 — ", intro)


def _handle_common_errors(error: Exception) -> None:
    """Handle common API errors and re-raise with clearer messages."""
    error_msg = str(error)

    if "INVALID_ARGUMENT" in error_msg:
        raise ValueError("The API rejected the request. Check prompt or image format.")
    if "Internal error" in error_msg or "500" in error_msg:
        raise RuntimeError("Google AI Service Internal Error. Please try again later.")
    if "rate limit" in error_msg.lower() or "429" in error_msg:
        raise RuntimeError("Rate limit exceeded. Please try again later.")
    if "quota" in error_msg.lower() or "402" in error_msg:
        raise RuntimeError("Quota exceeded. Please check your API usage.")

    raise RuntimeError(f"Generation failed: {error_msg}")


def build_parts(request: Any, full_prompt: str, part: Any, log: Any = logger) -> list[Any]:
    """The parts of one Gemini image request, in the order sent (``part`` is ``types.Part``, or a text-only stand-in
    for ``sent_text``). The only place the request's parts are assembled."""
    # Build parts array
    parts: list[Any] = []

    # Add text prompt
    parts.append(part.from_text(text=full_prompt))
    log.debug(f"[GEMINI-IMAGE] Added text prompt part")

    # Edit source — the image being modified in place. Deliberately unlabelled and placed
    # immediately after the instruction: any caption here competes with the edit prompt.
    if request.edit_image:
        log.info(f"[GEMINI-IMAGE] Adding edit source ({len(request.edit_image)} bytes)")
        parts.append(part.from_bytes(
            data=request.edit_image, mime_type=_detect_mime_type(request.edit_image)))

    # Layout page — a blank white page the model composes onto. Measured on character design
    # sheets (80 runs, .probe/): panels separated by whitespace alone rose from 35% to 70% of
    # runs, while every prompt-level rewording was statistically noise. The page carries no
    # slots or labels on purpose — a labelled variant suppressed grids no better and made the
    # model print every panel's label twice (1/20 -> 15/20).
    #
    # The label below is worded for a slotted template rather than a blank page. It reads odd,
    # but it is verbatim what the winning arm sent; rewording it is an untested change.
    if request.layout_page_image:
        log.info(f"[GEMINI-IMAGE] Adding layout page ({len(request.layout_page_image)} bytes)")
        parts.append(part.from_text(
            text="LAYOUT TEMPLATE — this image defines panel placement ONLY. Reproduce this exact "
                 "arrangement on one continuous white page. It contains no character; do not copy its "
                 "text verbatim."
        ))
        parts.append(part.from_bytes(data=request.layout_page_image, mime_type="image/png"))

    # Add style anchor images — define the target visual style. Style anchors are
    # finished project artwork and usually contain characters, so the style-only
    # scope has to be stated: without it the model is free to lift the anchor
    # character's face, hair, and outfit into the sheet.
    if request.anchor_images:
        log.info(f"[GEMINI-IMAGE] Adding {len(request.anchor_images)} style anchor(s)")
        parts.append(part.from_text(
            text="STYLE ANCHORS — these images define the target visual style ONLY. "
                 "Match their line weight, coloring method, shading treatment, and color palette. "
                 "Never take the face shape, hairstyle, hair color, eye color, outfit, or body "
                 "proportions of any character shown in them. Drawing a character copied from a "
                 "style anchor is a failure:"
        ))
        for i, img_bytes in enumerate(request.anchor_images):
            mime_type = _detect_mime_type(img_bytes)
            parts.append(part.from_bytes(data=img_bytes, mime_type=mime_type))
            log.info(f"[GEMINI-IMAGE] ✓ Added style anchor {i+1}/{len(request.anchor_images)}: {mime_type}, {len(img_bytes)} bytes")

    # Add identity anchor images — the canonical appearance of THIS character (its
    # previously generated master sheet, or for a variant its base character's sheet).
    # Separate from prop references because the instruction is different in kind:
    # prop references are reproduced as a subject, an identity anchor defines who the
    # character IS while the prompt text still governs the sheet's layout.
    if request.identity_anchor_images:
        log.info(f"[GEMINI-IMAGE] Adding {len(request.identity_anchor_images)} identity anchor(s)")
        parts.append(part.from_text(
            text="IDENTITY ANCHOR — this is the character's canonical appearance. Use it as the "
                 "PRIMARY reference for facial features, hair style, and hair color. It does not "
                 "define the page layout, and the style-only rule above still applies to the "
                 "STYLE ANCHORS:"
        ))
        for i, img_bytes in enumerate(request.identity_anchor_images):
            mime_type = _detect_mime_type(img_bytes)
            parts.append(part.from_bytes(data=img_bytes, mime_type=mime_type))
            log.info(f"[GEMINI-IMAGE] ✓ Added identity anchor {i+1}/{len(request.identity_anchor_images)}: {mime_type}, {len(img_bytes)} bytes")

    # Add negative reference images (previous failed style attempts) — labeled so the
    # model understands these show what NOT to produce
    if request.negative_reference_images:
        log.info(f"[GEMINI-IMAGE] Adding {len(request.negative_reference_images)} negative reference(s) (failed style attempts)")
        parts.append(part.from_text(
            text="PREVIOUS FAILED ATTEMPT(S) — the style of these images is WRONG. "
                 "Do NOT reproduce their visual style, line weight, shading, or color treatment:"
        ))
        for i, img_bytes in enumerate(request.negative_reference_images):
            mime_type = _detect_mime_type(img_bytes)
            parts.append(part.from_bytes(data=img_bytes, mime_type=mime_type))
            log.info(f"[GEMINI-IMAGE] ✓ Added negative reference {i+1}: {mime_type}, {len(img_bytes)} bytes")

    # Add prop-specific reference images — define the subject (shape, design, form).
    # Not for characters: a character's references are mannequin/pose templates and
    # user scaffolds, and "reproduce the subject faithfully" contradicts the prompt's
    # identity-from-text rule — several characters sharing one mannequin came out as
    # look-alikes.
    has_reference_images = len(request.reference_images) > 0
    if has_reference_images and getattr(request, "reference_bare", False):
        # #1161: the prompt says what the pictures are; they follow it with nothing in between.
        log.info(f"[GEMINI-IMAGE] Adding {len(request.reference_images)} bare reference(s)")
        for img_bytes in request.reference_images:
            parts.append(part.from_bytes(data=img_bytes, mime_type=_detect_mime_type(img_bytes)))
    elif has_reference_images:
        log.info(f"[GEMINI-IMAGE] Adding {len(request.reference_images)} prop reference(s)")
        use_roles = role_references(request)
        if use_roles:
            ref_label = ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.render(part="header")
        elif request.subject_is_character:
            ref_label = (
                "POSE REFERENCE IMAGES — these are generic pose and proportion scaffolds. "
                "Use them for posing and framing only. Do not copy their face, hairstyle, "
                "hair color, eye color, or clothing — the character's identity comes from "
                "the description in the prompt:"
            )
        elif named_references(request):
            ref_label = (
                "NAMED REFERENCE IMAGES — each image below is introduced by a line saying what it shows "
                "(a character, an item, a background or a previous frame). Draw every named character and "
                "item exactly as its reference image shows it: same face, hair, outfit, colors and proportions. "
                "Use background references for the setting. Apply the style from the STYLE ANCHORS above:"
            )
        else:
            ref_label = (
                "PROP REFERENCE IMAGES — these define the subject (shape, design, and form of the prop). "
                "Reproduce the subject faithfully while applying the style from the STYLE ANCHORS above:"
            )
        parts.append(part.from_text(text=ref_label))
        for i, img_bytes in enumerate(request.reference_images):
            mime_type = _detect_mime_type(img_bytes)
            if use_roles:
                # labels the render contract composed may be longer (``reference_label_limit``), never a user's
                limit = min(int(getattr(request, "reference_label_limit", None) or MAX_LABEL_CHARS),
                            MAX_COMPOSED_LABEL_CHARS)
                label = sanitize_label(request.reference_labels[i], limit) if i < len(request.reference_labels) else ""
                intro = ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.render(
                    part="intro", index=i, label=label, role=request.reference_roles[i])
                parts.append(part.from_text(
                    text=without_number(intro) if getattr(request, "reference_unnumbered", False) else intro))
            elif named_references(request) and not request.subject_is_character:
                parts.append(part.from_text(text=reference_intro(i, request.reference_labels[i])))
            parts.append(part.from_bytes(data=img_bytes, mime_type=mime_type))
            log.info(f"[GEMINI-IMAGE] ✓ Added prop reference {i+1}/{len(request.reference_images)}: {mime_type}, {len(img_bytes)} bytes")
        if use_roles:
            parts.append(part.from_text(text=ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.render(part="closing")))

    log.info(
        f"[GEMINI-IMAGE] Total parts built: {len(parts)} "
        f"(1 text + {len(request.anchor_images)} anchors + {len(request.identity_anchor_images)} identity "
        f"+ {len(request.negative_reference_images)} negative + {len(request.reference_images)} prop refs)"
    )
    return parts


SENT_TEXT_SEPARATOR = "\x1e"  # ASCII record separator: between two text parts, never inside a prompt


class _TextPart:
    """A text-only stand-in for ``types.Part``: images become ``None``."""

    @staticmethod
    def from_text(text: str) -> str:
        return text

    @staticmethod
    def from_bytes(data: bytes, mime_type: str) -> None:
        return None


_SILENT = logging.getLogger(__name__ + ".sent_text")
_SILENT.disabled = True


def reference_header(request: Any) -> str | None:
    """Which header ``build_parts`` puts before the reference images: ``roles`` (#967 legend), ``pose``, ``named``,
    ``prop``, or None without reference images. For the request record (review M-1); ``sent_text`` holds the words."""
    if not request.reference_images:
        return None
    if role_references(request):
        return "roles"
    if request.subject_is_character:
        return "pose"
    return "named" if named_references(request) else "prop"


def text_templates(request: Any) -> dict[str, Any]:
    """The provider-side templates that shaped this request's text, by ID and version (review M-1)."""
    return {
        "imagePrompt": f"{ACTIVE_IMAGE_PROMPT.id}:{ACTIVE_IMAGE_PROMPT.version}",
        "referenceRoles": f"{ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.id}:{ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.version}",
        "referenceHeader": reference_header(request),
        "styled": bool(request.style_prompt),
    }


def sent_text(request: Any) -> str:
    """Every text part Gemini receives for ``request``, in order, joined by ``SENT_TEXT_SEPARATOR``: the rendered image
    prompt (prompt and style prompt), and every header, label and closing line ``build_parts`` adds between the images.
    Stream C C-04 (review M-1): the request record's digest is taken over this text, so a change in the style prompt,
    the reference header or a label is a different request."""
    full_prompt = ACTIVE_IMAGE_PROMPT.render(prompt=request.prompt, style_prompt=request.style_prompt)
    return SENT_TEXT_SEPARATOR.join(t for t in build_parts(request, full_prompt, _TextPart, _SILENT) if t is not None)




class GeminiImageProvider(ImageProvider):
    """Google Gemini image generation provider."""

    @property
    def id(self) -> str:
        return "gemini"

    @property
    def name(self) -> str:
        return "Gemini Image"

    @property
    def description(self) -> str:
        return "Google's Gemini image generation model with reference image support"

    @property
    def model_name(self) -> str:
        # Image-model audit IM-1: the stable Pro image model (Google lists the preview as shut down).
        return GEMINI_IMAGE_PRO_MODEL

    def get_constraints(self) -> ImageProviderConstraints:
        return GEMINI_IMAGE_CONSTRAINTS

    async def generate_image(
        self,
        request: ImageGenerateRequest,
        api_key: str,
    ) -> bytes:
        """
        Generate an image using Gemini API.

        Model: ``request.model``, else ``GEMINI_IMAGE_PRO_MODEL`` (supports reference images). There is no
        fallback model (image-model audit IM-3): Imagen is shut down, so every error is raised.

        Args:
            request: Image generation request
            api_key: Gemini API key

        Returns:
            Image bytes (PNG)
        """
        IMAGE_MODEL_USED.set(None)
        IMAGE_USAGE.set(None)
        validation_error = self.validate_request(request)
        if validation_error:
            raise ValueError(validation_error)

        # Build the full prompt
        full_prompt = ACTIVE_IMAGE_PROMPT.render(
            prompt=request.prompt,
            style_prompt=request.style_prompt,
        )

        logger.info(f"[GEMINI-IMAGE] ========== Generating image ==========")
        logger.info(f"[GEMINI-IMAGE] Full prompt ({len(full_prompt)} chars): {full_prompt[:200]}...")
        logger.info(f"[GEMINI-IMAGE] Aspect ratio: {request.aspect_ratio}")
        logger.info(f"[GEMINI-IMAGE] Reference images: {len(request.reference_images)}")

        # Initialize the SDK client
        # RC4 E2-6 V-8: a request may name its model; None keeps this provider's own
        # (every existing caller).
        model_name = request.model or self.model_name

        logger.debug(f"[GEMINI-IMAGE] Initializing Gemini client with API key")
        client = genai.Client(api_key=api_key)
        logger.debug(f"[GEMINI-IMAGE] Client initialized")

        # Build parts array (``build_parts``: also what ``sent_text`` reads, so the request record digests exactly this)
        parts = build_parts(request, full_prompt, types.Part)

        response = None
        started_at = now_iso()
        try:
            # The only attempt: request.model, else the provider's Pro image model
            # This model supports both text-to-image and image-to-image (editing)
            logger.info(f"[GEMINI-IMAGE] Calling Gemini API with model: {model_name}")
            logger.debug(f"[GEMINI-IMAGE] Config: response_modalities=['IMAGE'], aspect_ratio={request.aspect_ratio}")

            def _generate():
                return client.models.generate_content(
                    model=model_name,
                    contents=types.Content(
                        role="user",
                        parts=parts,
                    ),
                    config=types.GenerateContentConfig(
                        response_modalities=["IMAGE"],
                        image_config=types.ImageConfig(
                            aspect_ratio=request.aspect_ratio,
                        ),
                    ),
                )

            logger.debug(f"[GEMINI-IMAGE] Executing API call...")
            _t_start = time.monotonic()
            # Global cross-worker/cross-project throttle (Redis-backed). The local
            # _GEMINI_SEMAPHORE only bounds one process; distributed_rate_limit
            # bounds aggregate in-flight calls to the shared Gemini quota.
            async with distributed_rate_limit("gemini"), _GEMINI_SEMAPHORE:
                response = await asyncio.to_thread(_generate)
            _latency_ms = (time.monotonic() - _t_start) * 1000
            logger.info(f"[GEMINI-IMAGE] ✓ API call completed")

            # Extract image from response
            logger.debug(f"[GEMINI-IMAGE] Parsing response, candidates: {len(response.candidates) if response.candidates else 0}")
            if response.candidates:
                candidate = response.candidates[0]
                logger.debug(f"[GEMINI-IMAGE] Candidate has content: {bool(candidate.content)}")
                if candidate.content and candidate.content.parts:
                    logger.debug(f"[GEMINI-IMAGE] Content has {len(candidate.content.parts)} parts")
                    for idx, part in enumerate(candidate.content.parts):
                        logger.debug(f"[GEMINI-IMAGE] Part {idx}: has_inline_data={hasattr(part, 'inline_data')}")
                        if hasattr(part, "inline_data") and part.inline_data:
                            image_bytes = part.inline_data.data
                            if image_bytes:
                                logger.info(f"[GEMINI-IMAGE] ✓✓✓ Image extracted successfully: {len(image_bytes)} bytes")
                                log_ai_call(
                                    stage=getattr(request, "stage", "image_generation"),
                                    prompt_version=request.prompt_version or ACTIVE_IMAGE_PROMPT.version,
                                    model=model_name,
                                    latency_ms=_latency_ms,
                                    status="success",
                                )
                                IMAGE_MODEL_USED.set(model_name)
                                usage = getattr(response, "usage_metadata", None)
                                IMAGE_USAGE.set({
                                    "model": model_name,
                                    "inputTokens": getattr(usage, "prompt_token_count", None),
                                    "outputTokens": getattr(usage, "candidates_token_count", None),
                                    "thoughtTokens": getattr(usage, "thoughts_token_count", None),
                                })
                                return image_bytes

            # Check for an output-level safety block. This is the common case for a
            # refused character/prop sheet: the request itself was fine, but the model
            # generated something (or attempted to) that tripped a safety filter, so the
            # candidate comes back with no parts and a finish_reason explaining why.
            # Previously unchecked, so this fell through to the generic "no image
            # returned" error below and was indistinguishable from a real API glitch —
            # which also meant classify_exception() treated it as a retryable
            # PROVIDER_ERROR and retried a prompt that would always fail the same way.
            if response.candidates:
                finish_reason = getattr(response.candidates[0], "finish_reason", None)
                finish_reason_name = getattr(finish_reason, "name", finish_reason)
                if finish_reason_name in _SAFETY_FINISH_REASONS:
                    logger.error(f"[GEMINI-IMAGE] Generated image blocked by safety filter: {finish_reason_name}")
                    raise ContentPolicyBlockedError(
                        f"Content policy blocked the generated image (reason: {finish_reason_name}). "
                        "Try rewording this character's name or description."
                    )

            # Check for an input-level block (the prompt itself, before generation ran)
            if response.prompt_feedback and response.prompt_feedback.block_reason:
                logger.error(f"[GEMINI-IMAGE] Request blocked: {response.prompt_feedback.block_reason}")
                raise ContentPolicyBlockedError(
                    f"Content policy blocked this prompt (reason: {response.prompt_feedback.block_reason}). "
                    "Try rewording this character's name or description."
                )

            # Check if model returned text instead of image
            if hasattr(response, "text") and response.text:
                logger.error(f"[GEMINI-IMAGE] Model returned text instead of image: {response.text[:100]}")
                raise ValueError(f"Model returned text instead of image: {response.text[:100]}")

            finish_reason = response.candidates[0].finish_reason if response.candidates else None
            logger.error(f"[GEMINI-IMAGE] No image data found in response (finish_reason={finish_reason})")
            raise RuntimeError(f"No image returned from {model_name}")

        except ContentPolicyBlockedError as e:
            # Already a clear, typed error — don't let the string-matching fallback
            # logic below reclassify it as a generic retryable RuntimeError.
            _record_failure(model_name, started_at, e, response, refused=True)
            raise

        except Exception as e:
            _record_failure(model_name, started_at, e, response)
            error_msg = str(e)
            logger.error(f"[GEMINI-IMAGE] ✗✗✗ Model error ({model_name}): {type(e).__name__}: {error_msg}")

            # Image-model audit IM-3: no fallback model. Imagen 3 is shut down (models.get: 404 on 2026-11-18),
            # and a silent switch to another model is what audit P2.2 removed for RC3. A 403 or 404 is
            # raised like any other error.
            _handle_common_errors(e)
            raise


def _record_failure(model_name: str, started_at: str, error: BaseException, response: Any, *,
                    refused: bool = False) -> None:
    """12-17 (cost ledger, CONTRACTS §6): a failed draw's attempt in ``IMAGE_USAGE["attempts"]``, the shape the OpenAI
    image provider writes, so ``book_rc3_image_failures`` records it. The usage Gemini returned with a reply it then
    refused or that held no picture is kept (it billed those tokens); a refusal with no usage is uncharged. Only on
    failure: a drawn picture's ``IMAGE_USAGE`` keeps its shape. Never raises."""
    try:
        from app.providers.llm.base import Usage, record_attempt

        meta = getattr(response, "usage_metadata", None) if response is not None else None
        prompt = getattr(meta, "prompt_token_count", None)
        output = getattr(meta, "candidates_token_count", None)
        thoughts = getattr(meta, "thoughts_token_count", None)
        counts = [c if isinstance(c, int) and not isinstance(c, bool) else 0 for c in (prompt, output, thoughts)]
        usage = (Usage(input_tokens=counts[0], output_tokens=counts[1], total_tokens=sum(counts),
                       thinking_tokens=counts[2], provider="gemini", model=model_name)
                 if any(counts) else None)
        attempts: list[dict[str, Any]] = []
        record_attempt(attempts, provider="gemini", model=model_name, started_at=started_at, usage=usage, error=error,
                       error_kind="refused" if refused and usage is None else None)
        IMAGE_USAGE.set({"model": model_name, "inputTokens": prompt if usage else None,
                         "outputTokens": output if usage else None, "thoughtTokens": thoughts if usage else None,
                         "attempts": attempts, "failed": True})
    except Exception:
        logger.debug("[GEMINI-IMAGE] could not record the failed attempt", exc_info=True)


def _detect_mime_type(image_bytes: bytes) -> str:
    if image_bytes[:8] == b'\x89PNG\r\n\x1a\n':
        return "image/png"
    if image_bytes[:4] == b'RIFF' and image_bytes[8:12] == b'WEBP':
        return "image/webp"
    return "image/jpeg"


# Create singleton instance
gemini_image_provider = GeminiImageProvider()
