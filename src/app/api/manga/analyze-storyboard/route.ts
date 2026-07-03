import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callGeminiText, normalizeGeminiError } from '@/lib/ai/gemini';
import { recordTextCredit } from '@/lib/ai/recordCredit';

interface AnalyzeStoryboardRequest {
  image: string; // base64 encoded annotated image with panel boxes
  panels: Array<{ label: string }>;
  panelCrops?: Array<{ label: string; image: string }>;
  apiKey?: string; // Optional custom API key
  isNsfw?: boolean;
}

type ShotSize = 'ECU' | 'CU' | 'MCU' | 'MS' | 'MLS' | 'WS' | 'EWS';
type CameraAngle = 'low' | 'eye-level' | 'high' | 'birds-eye' | 'worms-eye' | 'dutch';
type SubjectPlacement = 'left' | 'center' | 'right' | 'foreground' | 'background';
type ImpliedMovement = 'static' | 'push-in' | 'pull-out' | 'pan-left' | 'pan-right' | 'tilt-up' | 'tilt-down' | 'handheld' | 'whip-pan' | 'crane';
type CutTransition = 'new-setup' | 'match-cut' | 'continuous' | 'reverse' | 'jump-cut';

interface CameraComposition {
  shotSize: ShotSize;
  angle: CameraAngle;
  framing: string;
  subjectPlacement: SubjectPlacement[];
  confidence: number;
  impliedMovement: ImpliedMovement;
  transitionFromPrev: CutTransition;
}

const SHOT_SIZE_VALUES: ShotSize[] = ['ECU', 'CU', 'MCU', 'MS', 'MLS', 'WS', 'EWS'];
const CAMERA_ANGLE_VALUES: CameraAngle[] = ['low', 'eye-level', 'high', 'birds-eye', 'worms-eye', 'dutch'];
const SUBJECT_PLACEMENT_VALUES: SubjectPlacement[] = ['left', 'center', 'right', 'foreground', 'background'];
const IMPLIED_MOVEMENT_VALUES: ImpliedMovement[] = ['static', 'push-in', 'pull-out', 'pan-left', 'pan-right', 'tilt-up', 'tilt-down', 'handheld', 'whip-pan', 'crane'];
const CUT_TRANSITION_VALUES: CutTransition[] = ['new-setup', 'match-cut', 'continuous', 'reverse', 'jump-cut'];

interface StoryboardResult {
  panels: Array<{
    label: string;
    script: string;
    cameraComposition?: CameraComposition;
  }>;
}

