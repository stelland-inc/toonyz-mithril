import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import DesignSystemPreview from '@/ui/preview/DesignSystemPreview';

export const metadata: Metadata = {
  title: 'Design system · Mithril',
  robots: { index: false, follow: false },
};

/** Developer reference for the new UI kit. Not served in production builds. */
export default function DesignSystemPage() {
  if (process.env.NODE_ENV === 'production') notFound();
  return <DesignSystemPreview />;
}
