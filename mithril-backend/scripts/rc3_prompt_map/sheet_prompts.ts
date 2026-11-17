/**
 * RC3 prompt map helper: renders the stage 41 sheet prompts from the live frontend builders
 * with `{placeholder}` arguments and prints them as JSON on stdout.
 *
 * Run by `python -m scripts.rc3_prompt_map` (via `npx tsx`); not meant to be run by hand.
 * `PropDesigner/types.ts` has no imports, so it loads without React or Firebase.
 */
import {
  getCharacterDesignSheetPrompt,
  getObjectDesignSheetPrompt,
} from "../../../src/components/Mithril/PropDesigner/types";

const prop = { name: "{name}", description: "{description}" };

const out = {
  character: getCharacterDesignSheetPrompt(prop, "{genre}", "{style}", false),
  characterWithAnchor: getCharacterDesignSheetPrompt(prop, "{genre}", "{style}", true),
  object: getObjectDesignSheetPrompt(prop, "{genre}", "{style}"),
};

process.stdout.write(JSON.stringify(out));
