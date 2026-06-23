# Directing-Style Preset POC

Standalone harness for a Wong Kar-wai directing-style preset system.

## Setup

```bash
cp .env.example .env
# fill in GEMINI_API_KEY
npm install
```

## Run

```bash
npx tsx run.ts itmfl scene-a              # layered preset, ITMFL card
npx tsx run.ts chungking scene-c          # Chungking Express card
npx tsx run.ts itmfl scene-a --baseline   # control blob (no preset assembly)
npx tsx run.ts itmfl scene-c --video      # one Veo 3 clip
npx tsx run.ts -- --matrix               # full experiment matrix (6 image generations)
```

## Card IDs

| ID          | Film                    |
|-------------|-------------------------|
| `itmfl`     | In the Mood for Love    |
| `chungking` | Chungking Express       |

## Scene IDs

| ID        | Description                                   |
|-----------|-----------------------------------------------|
| `scene-a` | Portrait / intimate close-up (woman, corridor)|
| `scene-b` | Two-character tension beat (stairwell)        |
| `scene-c` | Movement / action beat (courier, night market)|

## Architecture

```
preset.ts     — WKW CoreTokens + StylePreset type + WKW_PRESET constant
cards.ts      — Card type + ITMFL_CARD + CHUNGKING_CARD
scenes.ts     — Scene type + 3 scenes
translate.ts  — assemble() + translateForGemini() + resolveAspect()
validate.ts   — validate() checks 10 non-negotiables, warns on misses
run.ts        — CLI entry point, image/video generation, matrix runner
```

## Output

Generated files land in `./out/` with naming:
- `{card-id}_{scene-id}_{timestamp}.png`
- `{card-id}_{scene-id}_{timestamp}_prompt.txt`

Baseline runs use prefix `baseline_`.
