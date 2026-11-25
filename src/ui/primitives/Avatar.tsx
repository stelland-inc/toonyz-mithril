import Image from 'next/image';
import { cn } from '../lib/cn';

type AvatarProps = {
  /** Display name; used for initials and the accessible label. */
  name: string;
  src?: string;
  size?: 'sm' | 'md' | 'lg';
  className?: string;
};

const SIZES = { sm: 'size-7 text-[11px]', md: 'size-9 text-small', lg: 'size-12 text-body' } as const;
const PIXELS = { sm: 28, md: 36, lg: 48 } as const;

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  const first = Array.from(parts[0])[0] ?? '';
  const last = parts.length > 1 ? Array.from(parts[parts.length - 1])[0] ?? '' : '';
  return (first + last).toUpperCase();
}

export function Avatar({ name, src, size = 'md', className }: AvatarProps) {
  return (
    <span
      role="img"
      aria-label={name}
      className={cn(
        'relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-brand-gradient font-semibold text-white ring-1 ring-line-strong',
        SIZES[size],
        className,
      )}
    >
      {src ? (
        <Image src={src} alt="" width={PIXELS[size]} height={PIXELS[size]} unoptimized className="size-full object-cover" />
      ) : (
        <span aria-hidden>{initials(name)}</span>
      )}
    </span>
  );
}
