# Intent: An RC3 run breaks or goes silent on provider setup, and nobody is told why

- **Author:** mizan
- **Issue:** none yet (batch 1 of the production-workflow redesign, phase R0)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

A full RC3 run of a client episode on the local stack (2026-11-13, `docs/test-runs/2026-11-13-sabangsin-ep1-issue-run.md`
on branch `docs/mithril-codebase-audit`) hit three provider problems before any quality question could be asked:

1. **Every structured Gemini call failed on a fresh image.** `requirements.txt` has `google-genai>=1.0.0`. The image
   installed 3.3.0, whose default API version is `v1` (`GOOGLE_AI_API_DEFAULT_VERSION = 'v1'`). `v1` has no JSON mode,
   so the glossary call failed with *"400 INVALID_ARGUMENT … JSON mode is not enabled for api version v1"*. Any new VM or
   rebuild hits it. The same drift moved FastAPI to 0.162.5, which changes how mounted routes appear and breaks
   `test_rc3_gate.py::test_every_rc3_route_is_gated`.
2. **An empty Gemini reply failed a whole video plan, with no cause and no retry.** The 06 call returned
   *"Empty response from Gemini API"* after 56 s. The provider retries only 429/5xx, and the finish reason and safety
   ratings are not logged (`providers/llm/gemini.py`).
3. **A rejected ElevenLabs key looked like an ordinary skip.**
   - The key returned 401 `invalid_api_key`. Each clip recorded `prepare_failed`, then the plain mux called ElevenLabs
     again with the same key, failed, and the audio was stripped.
   - The card still read *"Plain audio (lip-sync skipped)"* on a clip with no audio, because the handler ignores
     `plain_mux`'s result (`rc3_clip_generation.py`).
   - All 16 clips repeated the same failure, and nothing on the page named the key.

## Proposed outcome

1. Structured Gemini calls work whatever `google-genai` version the image installs: the API version is pinned in code to
   the SDK's `beta` alias (v1beta for the Gemini API, v1beta1 for Vertex). An explicit `GOOGLE_GENAI_API_VERSION` in the
   environment still wins.
2. An empty Gemini reply is retried once, unless the prompt itself was blocked. The error and the `ai_call` log carry
   the cause: block reason, finish reason, and safety ratings above NEGLIGIBLE.
3. A rejected ElevenLabs key is its own reason (`auth_failed`, "ElevenLabs key rejected"), and no second call is made
   with that key.
4. Every RC3 dialogue clip records whether it shipped with its line (`dialogueAudio: "voice" | "none"`). The badge
   reads "No audio (…)" instead of "Plain audio (…)" when there is none. Older clips keep today's label.

## Out of scope / follow-ups

- **Pinning every dependency** (a constraints file from the VM's `pip freeze`). It needs the versions the VM actually
  runs; until then this change makes the Gemini path independent of the SDK version.
- **Checking provider keys before a run** (a preflight). Recording the rejection per clip is the minimal fix; a preflight
  that stops a chain before it starts is a separate decision.
