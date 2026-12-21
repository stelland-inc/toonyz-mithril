'use client';

import { useEffect, useState } from 'react';
import { useLanguage } from '@/contexts/LanguageContext';
import { subscribeToDirectionTestJobs } from '../services/firestore/directionTest';
import type { JobQueueDocument } from '../services/firestore/jobQueue';
import TryCard from './TryCard';

interface TryListProps {
  userId: string;
  isAdmin: boolean;
}

export default function TryList({ userId, isAdmin }: TryListProps) {
  const { t } = useLanguage();
  const [jobs, setJobs] = useState<JobQueueDocument[]>([]);
  const [stopped, setStopped] = useState(false);

  useEffect(() => {
    setStopped(false);
    const unsubscribe = subscribeToDirectionTestJobs(isAdmin ? null : userId, setJobs, () => setStopped(true));
    return () => unsubscribe();
  }, [userId, isAdmin]);

  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">{t(isAdmin ? 'direction_test_all_tries' : 'direction_test_my_tries')}</h2>
      {stopped ? (
        <div role="alert" className="alert alert-warning text-sm" data-testid="try-list-stopped">
          <span>{t('direction_test_list_stopped')}</span>
        </div>
      ) : null}
      {jobs.length === 0 ? (
        <p className="text-sm text-gray-400">{t('direction_test_empty')}</p>
      ) : (
        <ul className="space-y-3">
          {jobs.map((job) => (
            <TryCard key={job.id} job={job} showAuthorFor={isAdmin ? userId : undefined} />
          ))}
        </ul>
      )}
    </section>
  );
}
