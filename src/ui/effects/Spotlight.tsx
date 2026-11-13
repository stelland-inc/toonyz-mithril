import { cn } from '../lib/cn';

/**
 * Aceternity-style spotlight: a soft violet light cone that sweeps in once.
 * Pure SVG + CSS (no JS). Place inside a `relative overflow-hidden` parent.
 */
export function Spotlight({ className, fill = 'rgb(168 147 255)' }: { className?: string; fill?: string }) {
  return (
    <svg
      aria-hidden
      viewBox="0 0 3787 2842"
      fill="none"
      className={cn(
        'pointer-events-none absolute left-0 top-0 z-0 h-[169%] w-[138%] opacity-0 lg:w-[84%]',
        'animate-m-spotlight motion-reduce:animate-none motion-reduce:opacity-100',
        className,
      )}
    >
      <g filter="url(#m-spotlight-blur)">
        <ellipse
          cx="1924.71"
          cy="273.501"
          rx="1924.71"
          ry="273.501"
          transform="matrix(-0.822377 -0.568943 -0.568943 0.822377 3631.88 2291.09)"
          fill={fill}
          fillOpacity="0.21"
        />
      </g>
      <defs>
        <filter id="m-spotlight-blur" x="0.860352" y="0.838989" width="3785.16" height="2840.26" filterUnits="userSpaceOnUse" colorInterpolationFilters="sRGB">
          <feFlood floodOpacity="0" result="BackgroundImageFix" />
          <feBlend mode="normal" in="SourceGraphic" in2="BackgroundImageFix" result="shape" />
          <feGaussianBlur stdDeviation="151" result="effect1_foregroundBlur" />
        </filter>
      </defs>
    </svg>
  );
}
