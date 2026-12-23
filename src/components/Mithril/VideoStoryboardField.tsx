'use client';

import { Checkbox } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { useRc3Config } from '@/lib/rc3/useRc3Config';

/** #1186 R25: the project's switch, shown only while the service switch is on. */
export default function VideoStoryboardField({
  checked,
  onChange,
  disabled,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  const { t } = useLanguage();
  if (useRc3Config()?.videoStoryboard !== true) return null;
  return (
    <label className="flex items-start gap-3">
      <Checkbox checked={checked} onChange={(e) => onChange(e.target.checked)} disabled={disabled} wrapperClassName="mt-0.5" />
      <span className="grid gap-1">
        <span className="text-small font-medium text-ink-muted">{t('mithril_project_video_storyboard')}</span>
        <span className="text-small text-ink-subtle">{t('mithril_project_video_storyboard_hint')}</span>
      </span>
    </label>
  );
}
