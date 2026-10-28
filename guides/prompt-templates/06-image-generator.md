# Text-to-video prompt templates — Stage 9: ImageGenerator

Every variable is written as `{name}`.
Loops (glossary entities, character descriptions, beats) show one iteration plus a `[… repeat …]` note.
Built from one filled sample run (2026-10-27), not generated from the builders — if a builder changes, check it against the code.
Literal braces that are part of the prompt itself stay as-is: JSON examples, and `seg_{episode}_{paragraph}` in stage 4 (an output format the model fills, not a variable).

## Stage 9 — ImageGenerator

### 9a. Image prompt

```text
STYLE: {style_prompt}
{prompt}
```

### 9b. Reference-role legend

```text
REFERENCE IMAGES — each is named below. A sheet shows how a character or item looks: keep its face, hair, outfit, colors. A background shows the setting. An earlier frame is identity only: ignore its pose, framing, background, lighting.
Reference 1 — {label} (sheet): <image>
Reference 2 — {label} (sheet): <image>
Reference 3 — {label} (background): <image>
Draw the scene from the prompt above.
```
