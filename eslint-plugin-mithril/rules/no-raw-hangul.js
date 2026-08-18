'use strict';

/**
 * Ban raw Korean in Mithril component source (issue #756, epic #745).
 *
 * The reason ~675 strings were never localized is that nothing failed when a developer
 * typed a literal straight into JSX. #746 makes a *wrong* key fail at `tsc`; this rule
 * makes an *absent* key fail at lint.
 *
 * Deliberately narrow about what it exempts. Three cases are never user-facing and are
 * skipped automatically:
 *
 *   1. Comments — never visited, the rule only walks string/JSX nodes.
 *   2. Regex — a `/[가-힣]/` literal, and any string or template passed to `new RegExp`.
 *      `가-힣` there is a character range, not copy.
 *   3. Asset paths — `/samples/내 딸이 검술천재.txt`. The Korean is part of a filename on disk.
 *
 * Everything else reports, including CSV/XLSX column-header aliases and data-payload
 * suffixes. Those are non-UI too, but recognising them takes a heuristic that would
 * eventually swallow a real label, so they take an explicit `eslint-disable-next-line`
 * (or a disable/enable block around a column map) instead.
 */

/** Syllables, plus conjoining and compatibility jamo (`ㄱ`, `ㅏ` appear on their own in UI copy). */
const HANGUL = /[가-힣ᄀ-ᇿ㄰-㆏]/;

const PATH_PREFIX = /^(?:\.{0,2}\/|https?:\/\/|data:|blob:)/;
const FILE_EXTENSION = /\.(?:txt|csv|tsv|json|xlsx?|webp|jpe?g|png|gif|svg|mp4|webm|mov|mp3|wav|zip|pdf)$/i;

function isAssetPath(value) {
  const trimmed = value.trim();
  return PATH_PREFIX.test(trimmed) || FILE_EXTENSION.test(trimmed);
}

/** True when `ancestors` puts the node inside `new RegExp(...)` / `RegExp(...)`. */
function isRegExpArgument(ancestors) {
  return ancestors.some((ancestor) => {
    if (ancestor.type !== 'NewExpression' && ancestor.type !== 'CallExpression') return false;
    return ancestor.callee && ancestor.callee.type === 'Identifier' && ancestor.callee.name === 'RegExp';
  });
}

module.exports = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Disallow raw Korean string literals and JSX text in Mithril components; user-facing copy belongs in public/translations.csv',
      recommended: false,
    },
    schema: [],
    messages: {
      rawHangul:
        'Raw Korean in a Mithril component: {{text}}. Add a key to public/translations.csv, run `npm run i18n:generate`, and render it with `t("key")`. If this string is not user-facing UI, add an `eslint-disable-next-line mithril/no-raw-hangul` comment saying why.',
    },
  },

  create(context) {
    const sourceCode = context.sourceCode ?? context.getSourceCode();
    /** `sourceCode.getAncestors` landed in ESLint 8.38; `context.getAncestors` goes away in v9. */
    const ancestorsOf = (node) =>
      typeof sourceCode.getAncestors === 'function' ? sourceCode.getAncestors(node) : context.getAncestors();

    /** Trimmed one-line excerpt, so the message stays readable on a 40-line prompt block. */
    function excerpt(value) {
      const oneLine = value.replace(/\s+/g, ' ').trim();
      return oneLine.length > 40 ? `"${oneLine.slice(0, 40)}…"` : `"${oneLine}"`;
    }

    function report(node, value) {
      context.report({ node, messageId: 'rawHangul', data: { text: excerpt(value) } });
    }

    return {
      Literal(node) {
        // A regex literal — `/[^a-zA-Z0-9가-힣]/` is a character range, not copy.
        if (node.regex) return;
        if (typeof node.value !== 'string') return;
        if (!HANGUL.test(node.value)) return;
        if (isAssetPath(node.value)) return;
        if (isRegExpArgument(ancestorsOf(node))) return;
        report(node, node.value);
      },

      TemplateElement(node) {
        const value = node.value.cooked ?? node.value.raw;
        if (!value || !HANGUL.test(value)) return;
        if (isAssetPath(value)) return;
        if (isRegExpArgument(ancestorsOf(node))) return;
        report(node, value);
      },

      JSXText(node) {
        if (!HANGUL.test(node.value)) return;
        report(node, node.value);
      },
    };
  },
};
