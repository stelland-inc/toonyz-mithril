import { MithrilAuthGate } from '@/components/Mithril/auth';
import MithrilProjectLoader from '@/components/Mithril/MithrilProjectLoader';
import QuickstartIngest from '@/components/Mithril/Studio/QuickstartIngest';
import QuickstartGate from '@/components/Mithril/Studio/QuickstartGate';
import { Suspense } from 'react';

interface MithrilQuickstartPageProps {
  // Next.js 14.2's App Router passes searchParams as a plain object (this became
  // a Promise only in Next 15) — matches the actual runtime version in package.json.
  searchParams: { project?: string };
}

const MithrilQuickstartPage = ({ searchParams }: MithrilQuickstartPageProps) => {
  const params = searchParams;

  return (
    <MithrilAuthGate>
      <Suspense fallback={<div className="p-8">Loading...</div>}>
        <MithrilProjectLoader projectId={params.project}>
          {/* #991: RC3 projects have no auto chain; the gate sends them to the stepper. */}
          <QuickstartGate>
            <QuickstartIngest />
          </QuickstartGate>
        </MithrilProjectLoader>
      </Suspense>
    </MithrilAuthGate>
  );
};

export default MithrilQuickstartPage;
