# Plan: one quality profile instead of loose gates

Source: intent/rc3-fixes-ship-as-loose-gates/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-14

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_QUALITY_PROFILE` | `legacy` | `rc3.v1` sets the switches listed in `app/core/rc3_profiles.py` wherever the environment doesn't set them. |

## Changes

| File | Change |
|---|---|
| `app/core/rc3_profiles.py` (new) | `PROFILES`, `PROFILE_KEYS`, `apply_profile`, `profile_record`. |
| `app/config.py` | `rc3_quality_profile`; a model validator applies the profile. |
| `app/services/firestore.py` | `_with_profile` stamps `qualityProfile` in `create_run`, `create_direction`, `create_storyboard`, `create_video_plan` and `create_cut`. |
| `requirements.txt` | `google-genai==3.3.0`. |
| `tests/test_rc3_quality_profile.py` (new) | `legacy` sets nothing; `rc3.v1` applies; an explicit switch wins and is recorded; every switch is a typed setting; `rc3.v1` keeps out unproven layers; stamping; every pair of keyframe switches draws; the pin and the `v1beta` path. |

## Verification

- **Tests:** `tests/test_rc3_quality_profile.py` (25 passed). The RC3 run, stage and creation tests: 511 passed.
- **No paid calls.**
