# Text-to-video prompts filled with `unnie_01-05.txt` — Stage 10: WebnovelTrailer video prompt

Real prompt builders, real novel text (65,113 chars, eps 1–5). `⟦name ▸ value⟧` = variable and the value filled in.
Long text is cut with `[… N more chars …]`; the real call sends all of it.
**Stand-ins:** stage outputs that are LLM-generated upstream (glossary, tagged text, stage-4 clips, storyboard prompts, direction output) were written by hand from scene 1 (the grinder/kitchen scene) to show the shape. Tagging was a simple find/replace, not an LLM run.

## Stage 10 — WebnovelTrailer video prompt

### 10a. Beat format

```text
⟦static_description ▸ Spacious, empty luxury kitchen with a marble island, cold morning light⟧, one continuous shot.
⟦beat1.action ▸ C_HANGYEOUL_PRESENT shakes the unplugged grinder, brows knitted⟧
⟦beat2.action ▸ C_HANYEOREUM_PRESENT folds her arms and exhales, amused⟧
Camera: ⟦camera_move ▸ slow push-in on the grinder⟧
Light: ⟦lighting_notes ▸ soft diffused window light⟧
Style: ⟦style_mood ▸ awkward, tender, dry humor⟧
Audio: ⟦audio_notes ▸ dialogue clips only⟧
Avoid: ⟦avoid ▸ cuts⟧, ⟦avoid ▸ text overlays⟧
```

### 10b. Legacy format

```text
Action: ⟦narrative_action ▸ Hangyeoul shakes an unplugged grinder⟧ Camera: ⟦dynamic_description_B ▸ slow push-in⟧ Avoid: ⟦negative_constraints ▸ cuts⟧
```
