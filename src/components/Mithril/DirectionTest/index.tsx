'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { useMithrilAuth } from '../auth';
import DirectionTestForm from './DirectionTestForm';
import TryList from './TryList';

export default function DirectionTest() {
  const { t } = useLanguage();
  const { user, isAdmin } = useMithrilAuth();

  if (!user) return null;

  return (
    <main className="mx-auto max-w-3xl space-y-8 p-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-bold">{t('direction_test_title')}</h1>
        <p className="text-sm text-gray-400">{t('direction_test_intro')}</p>
      </header>
      <DirectionTestForm />
      <TryList userId={user.id} isAdmin={isAdmin} />
    </main>
  );
}
