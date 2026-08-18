"""Firestore CRUD for the directing-data collections (#779, epic #778).

Follows the per-collection service pattern in `app.services.firestore`
(`LocationRegistryService`, `EpisodeSeriesService`): a class holding the async
client, private `_ref` helpers, and a module-level singleton accessor. It lives in
its own module rather than being appended to `firestore.py` — these five
collections share no state with the job queue, and `firestore.py` is already past
3,000 lines.

Scope is storage only. No routes and no worker wiring: those arrive with the Step 5
(pattern registration) and Step 9 (ground-truth scoring) child issues, which are
what this unblocks.

Documents are stored with snake_case keys, matching `JobDocument` and the rest of
this backend's own collections. The models accept camelCase on input, so a future
API route can hand user payloads straight in.
"""

import logging
import uuid
from datetime import datetime, timezone

from google.api_core import exceptions as google_exceptions
from google.cloud import firestore
from google.cloud.firestore_v1 import DocumentReference

from app.models.directing_data import (
    NO_PATTERN_ID,
    AdaptationLog,
    AiDraft,
    DirectingLog,
    DirectingPattern,
    PatternStatus,
    ReasonCode,
    ReferenceLog,
    make_no_pattern_record,
)
from app.services.firestore import get_db

logger = logging.getLogger(__name__)


class DraftAlreadyExistsError(Exception):
    """Raised when a write would overwrite an existing `ai_drafts` document.

    `ai_drafts` is write-once by rule: the pre-revision draft is the baseline every
    adaptation pair is measured against, so a second write is a bug in the caller,
    not a state to merge.
    """


