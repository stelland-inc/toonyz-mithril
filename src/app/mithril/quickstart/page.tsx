import { MithrilAuthGate } from '@/components/Mithril/auth';
import MithrilProjectLoader from '@/components/Mithril/MithrilProjectLoader';
import QuickstartIngest from '@/components/Mithril/Studio/QuickstartIngest';
import { Suspense } from 'react';

interface MithrilQuickstartPageProps {
  searchParams: Promise<{ project?: string }>;
}

const MithrilQuickstartPage = async ({ searchParams }: MithrilQuickstartPageProps) => {
  const params = await searchParams;

  return (
    <MithrilAuthGate>
      <Suspense fallback={<div className="p-8">Loading...</div>}>
        <MithrilProjectLoader projectId={params.project}>
          <QuickstartIngest />
        </MithrilProjectLoader>
      </Suspense>
    </MithrilAuthGate>
  );
};

export default MithrilQuickstartPage;
