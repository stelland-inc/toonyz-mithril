"""RC4 E2-2 (owner decisions Q1, Q2; E2-D1): the settings of the owner's Background Bible review API.

They live here, not in ``app/config.py``, so E2 never edits a file the E1 track changes (Q1). Each is read from its
own environment variable (or ``.env``) and defaults to off or empty:

- ``RC3_BIBLE_REVIEW_ENABLED`` (default false): the ``/rc3-bible`` route answers only when true;
- ``RC3_BIBLE_REVIEW_FIREBASE_PROJECTS`` (default empty): a comma-separated allowlist; the route answers only when
  the process's ``firebase_project_id`` is on it, so an empty list keeps it closed everywhere (Q2, sandbox only);
- ``RC3_BIBLE_FROZEN_ROOMS`` (default empty): comma-separated room paths
  (``{root}/environments/{envId}/rooms/{roomId}``) whose approval and current layout version no API decision may
  change (E2-D1: 나린's room until the P5 report is accepted).
- ``RC3_BIBLE_VISION_MODEL`` and ``RC3_BIBLE_IMAGE_MODEL`` (E2-D7 a′, then E2-6 V-1 and V-2, owner 2026-11-18): the
  models the Bible's view checks and view drawing use. The owner chose ``gemini-3.5-flash-lite`` for the vision check
  (no escalation) and ``gemini-3-pro-image`` for drawing; an empty value means no model, and nothing is drawn or
  checked without one.
- ``RC3_BIBLE_VIEWS_ENABLED`` (default false; E2-6): the view proposals, drawing, checks and view decisions answer only
  when true, on top of the review's own flag and allowlist above.

No quality profile sets them, and production never does.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


def _csv(value: str) -> frozenset[str]:
    return frozenset(x.strip() for x in str(value or "").split(",") if x.strip())


class BibleReviewSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    rc3_bible_review_enabled: bool = False
    rc3_bible_review_firebase_projects: str = ""
    rc3_bible_frozen_rooms: str = ""
    # RC4 E2-D7 (a′), then E2-6 V-1 / V-2 (owner 2026-11-18): the view check's and the view drawing's models.
    rc3_bible_vision_model: str = "gemini-3.5-flash-lite"
    rc3_bible_image_model: str = "gemini-3-pro-image"
    # RC4 E2-6: the view routes (proposals, draw, check, view decisions). Off by default.
    rc3_bible_views_enabled: bool = False

    @property
    def firebase_projects(self) -> frozenset[str]:
        return _csv(self.rc3_bible_review_firebase_projects)

    @property
    def frozen_rooms(self) -> frozenset[str]:
        return _csv(self.rc3_bible_frozen_rooms)

    def open_for(self, firebase_project_id: str | None) -> bool:
        """The route answers only with the flag on and this process's Firebase project on the allowlist."""
        return bool(self.rc3_bible_review_enabled and firebase_project_id
                    and firebase_project_id in self.firebase_projects)

    def views_open_for(self, firebase_project_id: str | None) -> bool:
        """E2-6: the view routes answer only where the review itself is open and the views flag is on."""
        return bool(self.rc3_bible_views_enabled and self.open_for(firebase_project_id))


@lru_cache
def get_bible_settings() -> BibleReviewSettings:
    return BibleReviewSettings()
