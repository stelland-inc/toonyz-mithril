import GuidedFlow from '@/components/Mithril/Studio/GuidedFlow';
import { MithrilAuthGate } from '@/components/Mithril/auth';
import MithrilProjectLoader from '@/components/Mithril/MithrilProjectLoader';
import Home from '@/components/Mithril/Home/Home';
import { Suspense } from 'react';

interface MithrilStudioPageProps {
    searchParams: Promise<{ project?: string; stage?: string }>;
}

const MithrilStudioPage = async ({ searchParams }: MithrilStudioPageProps) => {
    const params = await searchParams;
    const projectId = params.project;

    return (
        <MithrilAuthGate>
            <Suspense fallback={<div className="p-8">Loading...</div>}>
                {projectId ? (
                    <MithrilProjectLoader projectId={projectId}>
                        <GuidedFlow />
                    </MithrilProjectLoader>
                ) : (
                    <Home />
                )}
            </Suspense>
        </MithrilAuthGate>
    );
};

export default MithrilStudioPage;
