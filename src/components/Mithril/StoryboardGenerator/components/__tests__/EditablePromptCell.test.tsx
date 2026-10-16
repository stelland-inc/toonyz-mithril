// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

vi.mock('../../../../../contexts/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: string) => key }),
}));
vi.mock('../../../hooks/useTranslateOnSave', () => ({
  useTranslateOnSave: () => ({ save: vi.fn(), isTranslating: false }),
}));

import EditablePromptCell from '../EditablePromptCell';

afterEach(cleanup);

describe('EditablePromptCell disabled', () => {
  it('shows the pencil by default', () => {
    render(<EditablePromptCell value="a prompt" originalValue={null} onSave={vi.fn()} />);
    expect(screen.getByTitle('storyboard_edit_button')).toBeTruthy();
  });

  it('hides the pencil and renders the hint as a tooltip when disabled', () => {
    const { container } = render(
      <EditablePromptCell value="a prompt" originalValue={null} onSave={vi.fn()} disabled disabledHint="locked now" />
    );
    expect(screen.queryByTitle('storyboard_edit_button')).toBeNull();
    expect(container.querySelector('[title="locked now"]')).toBeTruthy();
  });

  it('blocks Save but keeps the draft when a lock arrives mid-edit', () => {
    const onSave = vi.fn();
    const { rerender } = render(<EditablePromptCell value="a prompt" originalValue={null} onSave={onSave} />);
    fireEvent.click(screen.getByTitle('storyboard_edit_button'));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'my draft' } });

    rerender(<EditablePromptCell value="a prompt" originalValue={null} onSave={onSave} disabled disabledHint="locked now" />);

    const save = screen.getByTitle('storyboard_edit_save_hint') as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter', ctrlKey: true });
    expect(onSave).not.toHaveBeenCalled();
    expect((screen.getByRole('textbox') as HTMLTextAreaElement).value).toBe('my draft');
    expect(screen.getByText('locked now')).toBeTruthy();
  });
});
