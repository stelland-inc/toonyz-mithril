"""Gate 2 mode selection (#679): the deploy flag picks the split mode.

Pins the decision made when the per-user checkbox was removed:

  * `EPISODE_AUTO_SPLIT_ENABLED` on  -> every job runs episode mode.
  * request `auto_episodes=True`     -> forces episode mode even with the flag
    off, so probe / eval callers can measure without a deploy flip.
  * neither                          -> the classic fixed-`num_parts` split.

The two are OR'd, never AND'd. Under the old AND semantics a job that asked for
episode mode while the flag was off silently produced a fixed 8-part split with
the only evidence in worker logs — that fallback must not come back.
"""

import pytest


def _use_episode_mode(flag_enabled: bool, job_auto_episodes: bool | None) -> bool:
    """Mirror of the selector in `story_splitter_generation.process_story_splitter`.

    Extracted rather than imported: the expression sits mid-handler, wrapped in
    Firestore/LLM I/O that a unit test has no business standing up.
    """
    return flag_enabled or bool(job_auto_episodes)


@pytest.mark.parametrize(
    "flag_enabled,job_auto_episodes,expected",
    [
        (True, False, True),    # flag on: episode mode for everyone
        (True, None, True),     # legacy job doc with no field set
        (True, True, True),
        (False, True, True),    # explicit override for probes
        (False, False, False),  # classic path
        (False, None, False),
    ],
)
def test_mode_selection(flag_enabled, job_auto_episodes, expected):
    assert _use_episode_mode(flag_enabled, job_auto_episodes) is expected


def test_requesting_episode_mode_never_silently_falls_back():
    """A job asking for episode mode gets it, flag state notwithstanding."""
    assert _use_episode_mode(False, True) is True


def test_selector_matches_the_handler_source():
    """Guard against the handler drifting away from the mirror above."""
    import inspect

    from app.workers.handlers import story_splitter_generation as handler

    source = inspect.getsource(handler.process_story_splitter)
    assert (
        "use_episode_mode = settings.episode_auto_split_enabled or bool(job.auto_episodes)"
        in source
    )
