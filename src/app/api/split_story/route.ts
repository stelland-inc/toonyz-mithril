import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callGeminiText, isRetryableGeminiError } from '@/lib/ai/gemini';
import { validateStorySplitterOutput } from '@/lib/ai/validators/storySplitter';
import { AIOutputError } from '@/lib/ai/errors';
import { ACTIVE_STORYBOARD_PROMPT } from '@/lib/ai/prompts/storyboard';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-2.5-pro";
const STAGE = "split-story";

interface StorySpitterRequest {
  text: string;
  guidelines: string;
  numParts: number;
}

interface Cliffhanger {
  sentence: string;
  reason: string;
}

interface PartWithAnalysis {
  text: string;
  cliffhangers: Cliffhanger[];
}

interface SplitResponse {
  cliffhangerSentences: string[];
  partAnalysis: {
    cliffhangers: {
      sentence: string;
      reason: string;
    }[];
  }[];
}

async function splitTextWithCliffhangers(
  text: string,
  guidelines: string,
  numParts: number
): Promise<PartWithAnalysis[]> {
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey) {
    throw new Error("GEMINI_API_KEY is not configured");
  }

  const targetChars = Math.floor(text.length / numParts);
  const minChars = Math.floor(targetChars * 0.4);
  const maxChars = Math.floor(targetChars * 1.8);

  const systemInstruction = ACTIVE_STORYBOARD_PROMPT.render({ numParts, targetChars, minChars, maxChars, guidelines });

  try {
    const response = await callGeminiText({
      apiKey,
      params: {
        model: MODEL,
        contents: `다음 전체 스크립트를 ${numParts}개의 파트로 나누고, 각 파트의 클리프행어를 분석해주세요:\n\n---\n${text}\n---`,
        config: {
          systemInstruction,
          responseMimeType: "application/json",
          responseSchema: {
            type: Type.OBJECT,
            properties: {
              cliffhangerSentences: {
                type: Type.ARRAY,
                description: `An array of exactly ${numParts - 1} strings. Each string is the last sentence of a part and must be an exact quote from the source text.`,
                items: { type: Type.STRING },
              },
              partAnalysis: {
                type: Type.ARRAY,
                description: `An array of exactly ${numParts} part analyses. Each analysis contains 3 cliffhangers (BEGINNING, MIDDLE, ENDING).`,
                items: {
                  type: Type.OBJECT,
                  properties: {
                    cliffhangers: {
                      type: Type.ARRAY,
                      description: "Array of exactly 3 cliffhangers: BEGINNING, MIDDLE, ENDING in order.",
                      items: {
                        type: Type.OBJECT,
                        properties: {
                          sentence: {
                            type: Type.STRING,
                            description: "The exact sentence from the source text.",
                          },
                          reason: {
                            type: Type.STRING,
                            description: "Korean explanation of why this sentence is an effective cliffhanger at this position.",
                          },
                        },
                        required: ["sentence", "reason"],
                      },
                    },
                  },
                  required: ["cliffhangers"],
                },
              },
            },
            required: ["cliffhangerSentences", "partAnalysis"],
          },
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: ACTIVE_STORYBOARD_PROMPT.version },
    });

    const responseText = response.text?.trim();
    if (!responseText) {
      throw new Error("Empty response from Gemini API");
    }

    let result: SplitResponse;
    try {
      result = JSON.parse(responseText);
    } catch (parseError: unknown) {
      console.error("JSON parsing error:", parseError);
      console.error("Malformed JSON string from API:", responseText);
      throw new Error(
        `Failed to parse AI response into JSON. Error: ${(parseError as Error).message}`
      );
    }

    // Validate the raw AI JSON shape immediately, before any transformation.
    validateStorySplitterOutput(result);

    const cliffhangerSentences = result.cliffhangerSentences;
    const partAnalysis = result.partAnalysis;

    if (
      !Array.isArray(cliffhangerSentences) ||
      cliffhangerSentences.some((p) => typeof p !== "string")
    ) {
      throw new Error(
        "AI returned an invalid format for cliffhanger sentences. A string array is required."
      );
    }

    if (cliffhangerSentences.length !== numParts - 1) {
      throw new Error(
        `AI failed to generate the requested number of cliffhanger sentences. Requested: ${numParts - 1}, Generated: ${cliffhangerSentences.length}. Please try again.`
      );
    }

    // Split the text into parts
    const textParts: string[] = [];
    let remainingText = text;

    for (const sentence of cliffhangerSentences) {
      const searchSentence = sentence.trim();
      const splitPoint = findSplitPoint(searchSentence, remainingText);

      if (splitPoint === -1) {
        console.error(
          `Could not find cliffhanger: "${searchSentence}" in remaining text.`
        );
        throw new Error(
          `AI returned a cliffhanger sentence ("${searchSentence.substring(0, 50)}...") that could not be found in the original script. The AI may have altered the sentence. Please try again.`
        );
      }
      const part = remainingText.substring(0, splitPoint);
      textParts.push(part.trim());
      remainingText = remainingText.substring(splitPoint);
    }

    textParts.push(remainingText.trim());

    if (textParts.length !== numParts) {
      throw new Error(
        `The final number of parts after splitting does not match the expected count. Expected: ${numParts}, Actual: ${textParts.length}`
      );
    }

    // Combine text parts with analysis
    const partsWithAnalysis: PartWithAnalysis[] = textParts.map((text, index) => {
      const analysis = partAnalysis[index];
      return {
        text,
        cliffhangers: analysis?.cliffhangers || [],
      };
    });

    return partsWithAnalysis;
  } catch (error: unknown) {
    console.error("Error calling Gemini API:", error);

    // Re-throw validation errors so the route can return 422
    if (error instanceof AIOutputError) {
      throw error;
    }

    if (isRetryableGeminiError(error)) {
      throw new Error(
        "The AI model is currently overloaded. All retries have failed. Please try again in a few moments."
      );
    }

    if (error instanceof Error) {
      if (
        error.message.startsWith("Failed to parse AI") ||
        error.message.startsWith("AI") ||
        error.message.startsWith("The final")
      ) {
        throw error;
      }
    }
    throw new Error("An unexpected error occurred while communicating with the AI.");
  }
}

