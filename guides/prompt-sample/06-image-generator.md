# Text-to-video prompts filled with `unnie_01-05.txt` — Stage 9: ImageGenerator

Real prompt builders, real novel text (65,113 chars, eps 1–5). `⟦name ▸ value⟧` = variable and the value filled in.
Long text is cut with `[… N more chars …]`; the real call sends all of it.
**Stand-ins:** stage outputs that are LLM-generated upstream (glossary, tagged text, stage-4 clips, storyboard prompts, direction output) were written by hand from scene 1 (the grinder/kitchen scene) to show the shape. Tagging was a simple find/replace, not an LLM run.

## Stage 9 — ImageGenerator

### 9a. Image prompt

```text
STYLE: ⟦style_prompt ▸ 2d anime webnovel illustration, soft cel shading, warm interior light⟧
⟦prompt (= imagePromptB) ▸ Eye-level Medium Shot (47°) C_HANGYEOUL_PRESENT shakes a grinder in a spacious empty modern kitchen, C_HANYEOREUM_PRESENT leaning on the island watching.⟧
```

### 9b. Reference-role legend

```text
REFERENCE IMAGES — each is named below. A sheet shows how a character or item looks: keep its face, hair, outfit, colors. A background shows the setting. An earlier frame is identity only: ignore its pose, framing, background, lighting.
Reference 1 — ⟦label ▸ C_HANGYEOUL_PRESENT⟧ (sheet): <image>
Reference 2 — ⟦label ▸ C_HANYEOREUM_PRESENT⟧ (sheet): <image>
Reference 3 — ⟦label ▸ L_NEWLYWED_HOME 1-1⟧ (background): <image>
Draw the scene from the prompt above.
```