class DirectingDataService:
    """CRUD for `reference_log`, `directing_pattern`, `adaptation_log`,
    `ai_drafts` and `directing_log`.

    Three rules are enforced here rather than left to callers:

    1. `ai_drafts` writes are create-only (`DraftAlreadyExistsError` on a repeat).
    2. `NO_PATTERN` is seeded as a real `directing_pattern` document, so a
       "nothing applies" judgment has an id to point at and `pattern_id = None`
       keeps its single meaning of "not yet labeled".
    3. `list_directing_logs` excludes `is_holdout=True` rows unless a caller asks
       for them explicitly, so tuning and prompt-iteration paths cannot reach the
       measurement set by default.
    """

    REFERENCE_LOG = "reference_log"
    DIRECTING_PATTERN = "directing_pattern"
    ADAPTATION_LOG = "adaptation_log"
    AI_DRAFTS = "ai_drafts"
    DIRECTING_LOG = "directing_log"

    def __init__(self) -> None:
        self.db = get_db()

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def _ref(self, collection: str, doc_id: str) -> DocumentReference:
        return self.db.collection(collection).document(doc_id)

    @staticmethod
    def _new_id() -> str:
        return uuid.uuid4().hex

    @staticmethod
    def _dump(model) -> dict:
        """Python-mode dump on purpose: `created_at` must reach Firestore as a
        native datetime, not an ISO string, or `order_by("created_at")` sorts
        lexicographically. The `(str, Enum)` members encode as their string value."""
        return model.model_dump(mode="python")

    async def _create(self, collection: str, doc_id: str, model):
        await self._ref(collection, doc_id).set(self._dump(model))
        logger.info(f"[DIRECTING-DATA] {collection}/{doc_id} created")
        return model

    async def _get(self, collection: str, doc_id: str, model_cls):
        if not doc_id:
            return None
        doc = await self._ref(collection, doc_id).get()
        if not doc.exists:
            return None
        return model_cls(**(doc.to_dict() or {}))

    async def _list(self, query, model_cls) -> list:
        docs = await query.get()
        return [model_cls(**(doc.to_dict() or {})) for doc in docs]

    # ------------------------------------------------------------------
    # reference_log
    # ------------------------------------------------------------------

    async def create_reference_log(self, entry: ReferenceLog) -> ReferenceLog:
        """Store one annotated reference cut. Text only — the model rejects media refs."""
        return await self._create(self.REFERENCE_LOG, entry.id, entry)

    async def get_reference_log(self, entry_id: str) -> ReferenceLog | None:
        return await self._get(self.REFERENCE_LOG, entry_id, ReferenceLog)

    async def list_reference_logs(
        self,
        pattern_name: str | None = None,
        title: str | None = None,
        limit: int = 500,
    ) -> list[ReferenceLog]:
        """Reference cuts, newest first. Filter by the pattern they support, or by
        source work."""
        query = self.db.collection(self.REFERENCE_LOG)
        if pattern_name:
            query = query.where("pattern_name", "==", pattern_name)
        if title:
            query = query.where("title", "==", title)
        query = query.order_by("created_at", direction=firestore.Query.DESCENDING).limit(limit)
        return await self._list(query, ReferenceLog)

    # ------------------------------------------------------------------
    # directing_pattern
    # ------------------------------------------------------------------

    async def create_directing_pattern(self, pattern: DirectingPattern) -> DirectingPattern:
        return await self._create(self.DIRECTING_PATTERN, pattern.id, pattern)

    async def get_directing_pattern(self, pattern_id: str) -> DirectingPattern | None:
        return await self._get(self.DIRECTING_PATTERN, pattern_id, DirectingPattern)

    async def list_directing_patterns(
        self,
        status: PatternStatus | None = None,
        limit: int = 200,
    ) -> list[DirectingPattern]:
        """The pattern vocabulary. Pass `PatternStatus.CONFIRMED` for the post-Day-4
        set that suggestion logic is allowed to reference."""
        query = self.db.collection(self.DIRECTING_PATTERN)
        if status is not None:
            query = query.where("status", "==", status.value)
        return await self._list(query.limit(limit), DirectingPattern)

    async def ensure_no_pattern(self) -> DirectingPattern:
        """Seed the fixed `NO_PATTERN` row if it is missing; return it either way.

        Idempotent, so Step 5's registration script and any future route can both
        call it on every run. An existing row is never rewritten — its `ref_count`
        or description may have been curated.
        """
        existing = await self.get_directing_pattern(NO_PATTERN_ID)
        if existing is not None:
            return existing
        record = make_no_pattern_record()
        await self._ref(self.DIRECTING_PATTERN, NO_PATTERN_ID).set(self._dump(record))
        logger.info("[DIRECTING-DATA] NO_PATTERN sentinel seeded")
        return record

    # ------------------------------------------------------------------
    # ai_drafts  (write-once)
    # ------------------------------------------------------------------

    async def create_ai_draft(
        self,
        adaptation_id: str,
        draft_content: str,
        draft_id: str | None = None,
    ) -> AiDraft:
        """Freeze the pre-revision AI draft.

        Uses Firestore's `create` (not `set`), so a duplicate id fails at the
        database rather than silently replacing the baseline. Raises
        `DraftAlreadyExistsError` in that case — callers must treat an existing
        draft as authoritative and revise `adaptation_log` instead.
        """
        draft = AiDraft(
            id=draft_id or self._new_id(),
            adaptation_id=adaptation_id,
            draft_content=draft_content,
        )
        try:
            await self._ref(self.AI_DRAFTS, draft.id).create(self._dump(draft))
        except google_exceptions.AlreadyExists as exc:
            raise DraftAlreadyExistsError(
                f"ai_drafts/{draft.id} already exists — AI drafts are write-once"
            ) from exc
        logger.info(f"[DIRECTING-DATA] ai_drafts/{draft.id} frozen for {adaptation_id}")
        return draft

    async def get_ai_draft(self, draft_id: str) -> AiDraft | None:
        return await self._get(self.AI_DRAFTS, draft_id, AiDraft)

    async def list_ai_drafts(
        self, adaptation_id: str | None = None, limit: int = 500
    ) -> list[AiDraft]:
        query = self.db.collection(self.AI_DRAFTS)
        if adaptation_id:
            query = query.where("adaptation_id", "==", adaptation_id)
        query = query.order_by("created_at", direction=firestore.Query.DESCENDING).limit(limit)
        return await self._list(query, AiDraft)

    # ------------------------------------------------------------------
    # adaptation_log
    # ------------------------------------------------------------------

    async def create_adaptation_log(self, entry: AdaptationLog) -> AdaptationLog:
        """Record one director revision. `ai_draft_id` must already exist — the log
        is only interpretable against the draft it revised."""
        draft = await self.get_ai_draft(entry.ai_draft_id)
        if draft is None:
            raise ValueError(
                f"adaptation_log.ai_draft_id={entry.ai_draft_id!r} has no ai_drafts row; "
                "freeze the AI draft before recording the revision"
            )
        return await self._create(self.ADAPTATION_LOG, entry.id, entry)

    async def get_adaptation_log(self, entry_id: str) -> AdaptationLog | None:
        return await self._get(self.ADAPTATION_LOG, entry_id, AdaptationLog)

    async def list_adaptation_logs(
        self,
        episode_cluster: str | None = None,
        reason_code: ReasonCode | None = None,
        limit: int = 500,
    ) -> list[AdaptationLog]:
        query = self.db.collection(self.ADAPTATION_LOG)
        if episode_cluster:
            query = query.where("episode_cluster", "==", episode_cluster)
        if reason_code is not None:
            query = query.where("reason_code", "==", reason_code.value)
        query = query.order_by("created_at", direction=firestore.Query.DESCENDING).limit(limit)
        return await self._list(query, AdaptationLog)

    # ------------------------------------------------------------------
    # directing_log
    # ------------------------------------------------------------------

    async def create_directing_log(self, entry: DirectingLog) -> DirectingLog:
        return await self._create(self.DIRECTING_LOG, entry.id, entry)

    async def get_directing_log(self, entry_id: str) -> DirectingLog | None:
        return await self._get(self.DIRECTING_LOG, entry_id, DirectingLog)

    async def list_directing_logs(
        self,
        episode: str | None = None,
        include_holdout: bool = False,
        holdout_only: bool = False,
        limit: int = 1000,
    ) -> list[DirectingLog]:
        """Labeled ground-truth cuts.

        Holdout rows are excluded by default. `holdout_only=True` is the Step 9
        measurement path; `include_holdout=True` returns everything and should only
        be used for export or admin listing, never for rule tuning or prompt
        iteration.
        """
        query = self.db.collection(self.DIRECTING_LOG)
        if episode:
            query = query.where("episode", "==", episode)
        if holdout_only:
            query = query.where("is_holdout", "==", True)
        elif not include_holdout:
            query = query.where("is_holdout", "==", False)
        return await self._list(query.limit(limit), DirectingLog)

    async def set_pattern_id(
        self,
        entry_id: str,
        pattern_id: str,
        pattern_2nd_id: str | None = None,
    ) -> None:
        """Migrate a log row from name references to `pattern_id` FKs (constraint 4).

        Only valid after the Day-4 confirmation, once every referenced name has a
        real `directing_pattern` row. The name fields are left in place as the
        provenance of the migration.
        """
        if not pattern_id or not pattern_id.strip():
            raise ValueError("pattern_id must be a real pattern id or NO_PATTERN")
        update: dict = {
            "pattern_id": pattern_id,
            "updated_at": datetime.now(timezone.utc),
        }
        if pattern_2nd_id is not None:
            update["pattern_2nd_id"] = pattern_2nd_id
        await self._ref(self.DIRECTING_LOG, entry_id).update(update)


_directing_data_service: "DirectingDataService | None" = None


def get_directing_data_service() -> DirectingDataService:
    """Get or create the DirectingDataService singleton."""
    global _directing_data_service
    if _directing_data_service is None:
        _directing_data_service = DirectingDataService()
    return _directing_data_service
