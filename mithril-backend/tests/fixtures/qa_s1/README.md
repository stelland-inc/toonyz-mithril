# QA-S1: synthetic two-episode fixture

QA-S1 is the known answer the master QA plan compares runs against. The plan is `docs/audit/MITHRIL_MASTER_QA_PLAN.md` §7, kept locally. The story was written for QA, so these files hold no client material.

**Review status:** draft. The PD reviews the story and the oracle before Q1, the first paid step. Any change is made in `build.py`; the other files are generated from it.

| File | What |
|---|---|
| `build.py` | The annotated story, cast, events, snapshots and mutations, plus the generator for the files below |
| `e1.txt`, `e2.txt` | The two episodes, one paragraph per block (`P0001` is the first paragraph under either RC3 paragraph rule) |
| `e2.mut1.txt`, `e2.mut3.txt` | Episode 2 with mutation 1 (`WRONG_ADDRESS`) or mutation 3 (`ABILITY_UNAVAILABLE`), for the paid text-level runs |
| `oracle.json` | The expected interpretation |

**What `oracle.json` holds:**
- characters, places, items, relationships, abilities and identity states;
- scenes with paragraph spans and timelines;
- every paragraph;
- dialogue lines with speaker, kind and language;
- events with the facts they should produce;
- snapshots per position;
- mutations.

**Upload:**
- Upload each episode as Single Chapter.
- Turn on `RC3_LINE_PARAGRAPHS_ENABLED`. With blank-line paragraphs the IDs are the same, because every paragraph is its own block.
- Characters are keyed by their Korean name, since the glossary's IDs are not known in advance.

**Regenerate** (from `mithril-backend`):

```bash
python tests/fixtures/qa_s1/build.py
```

`tests/test_qa_s1_fixture.py` fails when the files are stale.
