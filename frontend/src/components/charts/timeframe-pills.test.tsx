import { act, type ReactElement } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_ENABLED_TIMEFRAMES } from '@/lib/timeframe';
import { TimeframePills, splitTimeframeBuckets } from './timeframe-pills';

(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('splitTimeframeBuckets', () => {
  it('puts the default seven inline and leaves the overflow bucket empty', () => {
    expect(splitTimeframeBuckets(DEFAULT_ENABLED_TIMEFRAMES)).toEqual({
      inline: ['1H', '6H', '12H', '1D', '7D', '30D', 'ALL'],
      overflow: [],
    });
  });

  it('orders both buckets by TIMEFRAMES, not by the input array', () => {
    expect(splitTimeframeBuckets(['1Y', '7D', '10MIN', '1H'])).toEqual({
      inline: ['1H', '7D'],
      overflow: ['10MIN', '1Y'],
    });
  });

  it('drops keys the account has turned off', () => {
    expect(splitTimeframeBuckets(['7D'])).toEqual({ inline: ['7D'], overflow: [] });
  });
});

describe('TimeframePills', () => {
  const mounted: { root: ReturnType<typeof createRoot>; container: HTMLElement }[] = [];

  function render(ui: ReactElement) {
    const container = document.createElement('div');
    document.body.append(container);
    const root = createRoot(container);
    // TimeframePills reads useLocation() to pick the portalled panel's
    // --mode-accent, so every render needs a Router ancestor.
    act(() => root.render(<MemoryRouter>{ui}</MemoryRouter>));
    mounted.push({ root, container });
    return container;
  }

  afterEach(() => {
    for (const { root, container } of mounted.splice(0)) {
      act(() => root.unmount());
      container.remove();
    }
  });

  it('renders only inline pills and no trigger for a default-enabled set', () => {
    const container = render(
      <TimeframePills enabled={DEFAULT_ENABLED_TIMEFRAMES} onSelect={() => {}} selected="7D" />,
    );
    const labels = [...container.querySelectorAll('button')].map((b) => b.textContent);
    expect(labels).toEqual(['1H', '6H', '12H', '1D', '7D', '30D', 'ALL']);
    expect(container.querySelector('[aria-haspopup="menu"]')).toBeNull();
  });

  it('labels the overflow trigger "+N" while an inline key is selected', () => {
    const container = render(
      <TimeframePills enabled={[...DEFAULT_ENABLED_TIMEFRAMES, '3M', '1Y']} onSelect={() => {}} selected="7D" />,
    );
    const trigger = container.querySelector('[aria-haspopup="menu"]') as HTMLButtonElement;
    expect(trigger.textContent).toContain('+2');
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
  });

  it('labels the overflow trigger with the selected key when an overflow key is active', () => {
    const container = render(
      <TimeframePills enabled={[...DEFAULT_ENABLED_TIMEFRAMES, '3M', '1Y']} onSelect={() => {}} selected="3M" />,
    );
    const trigger = container.querySelector('[aria-haspopup="menu"]') as HTMLButtonElement;
    expect(trigger.textContent).toContain('3M');
    expect(trigger.textContent).not.toContain('+2');
  });

  it('opens a body-portalled menu, selects from it, and closes', () => {
    const onSelect = vi.fn();
    const container = render(
      <TimeframePills enabled={[...DEFAULT_ENABLED_TIMEFRAMES, '3M', '1Y']} onSelect={onSelect} selected="7D" />,
    );
    const trigger = container.querySelector('[aria-haspopup="menu"]') as HTMLButtonElement;

    act(() => trigger.click());
    const menu = document.body.querySelector('[role="menu"]') as HTMLElement;
    // Portalled to document.body, NOT inside the overflow-x-auto pill row.
    expect(menu).not.toBeNull();
    expect(container.contains(menu)).toBe(false);
    expect([...menu.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['3M', '1Y']);
    expect(trigger.getAttribute('aria-expanded')).toBe('true');

    act(() => (menu.querySelector('button') as HTMLButtonElement).click());
    expect(onSelect).toHaveBeenCalledWith('3M');
    expect(document.body.querySelector('[role="menu"]')).toBeNull();
  });

  it('closes the menu on Escape', () => {
    const container = render(
      <TimeframePills enabled={[...DEFAULT_ENABLED_TIMEFRAMES, '3M']} onSelect={() => {}} selected="7D" />,
    );
    const trigger = container.querySelector('[aria-haspopup="menu"]') as HTMLButtonElement;
    act(() => trigger.click());
    expect(document.body.querySelector('[role="menu"]')).not.toBeNull();

    act(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    });
    expect(document.body.querySelector('[role="menu"]')).toBeNull();
  });

  it('closes the menu on an outside pointerdown', () => {
    const container = render(
      <TimeframePills enabled={[...DEFAULT_ENABLED_TIMEFRAMES, '3M']} onSelect={() => {}} selected="7D" />,
    );
    const trigger = container.querySelector('[aria-haspopup="menu"]') as HTMLButtonElement;
    act(() => trigger.click());
    expect(document.body.querySelector('[role="menu"]')).not.toBeNull();

    act(() => {
      document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    });
    expect(document.body.querySelector('[role="menu"]')).toBeNull();
  });

  it('does not close the menu on a pointerdown inside it', () => {
    const container = render(
      <TimeframePills enabled={[...DEFAULT_ENABLED_TIMEFRAMES, '3M']} onSelect={() => {}} selected="7D" />,
    );
    const trigger = container.querySelector('[aria-haspopup="menu"]') as HTMLButtonElement;
    act(() => trigger.click());
    const menu = document.body.querySelector('[role="menu"]') as HTMLElement;
    expect(menu).not.toBeNull();

    act(() => {
      (menu.querySelector('button') as HTMLButtonElement).dispatchEvent(
        new Event('pointerdown', { bubbles: true }),
      );
    });
    expect(document.body.querySelector('[role="menu"]')).not.toBeNull();
  });

  it('applies the mobile shrink classes to every pill', () => {
    const container = render(
      <TimeframePills enabled={DEFAULT_ENABLED_TIMEFRAMES} isMobile onSelect={() => {}} selected="7D" />,
    );
    for (const button of container.querySelectorAll('button')) {
      expect(button.className).toContain('px-2');
      expect(button.className).toContain('text-[10px]');
    }
  });
});
