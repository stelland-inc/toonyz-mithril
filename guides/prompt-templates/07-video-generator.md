# Text-to-video prompt templates — Stage 10: WebnovelTrailer video prompt

Every variable is written as `{name}`.
Loops (glossary entities, character descriptions, beats) show one iteration plus a `[… repeat …]` note.
Built from one filled sample run (2026-10-27), not generated from the builders — if a builder changes, check it against the code.
Literal braces that are part of the prompt itself stay as-is: JSON examples, and `seg_{episode}_{paragraph}` in stage 4 (an output format the model fills, not a variable).

## Stage 10 — WebnovelTrailer video prompt

### 10a. Beat format

```text
{static_description}, one continuous shot.
{beats[i].action}
[… one line per beat …]
Camera: {camera_move}
Light: {lighting_notes}
Style: {style_mood}
Audio: {audio_notes}
Avoid: {avoid[0]}, {avoid[1]}, …
```

### 10b. Legacy format

```text
Action: {narrative_action} Camera: {dynamic_description_B} Avoid: {negative_constraints}
```
