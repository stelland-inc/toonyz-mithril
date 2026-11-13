import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { Suspense } from 'react';
import NewProjectPreview from '@/ui/preview/NewProjectPreview';

export const metadata: Metadata = {
  title: 'New project preview · Mithril',
  robots: { index: false, follow: false },
};

/** The New Project page under a preview account. Not served in production builds. */
export default function NewProjectPreviewPage() {
  if (process.env.NODE_ENV === 'production') notFound();
  return (
    <Suspense>
      <NewProjectPreview />
    </Suspense>
  );
}
