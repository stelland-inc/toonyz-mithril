"""RC4 E2-2 (owner decisions Q1, Q2; E2-D1): the settings of the owner's Background Bible review API.

They live here, not in ``app/config.py``, so E2 never edits a file the E1 track changes (Q1). Each is read from its
own environment variable (or ``.env``) and defaults to off or empty:

- ``RC3_BIBLE_REVIEW_ENABLED`` (default false): the ``/rc3-bible`` route answers only when true;
- ``RC3_BIBLE_REVIEW_FIREBASE_PROJECTS`` (default empty): a comma-separated allowlist; the route answers only when
  the process's ``firebase_project_id`` is on it, so an empty list keeps it closed everywhere (Q2, sandbox only);
- ``RC3_BIBLE_FROZEN_ROOMS`` (default empty): comma-separated room paths
  (``{root}/environments/{envId}/rooms/{roomId}``) whose approval and current layout version no API decision may
  change (E2-D1: 나린's room until the P5 report is accepted).
- ``RC3_BIBLE_VISION_MODEL`` and ``RC3_BIBLE_IMAGE_MODEL`` (default empty; E2-D7 a′): the models a later Bible vision
  read (E2-4b) and view drawing (E2-6) will use. Settings only: empty means no model is chosen, nothing reads them
  yet, and the choice waits for the project-wide model decision.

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
    # RC4 E2-D7 (a′): model settings only, empty (no model chosen) and read by nothing yet.
    rc3_bible_vision_model: str = ""
    rc3_bible_image_model: str = ""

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


@lru_cache
def get_bible_settings() -> BibleReviewSettings:
    return BibleReviewSettings()