export async function POST(request: NextRequest) {
  try {
    const body: StorySpitterRequest = await request.json();
    const { text, guidelines, numParts } = body;

    // Validation
    if (!text || typeof text !== "string") {
      return NextResponse.json(
        { error: "Text is required and must be a string" },
        { status: 400 }
      );
    }

    const parts = await splitTextWithCliffhangers(
      text,
      guidelines || "",
      numParts
    );

    return NextResponse.json({
      parts,
      promptProvenance: buildPromptProvenance(ACTIVE_STORYBOARD_PROMPT, MODEL, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error in story-splitter API:", error);

    if (error instanceof AIOutputError) {
      console.error('[split_story] validation failed:', error.rawOutput);
      return NextResponse.json(
        { error: 'validation_error', stage: error.stage, reason: error.reason, fieldErrors: error.fieldErrors },
        { status: 422 }
      );
    }

    if (isRetryableGeminiError(error)) {
      return NextResponse.json(
        {
          error:
            "The AI model is currently overloaded. Please try again in a few moments.",
        },
        { status: 503 }
      );
    }

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}

function findSplitPoint(sentence: string, text: string): number {
  if (!sentence || !text) return -1;

  const directIndex = text.indexOf(sentence);
  if (directIndex !== -1) return directIndex + sentence.length;

  const normalizedSentence = normalizeString(sentence);
  if (!normalizedSentence) return -1;

  const { normalizedText, indexMap } = buildNormalizedMapping(text);
  const normalizedIndex = normalizedText.indexOf(normalizedSentence);
  if (normalizedIndex !== -1) {
    const endNormalizedIndex = normalizedIndex + normalizedSentence.length - 1;
    return indexMap[endNormalizedIndex] + 1;
  }

  return fuzzyFindSplitPoint(normalizedSentence, normalizedText, indexMap);
}

function fuzzyFindSplitPoint(normSentence: string, normText: string, indexMap: number[]): number {
  const words = normSentence.split(/\s+/).filter((w) => w.length > 0);
  if (words.length < 3) return -1;

  const anchor = words.slice(0, Math.min(4, words.length)).join(" ");
  const normSentenceLower = normSentence.toLowerCase();
  const normTextLower = normText.toLowerCase();
  const anchorLower = anchor.toLowerCase();
  const sentenceLen = normSentence.length;

  const FUZZY_THRESHOLD = 0.82;
  let searchStart = 0;

  while (true) {
    const anchorPos = normTextLower.indexOf(anchorLower, searchStart);
    if (anchorPos === -1) break;

    const expectedEnd = anchorPos + sentenceLen;
    if (expectedEnd <= normText.length) {
      const candidate = normTextLower.slice(anchorPos, expectedEnd);
      const ratio = wordOverlapRatio(normSentenceLower, candidate);
      if (ratio >= FUZZY_THRESHOLD) {
        const endIdx = expectedEnd - 1;
        if (endIdx < indexMap.length) {
          return indexMap[endIdx] + 1;
        }
      }
    }

    searchStart = anchorPos + 1;
  }

  return -1;
}

function wordOverlapRatio(a: string, b: string): number {
  const aWords = a.split(/\s+/).filter((w) => w.length > 0);
  const bWords = new Set(b.split(/\s+/).filter((w) => w.length > 0));
  if (aWords.length === 0 || bWords.size === 0) return 0;

  let matches = 0;
  for (const w of aWords) {
    if (bWords.has(w)) matches++;
  }
  return matches / Math.max(aWords.length, bWords.size);
}

function normalizeString(input: string): string {
  const builder: string[] = [];
  for (const char of input) {
    const mapped = normalizeChar(char);
    if (mapped) builder.push(mapped);
  }
  return builder.join("");
}

function buildNormalizedMapping(text: string) {
  const normalizedChars: string[] = [];
  const indexMap: number[] = [];

  let i = 0;
  for (const char of text) {
    const normalized = normalizeChar(char);
    if (normalized) {
      for (const c of normalized) {
        normalizedChars.push(c);
        indexMap.push(i);
      }
    }
    i++;
  }

  return { normalizedText: normalizedChars.join(""), indexMap };
}

function normalizeChar(char: string): string {
  switch (char) {
    case "\r":
    case "\u200B":
    case "\uFEFF":
      return "";
    case "\n":
    case "\t":
    case "\u00A0":
    case "\u2028":
    case "\u2029":
      return " ";
    case "\u201C":
    case "\u201D":
      return '"';
    case "\u2018":
    case "\u2019":
      return "'";
    case "\u2014":
    case "\u2013":
      return "-";
    case "\u2026":
      return "...";
    default:
      return char;
  }
}
