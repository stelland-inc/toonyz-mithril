# Paid benchmark run card: <pass ID>

> **Template. Not approved. Authorizes nothing.** No paid run starts until the owner approves this specific card (D2). Filling it is not an approval.

| Field | Value |
|---|---|
| Pass | <pass ID> |
| Purpose and the acceptance criterion measured (D2 c.1) | TO FILL (author) |
| Measures scored | scripts/rc3_benchmark/measures.py (C, B measurable; S partly; gaps listed, never scored) |
| Authorized test material (D2 c.3, P6) | QA-S1 only: E1 S01 (하윤의 집 부엌, morning, P0001–P0010); E1 S05 (하윤의 집 부엌, night, P0038–P0043); E1 S04 (은빛 숲, sunset to night, P0024–P0037) |
| Material digests | e1.txt afb3cbba3d52…, oracle.json 45af21cefe9f…, build.py d23a8c7df4e7… |
| Must-stay list | scripts/rc3_benchmark/inputs/kitchen_must_stay.draft.json: DRAFT unless the owner approved it (D11 c.3); a draft list blocks B-MUST-STAY |
| Standalone, explicitly opted-in project (D11 c.4) | TO FILL (author): project ID, no series membership, opt-in record |
| Creating the copy / changing the sandbox Firestore (D11 c.4) | separate authorization: NOT GIVEN (owner only) |
| Switch set and code commit | TO FILL (author): the exact switch set and commit the pass runs on |
| Models per step | TO FILL (author): text stages, image (keyframes, sheets), video (clips), vision check, TTS |
| Steps run | TO FILL (author): e.g. sheets, keyframes, clips |
| Number of calls | TO FILL (author): per step; the slice is about 12 shots |
| Images | TO FILL (author): sheets + about 12 keyframes + redraws allowed |
| Video duration | TO FILL (author): seconds across about 12 clips |
| Estimated cost and its price basis | TO FILL (author): per-unit prices with their source and date |
| Hard spending cap (D2 c.1) | NOT GIVEN (owner only) |
| Stop rule (D2 c.4) | the run stops and asks if scope, model, call count or estimated cost would change beyond this card or reach the cap |
| Expected evidence and where it is stored | TO FILL (author): exported frames.json / clips.json / manifest.json folder, then `python -m scripts.rc3_benchmark dry-run` |
| Reconciliation after the run (D2 c.5) | actual provider costs reported against the credits ledger |
| Repeat after a failed check (D2 c.6) | a new run card and a new approval |
| Owner approval of this card (D2 c.2) | NOT GIVEN (owner only) |
| Approved on | NOT GIVEN (owner only) |
