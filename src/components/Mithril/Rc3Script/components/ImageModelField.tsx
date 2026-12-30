'use client';

import { useState } from 'react';

import { useLanguage } from '@/contexts/LanguageContext';
import { useRc3Config, type Rc3ServerConfig } from '@/lib/rc3/useRc3Config';
import { Button, Field, NativeSelect } from '@/ui';
import { useImageModelSetting } from '../../MithrilContext';
import { IMAGE_MODEL_NAMES } from './DrawnWith';
import type { ImageModelChoice } from '../../services/firestore/types';

interface Props {
  /** The project's saved choice; missing until the person picks. */
  saved?: ImageModelChoice;
  models: NonNullable<Rc3ServerConfig['imageModels']>;
  onSave: (choice: ImageModelChoice) => Promise<void>;
}

/** #1200: who draws this project's pictures. */
export default function ImageModelField({ saved, models, onSave }: Props) {
  const { t } = useLanguage();
  const [failed, setFailed] = useState(false);
  const value = saved ?? models.default;

  const pick = async (choice: ImageModelChoice) => {
    setFailed(false);
    try {
      await onSave(choice);
    } catch (err) {
      console.error('Failed to save the image model:', err);
      setFailed(true);
    }
  };

  return (
    <div className="space-y-2">
      <Field label={t('rc3_image_model')} className="max-w-xs">
        <NativeSelect value={value} onChange={(event) => void pick(event.target.value as ImageModelChoice)}>
          {(models.seedream || value === 'seedream') && <option value="seedream">{IMAGE_MODEL_NAMES.seedream}</option>}
          {(models.seedream || value === 'seedream_5_5') && (
            <option value="seedream_5_5">{IMAGE_MODEL_NAMES.seedream_5_5}</option>
          )}
          <option value="nano_banana">{IMAGE_MODEL_NAMES.nano_banana}</option>
          {(models.openai || value === 'openai') && <option value="openai">{IMAGE_MODEL_NAMES.openai}</option>}
        </NativeSelect>
      </Field>
      <p className="text-xs leading-relaxed text-ink-subtle">{t('rc3_image_model_hint')}</p>
      {failed && (
        <p role="alert" className="text-xs text-status-failed">
          {t('rc3_sheets_art_style_failed')}
        </p>
      )}
    </div>
  );
}

/** #1200 D4: offered beside a failed Seedream or GPT Image draw. It saves the choice only; the person draws again. */
export function SwitchToNanoBanana({ current, onSave }: { current?: string; onSave: Props['onSave'] }) {
  const { t } = useLanguage();
  if (current !== 'seedream' && current !== 'seedream_5_5' && current !== 'openai') return null;
  return (
    <Button
      variant="secondary"
      size="sm"
      data-testid="rc3-switch-image-model"
      onClick={() => void onSave('nano_banana').catch((err) => console.error('Failed to save the image model:', err))}
    >
      {t('rc3_image_model_switch')}
    </Button>
  );
}

/** The same switch for a panel that shows a failed draw and does not hold the project's setting itself. */
export function SwitchAfterFailedDraw() {
  const { imageModel, saveImageModel } = useImageModelSetting();
  const config = useRc3Config();
  return <SwitchToNanoBanana current={imageModel ?? config?.imageModels?.default} onSave={saveImageModel} />;
}
