import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import ToastsPreview from '@/ui/preview/ToastsPreview';

export const metadata: Metadata = { title: 'Toasts preview · Mithril', robots: { index: false, follow: false } };

/** Toast playground. Not served in production builds. */
export default function ToastsPreviewPage() {
  if (process.env.NODE_ENV === 'production') notFound();
  return <ToastsPreview />;
}
