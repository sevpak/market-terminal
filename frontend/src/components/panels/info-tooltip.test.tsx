import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { DetailsTooltip } from './info-tooltip';

(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('DetailsTooltip', () => {
  it('reveals details on click and closes on Escape', () => {
    const container = document.createElement('div');
    document.body.append(container);
    const root = createRoot(container);

    act(() => {
      root.render(
        <DetailsTooltip>
          <span>feed quality</span>
        </DetailsTooltip>,
      );
    });

    const button = container.querySelector('button') as HTMLButtonElement;
    expect(button.getAttribute('aria-expanded')).toBe('false');
    // Portalled to document.body (Task 5), not a descendant of container.
    expect(document.body.querySelector('[role="dialog"]')).toBeNull();

    act(() => button.click());
    expect(button.getAttribute('aria-expanded')).toBe('true');
    expect(document.body.querySelector('[role="dialog"]')?.textContent).toContain('feed quality');

    act(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    });
    expect(button.getAttribute('aria-expanded')).toBe('false');
    expect(document.body.querySelector('[role="dialog"]')).toBeNull();

    act(() => root.unmount());
    container.remove();
  });
});
