// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { NativeSelect } from '../NativeSelect';

afterEach(cleanup);

describe('NativeSelect', () => {
  it("draws one chevron: its own icon, never flowbite's background chevron as well", () => {
    const { container } = render(
      <NativeSelect defaultValue="a">
        <option value="a">A</option>
      </NativeSelect>,
    );
    // flowbite's base style puts a chevron image on every `select:not([size])`; the select clears it.
    expect(container.querySelector('select')!.className).toContain('!bg-none');
    expect(container.querySelectorAll('svg')).toHaveLength(1);
  });
});
