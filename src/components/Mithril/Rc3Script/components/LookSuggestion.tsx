'use client';

import { useState } from 'react';
import { Loader2, Scissors } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import type { TranslationKey } from '@/lib/i18n';
import type { Rc3LookSuggestion } from '../utils/sheetPrompt';

const REASON_KEYS: Record<Rc3LookSuggestion['parts'][number]['reason'], TranslationKey> = {
  personality: 'rc3_sheets_look_reason_personality',
  scene: 'rc3_sheets_look_reason_scene',
  hiddenFace: 'rc3_sheets_look_reason_hidden_face',
};

/** The description cut into the text that stays and the parts suggested, in order (each part is found after the last). */
function piecesOf(suggestion: Rc3LookSuggestion): Array<{ text: string; out: boolean }> {
  const pieces: Array<{ text: string; out: boolean }> = [];
  let at = 0;
  for (const { part } of suggestion.parts) {
    const found = suggestion.from.indexOf(part, at);
    if (found < 0) continue;
    if (found > at) pieces.push({ text: suggestion.from.slice(at, found), out: false });
    pieces.push({ text: part, out: true });
    at = found + part.length;
  }
  if (at < suggestion.from.length) pieces.push({ text: suggestion.from.slice(at), out: false });
  return pieces;
}

/**
 * Step 3 M0 (S3-004b CP4.2, owner decision O-11): the prompt guard's suggestion for a character's story description.
 * The description is shown with the suggested parts struck through, each with why it was suggested; the PD leaves
 * them out (the description is saved without them, as the PD's own edit) or keeps the text as it is. Until then the
 * drawing request is exactly as before.
 */
export function LookSuggestion({
  rowId,
  suggestion,
  disabled,
  onAccept,
  onKeep,
}: {
  rowId: string;
  suggestion: Rc3LookSuggestion;
  disabled: boolean;
  onAccept: () => Promise<void>;
  onKeep: () => Promise<void>;
}) {
  const { t } = useLanguage();
  const [pending, setPending] = useState<'accept' | 'keep' | null>(null);
  const run = (which: 'accept' | 'keep', work: () => Promise<void>) => {
    setPending(which);
    void work().finally(() => setPending(null));
  };
  const titleId = `look-suggestion-title-${rowId}`;
  const busy = disabled || pending !== null;

  return (
    <section
      aria-labelledby={titleId}
      className="space-y-3 rounded-2xl border border-line bg-white/[0.02] p-4"
      data-testid={`look-suggestion-${rowId}`}
    >
      <div className="flex items-start gap-2.5">
        <span aria-hidden className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-status-draft/15 text-status-draft [&_svg]:size-3.5">
          <Scissors />
        </span>
        <div className="min-w-0 space-y-1">
          <h3 id={titleId} className="text-small font-semibold text-ink">
            {t('rc3_sheets_look_suggestion_title')}
          </h3>
          <p className="text-[12px] leading-relaxed text-ink-muted">{t('rc3_sheets_look_suggestion_body')}</p>
        </div>
      </div>

      <p
        className="whitespace-pre-wrap break-words rounded-xl bg-black/20 px-3 py-2.5 text-small leading-relaxed text-ink"
        data-testid={`look-suggestion-preview-${rowId}`}
      >
        {piecesOf(suggestion).map((piece, i) =>
          piece.out ? (
            <del
              key={i}
              className="rounded bg-status-draft/10 px-0.5 text-status-draft line-through decoration-status-draft/80 decoration-2"
            >
              <span className="sr-only">{t('rc3_sheets_look_suggestion_marked')} </span>
              {piece.text}
            </del>
          ) : (
            <span key={i}>{piece.text}</span>
          )
        )}
      </p>

      <ul className="flex flex-wrap gap-1.5" data-testid={`look-suggestion-parts-${rowId}`}>
        {suggestion.parts.map((p, i) => (
          <li
            key={`${i}:${p.part}`}
            className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-line px-2.5 py-0.5 text-[11px] text-ink-muted"
          >
            <span className="font-semibold text-status-draft">{t(REASON_KEYS[p.reason])}</span>
            <span className="min-w-0 truncate">{p.part}</span>
          </li>
        ))}
      </ul>

      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          className="gap-1.5"
          disabled={busy}
          data-testid={`look-suggestion-accept-${rowId}`}
          onClick={() => run('accept', onAccept)}
        >
          {pending === 'accept' && <Loader2 aria-hidden className="size-3.5 animate-spin" />}
          {t('rc3_sheets_look_suggestion_accept')}
        </Button>
        <Button
          size="sm"
          variant="outline"
          className="gap-1.5"
          disabled={busy}
          data-testid={`look-suggestion-keep-${rowId}`}
          onClick={() => run('keep', onKeep)}
        >
          {pending === 'keep' && <Loader2 aria-hidden className="size-3.5 animate-spin" />}
          {t('rc3_sheets_look_suggestion_keep')}
        </Button>
      </div>
      <p className="text-[11px] leading-snug text-ink-subtle">{t('rc3_sheets_look_suggestion_note')}</p>
    </section>
  );
}
