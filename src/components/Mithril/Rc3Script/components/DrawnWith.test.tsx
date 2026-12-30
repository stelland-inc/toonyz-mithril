// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { DrawnWith } from './DrawnWith';

afterEach(cleanup);

it.each([
  ['gpt-image-2.6-sunburst', 'GPT Image 2.6'],
  ['gemini-3-pro-image', 'Nano Banana Pro'],
  ['seedream-4-5-251128', 'Seedream 4.5'],
  ['dola-seedream-5-5-261028', 'Seedream 5.5'],
  ['imagen-9', 'imagen-9'],
])('names %s as %s (#1200)', (model, name) => {
  const { container } = render(<LanguageProvider><DrawnWith model={model} /></LanguageProvider>);
  expect(container.textContent).toContain(name);
});

it('says nothing for a picture whose model was not kept', () => {
  const { container } = render(<LanguageProvider><DrawnWith /></LanguageProvider>);
  expect(container.textContent).toBe('');
});
