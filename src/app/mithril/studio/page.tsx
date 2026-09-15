import { redirect } from 'next/navigation';
import { MithrilAuthGate } from '@/components/Mithril/auth';
import Home from '@/components/Mithril/Home/Home';
import { Suspense } from 'react';

interface MithrilStudioPageProps {
    searchParams: Promise<{ project?: string; stage?: string }>;
}

/**
 * Simple mode's old front door.
 *
 * The GuidedFlow stepper this route used to render is gone — simple mode is now
 * the main stepper with fewer numbered steps, entered through /mithril/quickstart
 * (trailer) or /mithril/video (novel), so an open project belongs on /mithril.
 * The redirect is kept rather than deleting the route because links and
 * bookmarks of the form /mithril/studio?project=… are already in the wild.
 *
 * With no project id this still renders the output gallery, which has no other
 * home: the marketing homepage covers the landing half of Home, not the gallery.
 */
const MithrilStudioPage = async ({ searchParams }: MithrilStudioPageProps) => {
    const params = await searchParams;
    const projectId = params.project;

    if (projectId) {
        const stage = params.stage ? `&stage=${encodeURIComponent(params.stage)}` : '';
        redirect(`/mithril?project=${encodeURIComponent(projectId)}${stage}`);
    }

    return (
        <MithrilAuthGate>
            <Suspense fallback={<div className="p-8">Loading...</div>}>
                <Home />
            </Suspense>
        </MithrilAuthGate>
    );
};

export default MithrilStudioPage;
