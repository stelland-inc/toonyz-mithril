// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import ImageModelField, { SwitchToNanoBanana } from './ImageModelField';

const models = { default: 'seedream', seedream: true, frameUsd: { seedream: 0.07, seedream_5_5: 0.13, nano_banana: 0.17, openai: 0.1 } };
const show = (ui: React.ReactElement) => render(<LanguageProvider>{ui}</LanguageProvider>);

describe('ImageModelField (#1200)', () => {
  it('shows the server default until the person picks, then saves the pick', () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    show(<ImageModelField models={models} onSave={onSave} />);
    const select = screen.getByRole('combobox') as HTMLSelectElement;
    expect(select.value).toBe('seedream');
    fireEvent.change(select, { target: { value: 'nano_banana' } });
    expect(onSave).toHaveBeenCalledWith('nano_banana');
  });

  it('offers Seedream 5.5 beside 4.5, and saves it', () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    show(<ImageModelField models={models} onSave={onSave} />);
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['Seedream 4.5', 'Seedream 5.5', 'Nano Banana Pro']);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'seedream_5_5' } });
    expect(onSave).toHaveBeenCalledWith('seedream_5_5');
  });

  it('does not offer Seedream where the server has no key', () => {
    show(<ImageModelField models={{ ...models, default: 'nano_banana', seedream: false }} onSave={vi.fn()} />);
    expect(screen.getAllByRole('option').map((o) => (o as HTMLOptionElement).value)).toEqual(['nano_banana']);
  });

  it('offers GPT Image where the server has its key, and saves it', () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    show(<ImageModelField models={{ ...models, openai: true }} onSave={onSave} />);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'openai' } });
    expect(onSave).toHaveBeenCalledWith('openai');
  });

  // D4: the switch saves the choice and nothing else; it takes no draw callback, so it cannot start a second draw.
  it.each(['seedream', 'seedream_5_5', 'openai'])('after a failed %s draw, only saves the choice', (current) => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const { rerender } = show(<SwitchToNanoBanana current={current} onSave={onSave} />);
    fireEvent.click(screen.getByTestId('rc3-switch-image-model'));
    expect(onSave.mock.calls).toEqual([['nano_banana']]);
    rerender(<LanguageProvider><SwitchToNanoBanana current="nano_banana" onSave={onSave} /></LanguageProvider>);
    expect(screen.queryByTestId('rc3-switch-image-model')).toBeNull();
  });
});
