'use client';

import { useToast } from '@/hooks/use-toast';
import { Button } from '@/ui';

/** /design-system/toasts — fire every kind of toast, a burst, and repeats. */
export default function ToastsPreview() {
  const { toast, clear } = useToast();
  const success = () => toast({ variant: 'success', title: 'Project duplicated', description: '"Episode 3 – Copy" is ready.' });
  const failed = () => toast({ variant: 'destructive', title: "Couldn't delete", description: 'The project could not be deleted. Please try again.' });
  const info = () => toast({ title: 'Rendering in the background', description: 'You can keep working; we will let you know when it is done.' });
  const burst = () => {
    for (let i = 0; i < 8; i++) {
      setTimeout(() => toast({ variant: (['success', 'destructive', 'default'] as const)[i % 3], title: `Notification ${i + 1}`, description: 'One of many, to try the stack.' }), i * 120);
    }
  };
  return (
    <main className="min-h-screen bg-canvas p-10 font-ui text-ink">
      <h1 className="font-display text-display-md">Toasts</h1>
      <div className="mt-8 flex flex-wrap gap-3">
        <Button onClick={success}>Success</Button>
        <Button variant="danger" onClick={failed}>Failed</Button>
        <Button variant="secondary" onClick={info}>Notice</Button>
        <Button variant="secondary" onClick={failed}>Same failure again</Button>
        <Button variant="secondary" onClick={burst}>Burst of 8</Button>
        <Button variant="ghost" onClick={clear}>Clear</Button>
      </div>
    </main>
  );
}
