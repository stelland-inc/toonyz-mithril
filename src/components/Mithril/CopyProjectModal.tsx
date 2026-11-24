"use client";

import { useEffect, useState } from 'react';
import { Copy } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle, Field, Input } from '@/ui';
import type { ProjectMetadata } from './services/firestore';

interface CopyProjectModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  project: ProjectMetadata | null;
  loading: boolean;
  onConfirm: (name: string) => Promise<void>;
}

export default function CopyProjectModal({
  open,
  onOpenChange,
  project,
  loading,
  onConfirm,
}: CopyProjectModalProps) {
  const { t } = useLanguage();
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (project) {
      setName(`${project.name} - Copy`);
      setError(null);
    }
  }, [project]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();

    if (!name.trim()) {
      setError(t('mithril_projects_name_required'));
      return;
    }

    setError(null);
    await onConfirm(name.trim());
  }

  function handleClose() {
    if (!loading) {
      setName(project ? `${project.name} - Copy` : '');
      setError(null);
      onOpenChange(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent size="sm" closeLabel={loading ? undefined : t('mithril_projects_close')} className="font-ui">
        <span aria-hidden className="mb-5 flex size-12 items-center justify-center rounded-2xl bg-brand-soft text-brand-strong [&_svg]:size-[22px]">
          <Copy />
        </span>
        <DialogTitle>{t('mithril_projects_copy_title')}</DialogTitle>
        <DialogDescription>{t('mithril_projects_copy_body')}</DialogDescription>

        <form onSubmit={handleSubmit} className="mt-6">
          <Field label={t('mithril_projects_copy_name')} error={error ?? undefined}>
            <Input
              placeholder={t('mithril_projects_copy_placeholder')}
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={loading}
              autoFocus
            />
          </Field>

          <div className="mt-7 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
            <Button type="button" variant="secondary" onClick={handleClose} disabled={loading}>
              {t('mithril_projects_cancel')}
            </Button>
            <Button type="submit" loading={loading} disabled={loading || !name.trim()}>
              {loading ? t('mithril_projects_copying') : t('mithril_projects_copy_confirm')}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
