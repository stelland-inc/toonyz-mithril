'use client';

import { useState } from 'react';

import { useLanguage } from '@/contexts/LanguageContext';
import { Button, Field, Input } from '@/ui';

interface Props {
  /** The project's saved `rc3ArtStyle`; "" when not set. */
  saved: string;
  /** The style sheets are drawn with today (`sheets.styleText`), shown until the PD types. */
  effective: string;
  onSave: (text: string) => Promise<void>;
}

/** #1156: the project's RC3 drawing style, used for sheets and new storyboards. Saved only on Apply. */
export default function ArtStyleField({ saved, effective, onSave }: Props) {
  const { t } = useLanguage();
  const [typed, setTyped] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const text = typed ?? effective;

  const apply = async () => {
    setSaving(true);
    setFailed(false);
    try {
      await onSave(text);
      setTyped(null);
    } catch (err) {
      console.error('Failed to save the drawing style:', err);
      setFailed(true);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <Field label={t('rc3_sheets_art_style')} className="min-w-0 flex-1">
          <Input
            className="h-10 px-3.5 text-small"
            value={text}
            disabled={saving}
            onChange={(event) => setTyped(event.target.value)}
          />
        </Field>
        <Button
          variant="secondary"
          className="h-10"
          onClick={() => void apply()}
          loading={saving}
          disabled={saving || text.trim() === saved.trim()}
          data-testid="rc3-art-style-apply"
        >
          {t('rc3_sheets_art_style_apply')}
        </Button>
      </div>
      <p className="text-xs leading-relaxed text-ink-subtle">{t('rc3_sheets_art_style_hint')}</p>
      {failed && (
        <p role="alert" className="text-xs text-status-failed">
          {t('rc3_sheets_art_style_failed')}
        </p>
      )}
    </div>
  );
}
