"""Stream C (2026-12-17): beat-weighted shot allocation and story continuity, read from the narrative plan.

- ``story``: the plan read for later stages: the beats on screen in story order, which script scene each lands in, and
  which script names are which plan character.
- ``allocation``: the chosen duration shapes Direction: seconds, shot count and shot lengths per scene, from the plan's
  beat seconds and importance (``rc4_beat_shot_allocation_enabled``).
- ``continuity``: the knowledge timeline, emotion per beat, scene-transition reasons and the setup/pay-off check
  (``rc4_continuity_checks_enabled``). Warnings only, never a gate.
- ``step6``: the video plan's fill and trim by beat importance; minor shots give time first, the climax and the
  resolution never do.
- ``source``: the one I/O part, the plan and its scene mapping from Stream B's store; fail-open.

Every module but ``source`` is pure. A run with no plan keeps today's behaviour everywhere.
"""
