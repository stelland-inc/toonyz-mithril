import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { Suspense } from 'react';
import StudioPreview from '@/ui/preview/StudioPreview';

export const metadata: Metadata = {
  title: 'Studio preview · Mithril',
  robots: { index: false, follow: false },
};

/** The studio frame with fixture data, for layout checks without a session or Firestore. Not served in production builds. */
export default function StudioPreviewPage() {
  if (process.env.NODE_ENV === 'production') notFound();
  return (
    <Suspense>
      <StudioPreview />
    </Suspense>
  );
}
