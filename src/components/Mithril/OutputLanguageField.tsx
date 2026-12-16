"use client";

import { SegmentedControl } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import type { OutputLanguage } from '@/lib/rc3/outputLanguage';

// A language's own name, the same in every UI language (#1122, spec §4).
const OPTIONS: ReadonlyArray<{ value: OutputLanguage; label: string }> = [
  // eslint-disable-next-line mithril/no-raw-hangul -- a language's own name, not copy to translate
  { value: 'ko', label: '한국어' },
  { value: 'en', label: 'English' },
];

interface OutputLanguageFieldProps {
  value: OutputLanguage;
  onChange: (value: OutputLanguage) => void;
  disabled?: boolean;
  /** Without its own title and hint, for a section that already shows them. */
  bare?: boolean;
}

/** Which language the AI writes in, for an RC3 project (#1122). */
export default function OutputLanguageField({ value, onChange, disabled, bare = false }: OutputLanguageFieldProps) {
  const { t } = useLanguage();
  return (
    <fieldset disabled={disabled} className="flex min-w-0 flex-col items-start gap-2 disabled:opacity-60">
      {!bare && <p className="text-small font-medium text-ink-muted">{t('mithril_project_output_language')}</p>}
      <SegmentedControl
        size="sm"
        label={t('mithril_project_output_language')}
        value={value}
        onChange={onChange}
        options={OPTIONS}
      />
      {!bare && <p className="text-small text-ink-subtle">{t('mithril_project_output_language_hint')}</p>}
    </fieldset>
  );
}
