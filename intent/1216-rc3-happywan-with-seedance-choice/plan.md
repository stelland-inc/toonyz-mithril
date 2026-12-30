# Plan: RC3 makes clips with HappyWan by default, Seedance is a choice in the app

Issue: #1216
Status: draft
Date: 2026-12-30

Part 1 adds HappyWan to RC3 with Seedance still the default. Part 2 adds the picker. The default changes last, after a
paid comparison on sandbox. RC3 only; the older video screens do not change.

## Decisions

| | Decision |
|---|---|
| D1 | Model: `happywan` at 720P, Singapore region. Not `happywan-prime` ($0.14 per second against $0.10). |
| D2 | HappyWan is the default, Seedance the alternative, one choice per project (owner, 2026-12-30). |
| D3 | Existing projects follow the default for new renders. Finished clips stay. A half-finished episode can be set to Seedance (owner, 2026-12-30). |
| D4 | Order: the project's choice > a server setting `RC3_VIDEO_PROVIDER` > Seedance. HappyWan becomes the default by setting it on a server. Having a key never changes the model. |
| D5 | No automatic fallback to another model. A failed clip offers a switch, and the person decides. |
| D6 | A clip saves its provider when it is submitted. Resume, polling, download and cost use the saved one, never the current choice. A clip without one is Seedance. |
| D7 | Settings are named `DASHSCOPE_API_KEY` and `DASHSCOPE_WORKSPACE_ID`, after Alibaba's service (owner, 2026-12-30). |
| D8 | RC3's planned lengths (4-15 s) and its limit of 9 images do not change, so one plan can be rendered by either model. |

## What the API reference says (read 2026-12-30, not tried)

https://www.alibabacloud.com/help/en/model-studio/happywan-video-generation-api-reference

- Host: `https://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/api/v1`. Key, workspace and region must match.
- Submit: `POST /services/aigc/video-generation/video-synthesis` with the header `X-DashScope-Async: enable`.
  Poll: `GET /tasks/{task_id}`. Tasks and video URLs last 24 hours.
- `input.media[]` types: `first_frame`, `last_frame`, `reference_image`, `reference_video`, `reference_audio`. First and
  last frame cannot be mixed with references, the same rule as Seedance.
- `reference_task_type` is `reference` with references, otherwise `auto`.
- `audio` is on by default, so it must always be sent. `return_last_frame` gives `last_frame_url`.
- Reference audio: wav or mp3, 2-45 s each, 45 s in total.
- The prompt names media "Image 1" and "Audio 1" by order, as RC3's prompts do. The guide page writes `@Image1`; try both.
- Usage is in seconds. There is no token count.
- Submit rate and concurrency limits were not found. Look them up before setting the render limit.

## Part 1: HappyWan in RC3

| File (under `mithril-backend/app/`) | Change |
|------|--------|
| `providers/happywan.py` (new), `providers/__init__.py` | the provider, with `bind_frames`, `exact_duration`, `return_last_frame` and voice references |
| `config.py`, `.env.example`, `sandbox/.env.example` | D4 and D7 settings, a HappyWan render limit |
| `workers/handlers/rc3_clip_generation.py` | choose the provider once; replace the `SEEDANCE_MODEL`, `SeedanceProvider`, `ark_api_key` and token-cost uses; D6 |
| `core/rc3_video.py` | `seedance_profile` and `VIDEO_MODEL_ID` follow the provider |
| `services/rc3_request_record.py` | check that its image order matches what HappyWan is sent |
| `services/provider_readiness.py` | check the chosen provider's key, not always Ark |
| `workers/handlers/rc3_lipsync.py`, `rc3_native_audio.py` | pad voice references to 2 s for HappyWan (today's minimum is 1.8 s, in `rc3_lipsync.py`) |
| `services/credits.py`, `services/cost_ledger.py`, `core/credit_limit.py`, `api/routes/rc3_approvals.py` | $0.10 per second, booked and estimated by provider |

1. **Provider.** Done when: mocked tests cover each media mode, sound on and off, the last frame, every task status, a
   missing workspace and a refused key.
2. **One place that chooses.** Done when: with no setting and no choice, the request sent to Seedance is unchanged, and a
   test shows a Seedance clip resumed after a switch is polled on Seedance and booked once.
3. **Costs.** A render with no token count is a real price for HappyWan, not an estimate.
   Done when: a 5 s clip books $0.50 as `happywan`, and the estimate and spend check use the same rate.
4. **Refusals.** Read the error-code page and map content blocks, so the retry without voice references still works.
   Done when: a refused voice reference gives one retry, and a timeout or server error gives none.
5. **Smoke test (paid, under $1; ask before running).** One reference clip and one first-frame clip on sandbox.
   Done when: both play, the bill matches, and `Image 1` or `@Image1` is settled.

## Part 2: Picker

| File | Change |
|------|--------|
| `src/components/Mithril/services/firestore/types.ts` | `videoModel` in `settings/pipeline`, beside `imageModel` (#1200) |
| `mithril-backend/app/services/firestore.py` | read it, as `imageModel` is read |
| `Rc3Script/components/VideoSection.tsx` | the picker, and "Switch to Seedance" on a failed clip |
| `Rc3Script/utils/video.ts`, `voiceImpact.ts`, translations | text that says "Seedance" names the clip's model, in Korean and English |

`videoProvider` in `settings/pipeline` belongs to the older screens and is already saved as Seedance on many projects.
RC3 must not read it, or those projects would never move to HappyWan (D3).

6. **Save and read the choice.** The server reads it when the job starts. An unknown value counts as no choice.
   Done when: Generate, Redo and automatic remakes all follow it.
7. **Picker.** Shows the server's default until the person picks. Note: only new clips change, and mixing models can change
   the look and voices. A model whose key is missing is not offered.
   Done when: the choice survives a reload and the estimates on screen follow it.

## Rollout

8. **Comparison (paid, about $4.50 plus voice costs; ask before running).** The same four shots on both models: silent, one
   speaker, two speakers, first frame. Compare Korean speech, voice match, likeness, movement and refusals.
   Done when: the owner accepts HappyWan, or names what must be fixed first.
9. **Switch.** Set `RC3_VIDEO_PROVIDER=happywan` on sandbox, then production. To undo, remove the setting.

## Risks

- **Korean speech.** RC3 ships the sound the model makes. If it is poor, HappyWan cannot be the default for spoken shots.
- **Prompts** were written for Seedance and may need changes for HappyWan.
- **Mixed episodes** (D3): look and voices can shift partway through an episode.
