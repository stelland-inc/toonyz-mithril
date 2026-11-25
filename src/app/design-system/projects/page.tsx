import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { Suspense } from 'react';
import ProjectsPreview from '@/ui/preview/ProjectsPreview';

export const metadata: Metadata = {
  title: 'Projects preview · Mithril',
  robots: { index: false, follow: false },
};

/** /projects with fixture data, for layout checks without a session. Not served in production builds. */
export default function ProjectsPreviewPage() {
  if (process.env.NODE_ENV === 'production') notFound();
  return (
    <Suspense>
      <ProjectsPreview />
    </Suspense>
  );
}
