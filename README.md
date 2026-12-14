# CC-14 screenshots (evidence only; never merged)

Screenshots of the Step 3 records page with the CC-14 panel, taken 2026-12-14 at $0 in a local Vite harness that renders
the real `Step3CharacterRecords` with its real hooks (`useRc3Step3Records`, `usePicturePins`, `useStep3Impact`); the
API answers come from the page's own fake (synthetic cast: Mira, Dogyeom). No backend, no Firestore, no paid call.

- en-0: every CC switch off: the page as before (old intro line, no panel).
- en-1 / ko-1: all CC switches on; the direction in use is up to date; looks needing a picture or crops; the fold open.
- en-2: a change accepted for Dogyeom: the card warns that approving it may mean a new direction.
- en-3 / ko-3: after approving: the direction must be made again, Dogyeom named; their look now needs its picture again.
- en-4: everything approved: both lines ready.
- en-5 / ko-5 (after review M-1): an approved direction exists but later steps leave it out (script or sheet changed).

en-1, ko-1, en-3, ko-3 were retaken after the review fixes (commit 9e285a1ad) with the reworded copy.
