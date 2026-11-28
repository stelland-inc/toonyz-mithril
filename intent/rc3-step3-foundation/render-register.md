# Stream C (render hand-off): switch and activation register

Stream C's own register (master plan §3: each stream keeps its own register file; the integrator links it from
`activation-register.md`). Contract K-9: every switch here is new, off by default, and in no quality profile. The
statuses are the ones defined in `activation-register.md`, kept apart. A status is never inferred from a passing test.

## Switches (wave 0, branch `claude/rc4-render-wave0-6d39ea`)

| Switch | Item | Default | What it turns on | Read by | Status |
|---|---|---|---|---|---|
| `rc4_hidden_face_rules_enabled` | C-01 (S3-208 part, PC-12) | off | A face the identity record hides gets no expression in PERFORMANCE (keyframes, clips) and no expression question in either check | `rc3_frame_generation.py`, `rc3_clip_generation.py` | Implementation complete on the branch; free validation complete (step report C-01); awaiting independent review; awaiting paid validation |
| `rc4_rc3_reference_roles_enabled` | C-02 | off | The #967 role legend for RC3 keyframes only (`reference_roles_always`) | `rc3_frame_generation.py` | Same |
| `rc4_clip_keyframe_refs_enabled` | C-03 (S3-409, D3) | off | A clip is sent its keyframe's actual references (frame doc `references`), the shot's own first and never trimmed | `rc3_clip_generation.py` | Same; PV-6 paid validation required before acceptance (D3) |
| `rc4_request_record_enabled` | C-04 (K-5) | off | One `rc3.request_record.v1` per distinct keyframe or clip request in `projects/{id}/rc3RequestRecords` | `rc3_frame_generation.py`, `rc3_clip_generation.py` | Same; Firestore rules for the collection open (OI-C04-1) |

## Listed apart (K-9)

- `rc3_frame_refs_in_clip_enabled` (R-5): **declined, off, not read by C-03.** Its storyboard-text source is not used.
- The global `image_reference_roles_enabled`: unchanged by C-02.

## Not authorized

No switch here is approved for activation in any environment. Turning one on (local stack, sandbox or production) is
a separate act on the owner's instruction.
