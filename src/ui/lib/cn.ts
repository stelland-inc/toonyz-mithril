import { clsx, type ClassValue } from 'clsx';
import { extendTailwindMerge } from 'tailwind-merge';

/**
 * tailwind-merge only knows Tailwind's default scale. Without these groups it
 * would read `text-display-xl` as a text *color* and drop it next to `text-ink`,
 * or read `shadow-glow` as a shadow color. Keep in sync with tailwind.config.js.
 */
const twMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      'font-size': [
        { text: ['display-2xl', 'display-xl', 'display-lg', 'display-md', 'title-lg', 'title-md', 'body-lg', 'body', 'small', 'micro'] },
      ],
      shadow: [{ shadow: ['glow', 'glow-lg', 'card', 'overlay'] }],
      'bg-image': [{ bg: ['brand-gradient', 'scrim-b', 'scrim-r', 'sheen'] }],
      ease: [{ ease: ['out-expo'] }],
    },
  },
});

/** Join class names and let later Tailwind classes override earlier ones. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
