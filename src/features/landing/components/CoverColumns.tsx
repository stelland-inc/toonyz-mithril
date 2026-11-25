import Image from 'next/image';
import type { CSSProperties, HTMLAttributes } from 'react';
import { cn } from '@/ui';
import { COVERS } from '../data';

export type CoverColumn = {
  /** Indexes into COVERS, top to bottom. */
  covers: number[];
  /** Seconds for one full cycle; neighbours differ so the wall never moves as one block. */
  seconds: number;
  /** Drift down instead of up. */
  reverse?: boolean;
  /** Start part-way through the cycle (0–1) so columns are out of step. */
  offset?: number;
  className?: string;
};

/**
 * A wall of covers in columns drifting vertically, each at its own pace and
 * alternating direction (CSS animation; still under reduced motion).
 * Used behind the hero title and behind the closing call to action.
 */
export function CoverColumns({
  columns,
  sizes,
  className,
  ...props
}: { columns: CoverColumn[]; sizes: string } & HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={cn('flex gap-3', className)} {...props}>
      {columns.map((column, i) => (
        <div key={i} className={cn('relative min-w-0 flex-1 overflow-hidden', column.className)}>
          <div
            className="flex flex-col gap-3 will-change-transform animate-m-marquee-y motion-reduce:animate-none"
            style={
              {
                '--m-marquee-duration': `${column.seconds}s`,
                animationDirection: column.reverse ? 'reverse' : undefined,
                animationDelay: column.offset ? `-${column.offset * column.seconds}s` : undefined,
              } as CSSProperties
            }
          >
            {[...column.covers, ...column.covers].map((index, j) => (
              <div key={j} className="relative aspect-[3/4] w-full shrink-0 overflow-hidden rounded-2xl">
                <Image src={COVERS[index]} alt="" fill sizes={sizes} quality={50} className="object-cover" />
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
