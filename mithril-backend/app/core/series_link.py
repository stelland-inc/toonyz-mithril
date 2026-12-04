"""Phase 0 P0-4i (SR-30): the series a route checked is the series its store reaches.

A series-scoped route (P0-4g, SR-26) reads the project once, checks the caller's access to the series that read names
and records it here for that project (``bind_checked_series``). Every later read of the same project that finds its
series in order to reach series-level records compares the stored link with the recorded one
(``match_checked_series``) and refuses a different one with ``SeriesLinkChanged``, before any series record is read or
written; the store then uses the series it compared, never another read. So a project owner who moves the project to
another series between the route's check and the store's read reaches nothing of that series.

The record lives in a context variable: it belongs to the request's own task (each request, like each job, runs in a
task of its own, which starts from a copy of its parent's context and never hands its own back), so it lasts for that
request only and nothing else ever sees it. Where nothing was recorded (a script, a route that makes no series check,
another project), nothing is compared and nothing changes. No I/O here.

Phase 0 P0C-SW-2: an RC3 job records it too. Its task's check (``rc3_job_access.may_run``) runs the same series check
for the job's stored user, so every read of the project's link later in that job's task compares with it.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any


class SeriesLinkChanged(Exception):  # noqa: N818 - named for what happened, like the ledger's refusals
    """The project's stored series is not the one its route checked: the request is refused (the routes answer it
    with the series' shared 403), before any series record is read or written."""

    def __init__(self, project_id: str):
        # P0C-SW-2 (P0CSW2-R-L2): a route or a job checks it; this text reaches a job's record and error message too.
        super().__init__(f"the series link of project {project_id} is not the one its series check recorded")
        self.project_id = project_id


# {project ID: the series its route checked, None for no series}, for the current request; None when no route check
# ran in it.
_CHECKED_SERIES: ContextVar[dict[str, str | None] | None] = ContextVar("rc3_checked_series", default=None)


def bind_checked_series(project_id: str, series_id: str | None) -> None:
    """Record that this request checked ``series_id`` (None: no series) for ``project_id``. Called once the route's
    series check has passed. A second check of the same project that saw another link is a changed link."""
    checked = series_id or None
    bound = dict(_CHECKED_SERIES.get() or {})
    if project_id in bound and bound[project_id] != checked:
        raise SeriesLinkChanged(project_id)
    bound[project_id] = checked
    _CHECKED_SERIES.set(bound)


def match_checked_series(project_id: str, stored: Any) -> None:
    """Refuse (``SeriesLinkChanged``) when this request checked a series for ``project_id`` and ``stored``, the
    ``seriesId`` just read from the project, is not that series (an empty link is no series, as the check reads it).
    Nothing recorded for the project: nothing to compare."""
    bound = _CHECKED_SERIES.get()
    if bound is not None and project_id in bound and bound[project_id] != (stored or None):
        raise SeriesLinkChanged(project_id)
