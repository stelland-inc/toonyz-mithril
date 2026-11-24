import { cn } from '../lib/cn';

/**
 * Aceternity-style aurora: slow-drifting violet/indigo light bands behind
 * content. CSS-only (two layered gradients + blur), masked toward one corner.
 */
export function Aurora({ className, intensity = 'md' }: { className?: string; intensity?: 'sm' | 'md' }) {
  return (
    <div aria-hidden className={cn('pointer-events-none absolute inset-0 overflow-hidden', className)}>
      <div
        className={cn(
          'absolute -inset-[10px] animate-m-aurora blur-[10px] will-change-transform motion-reduce:animate-none',
          '[mask-image:radial-gradient(ellipse_at_100%_0%,black_10%,transparent_70%)]',
          intensity === 'sm' ? 'opacity-30' : 'opacity-50',
        )}
        style={{
          backgroundImage: [
            'repeating-linear-gradient(100deg, rgb(11 9 18) 0%, rgb(11 9 18) 7%, transparent 10%, transparent 12%, rgb(11 9 18) 16%)',
            'repeating-linear-gradient(100deg, rgb(124 92 255) 10%, rgb(109 40 217) 15%, rgb(168 147 255) 20%, rgb(79 70 229) 25%, rgb(139 108 255) 30%)',
          ].join(','),
          backgroundSize: '300%, 200%',
          backgroundPosition: '50% 50%, 50% 50%',
        }}
      />
    </div>
  );
}