// Schema for structured output
const storyboardSchema = {
  type: Type.OBJECT,
  properties: {
    panels: {
      type: Type.ARRAY,
      description: "Storyboard scripts for each labeled panel",
      items: {
        type: Type.OBJECT,
        properties: {
          label: {
            type: Type.STRING,
            description: "Panel label matching the green box number on the image",
          },
          script: {
            type: Type.STRING,
            description: "Full script text for this panel including VISUAL, DIALOGUE, NARRATION, SFX",
          },
          cameraComposition: {
            type: Type.OBJECT,
            description: "Structured single-panel camera composition, separate from the prose VISUAL line",
            properties: {
              shotSize: {
                type: Type.STRING,
                enum: SHOT_SIZE_VALUES,
                description: "Shot size of the panel",
              },
              angle: {
                type: Type.STRING,
                enum: CAMERA_ANGLE_VALUES,
                description: "Camera angle of the panel",
              },
              framing: {
                type: Type.STRING,
                description: "Framing notes, e.g. 'rule-of-thirds, high headroom'",
              },
              subjectPlacement: {
                type: Type.ARRAY,
                description: "Where the subject sits in the frame",
                items: {
                  type: Type.STRING,
                  enum: SUBJECT_PLACEMENT_VALUES,
                },
              },
              confidence: {
                type: Type.NUMBER,
                description: "Confidence 0..1; lower when the composition is uncertain",
              },
              impliedMovement: {
                type: Type.STRING,
                enum: IMPLIED_MOVEMENT_VALUES,
                description: "Implied camera movement inferred relative to the previous panel in reading order",
              },
              transitionFromPrev: {
                type: Type.STRING,
                enum: CUT_TRANSITION_VALUES,
                description: "Cut transition type from the previous panel in reading order; must be 'new-setup' for the first panel",
              },
            },
            required: ["shotSize", "angle", "framing", "subjectPlacement", "confidence", "impliedMovement", "transitionFromPrev"],
          },
        },
        required: ["label", "script", "cameraComposition"],
      },
    },
  },
  required: ["panels"],
};

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeStoryboardRequest = await request.json();
    const { image, panels, panelCrops = [], apiKey: customApiKey, isNsfw = false } = body;

    if (!image || typeof image !== "string") {
      return NextResponse.json(
        { error: "image is required and must be a base64 string" },
        { status: 400 }
      );
    }

    if (!panels || !Array.isArray(panels) || panels.length === 0) {
      return NextResponse.json(
        { error: "panels array is required and must not be empty" },
        { status: 400 }
      );
    }

    const expectedLabels = panels.map((panel) => panel.label);
    const cropLabels = new Set(panelCrops.map((panel) => panel.label));

    const apiKey = customApiKey || process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const nsfwSection = isNsfw ? `
4. **NSFW & Video Prompt**:
   - First, determine if a panel is NSFW. If it is, include the indicator "**NSFW" in the output.
   - For NSFW panels, generate a recommended video prompt and a recommended Video Model based on the following conditions:
     Condition 1: If the panel is more of a still shot, no dynamic movement or action is detected (e.g., even if nude, just lying in bed, surprised face, no action started yet), print video prompt:
     still shot, light breathing, don't add any effects that did not exist, body stays still
     Additionally, print recommended Video Model: Grok
     Condition 2: If the panel contains action, loud sound effects and repetitive strong motion is detected, print video prompt:
     still shot, sex scene, woman is repeatedly sexually penetrated by man, fast moving, breasts fast movement, man is penetrating fast, keep angle same, nude body no clothing, don't move hand
     Additionally, print recommended Video Model: Wan 2.2
     Condition 3: If a panel is an abstract visualization of movement of a substance, interpret the anticipated motion based on the visual and the sfx analyzed, then generate a video prompt describing the motion.
     Additionally, print recommended Video Model: Wan 2.2
   - The phrases "still shot, light breathing, don't add any effects that did not exist, body stays still" (for Condition 1) and "still shot, sex scene", "fast moving", "keep angle same, nude body no clothing, don't move hand" (for Condition 2) are fixed templates. Do NOT include brackets [] in the output. The other parts of the prompt should be adjusted depending on the action detected in the scene.
   - For panels that are not NSFW, skip the video prompt entirely.` : '';

    const nsfwOutputFormat = isNsfw ? `
**NSFW (if applicable)
Video Prompt: [Generated Video Prompt] (if NSFW)
Video Model: [Recommended Video Model] (if NSFW)` : '';

    const prompt = `Analyze this manga/comic page.
  There are numbered green boxes drawn on the full page image representing the target panels.
  You are also given cropped images for the panels. Use the cropped panel images as the primary source for OCR/text extraction, and use the full page only for context.

**TASK**: Write a raw text script for EACH highlighted panel.

**REQUIREMENTS**:
1. **NO Names/IDs**: Describe characters by visual traits (e.g., "Man with scar", "Blonde girl"). Do NOT use "CHARACTER_ID".
2. **Visuals & Camera**:
   - Specify Camera Shot (e.g., Close Up, Wide Shot, Low Angle).
   - Describe the action/scene.
   - **Peak Emotion**: If a character is in a peak volatile emotion, specify **WHICH** emotion explicitly (e.g., "Peak WRATH emotion", "Peak SORROW emotion", "Peak TERROR emotion").
   - **Structured cameraComposition**: In ADDITION to the prose VISUAL line above (keep that unchanged), return a separate structured "cameraComposition" object per panel using ONLY these constrained values:
     - shotSize: one of ECU, CU, MCU, MS, MLS, WS, EWS.
     - angle: one of low, eye-level, high, birds-eye, worms-eye, dutch.
     - framing: a short free-text note, e.g. "rule-of-thirds, high headroom".
     - subjectPlacement: an array of one or more of left, center, right, foreground, background.
     - confidence: a number 0..1. Manga is stylized: shot size and angle are usually reliable to infer, but framing and subject placement are more of a stylistic hint — set confidence lower when you are uncertain.
     - impliedMovement: one of static, push-in, pull-out, pan-left, pan-right, tilt-up, tilt-down, handheld, whip-pan, crane.
     - transitionFromPrev: one of new-setup, match-cut, continuous, reverse, jump-cut.
   - **Sequence-aware fields (impliedMovement, transitionFromPrev)**: These are computed RELATIVE TO THE PREVIOUS PANEL in reading order (the panels are given to you ordered). The FIRST panel has no predecessor, so its transitionFromPrev MUST be "new-setup" (and its impliedMovement should default to "static" unless the panel itself clearly implies motion). Reason from concrete cross-panel cues:
     - Subject/scene gets larger between panels → push-in; gets smaller → pull-out (scale delta ⇒ dolly).
     - Subject shifts horizontally across frames → pan-left / pan-right; vertical angle change → tilt-up / tilt-down.
     - Same subject continues with a clean shot-size jump (subject continuity) → match-cut; smooth ongoing action in the same setup → continuous.
     - Camera flips to the opposite side of the same conversation/scene → reverse.
     - No clear geometric relation, or a different scene/location/time → new-setup; a jarring same-subject cut → jump-cut.
3. **Dialogue & Text - OCR First, No Rewriting**:
   - Extract dialogue, narration, captions, and SFX from the original image text as literally as possible.
   - DO NOT paraphrase, summarize, reinterpret, translate, complete, clean up, or invent missing words.
   - Preserve the original wording from the source image. If text is cut off or unreadable, keep the readable portion only and use [UNREADABLE] for unreadable parts.
   - Do NOT merge separate dialogue lines into a cleaner sentence unless the exact text in the panel visibly continues across bubbles and can be copied verbatim in sequence.
   - Narration/caption text must also be copied verbatim from the source, not rewritten into a new narration.
   - If a panel has no dialogue or narration, leave those lines blank rather than inventing text.
   - **Narration**: Use "NARRATION: [Exact text from the panel]".
   - **Speech**: Use "DIALOGUE: [Visual Subject]: [Exact text from the panel]".${nsfwSection}
4. **Coverage Rules**:
   - Return exactly one result for every requested panel label.
   - Do not omit any label.
   - Do not duplicate any label.
   - The required labels are: ${expectedLabels.join(', ')}.
   - Cropped panel images are provided for these labels: ${expectedLabels.map((label) => `${label}${cropLabels.has(label) ? '' : ' (no crop provided)'}`).join(', ')}.

**Output Format**:
VISUAL: [Camera Shot] [Description + Peak Emotion if applicable]
DIALOGUE: [Visual Subject]: [Exact text from the panel]
NARRATION: [Exact text from the panel]
SFX: [Sound Effects]${nsfwOutputFormat}

Return a JSON object with a "panels" array where each panel has:
- label: the panel number (matching the green box)
- script: the full formatted script text
- cameraComposition: the structured camera object described above (shotSize, angle, framing, subjectPlacement, confidence, impliedMovement, transitionFromPrev)

Analyze all ${panels.length} panels shown in the image.`;

    const parts: Array<{ text: string } | { inlineData: { data: string; mimeType: string } }> = [
      {
        text: `Full page with green numbered boxes. Required labels: ${expectedLabels.join(', ')}.`,
      },
      {
        inlineData: {
          data: image,
          mimeType: 'image/jpeg',
        },
      },
    ];

    for (const panelCrop of panelCrops) {
      parts.push({ text: `Panel ${panelCrop.label} crop:` });
      parts.push({
        inlineData: {
          data: panelCrop.image,
          mimeType: 'image/jpeg',
        },
      });
    }

    parts.push({ text: prompt });

    const response = await callGeminiText({
      apiKey,
      params: {
        model: "gemini-3.1-pro-preview",
        contents: {
          parts,
        },
        config: {
          responseMimeType: "application/json",
          responseSchema: storyboardSchema,
          temperature: 0.2,
        },
      },
      meta: { stage: 'manga-analyze-storyboard', routeKind: 'direct' },
    });

    await recordTextCredit({
      model: "gemini-3.1-pro-preview",
      usageMetadata: response.usageMetadata,
      jobType: "i2v_analyze_storyboard",
    });

    const responseText = response.text?.trim();
    if (!responseText) {
      throw new Error("No response text from AI");
    }

    const result: StoryboardResult = JSON.parse(responseText);

    const fallbackComposition: CameraComposition = {
      shotSize: 'MS',
      angle: 'eye-level',
      framing: '',
      subjectPlacement: [],
      confidence: 0,
      impliedMovement: 'static',
      transitionFromPrev: 'new-setup',
    };

    const panelMap = new Map<string, { script: string; cameraComposition: CameraComposition }>();
    for (const panel of result.panels || []) {
      if (!panelMap.has(panel.label)) {
        panelMap.set(panel.label, {
          script: panel.script || '',
          cameraComposition: panel.cameraComposition || fallbackComposition,
        });
      }
    }

    const normalizedPanels = expectedLabels.map((label) => {
      const entry = panelMap.get(label);
      return {
        label,
        script: entry?.script || 'VISUAL: [Analysis missing]\nDIALOGUE: \nNARRATION: \nSFX: ',
        cameraComposition: entry?.cameraComposition || fallbackComposition,
      };
    });

    return NextResponse.json({
      success: true,
      panels: normalizedPanels,
    });
  } catch (error: unknown) {
    console.error("Error analyzing storyboard:", error);
    return NextResponse.json(
      {
        error: "Failed to analyze storyboard",
        details: normalizeGeminiError(error),
      },
      { status: 500 }
    );
  }
}
