import { act, type ReactElement } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RequireMarketAccess } from './require-market-access';

vi.mock('@/lib/use-auth', () => ({ useAuth: () => mockAuth }));
let mockAuth: Partial<ReturnType<typeof import('@/lib/use-auth').useAuth>>;

(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('RequireMarketAccess', () => {
  const mounted: { root: ReturnType<typeof createRoot>; container: HTMLElement }[] = [];

  function render(ui: ReactElement) {
    const container = document.createElement('div');
    document.body.append(container);
    const root = createRoot(container);
    act(() => root.render(ui));
    mounted.push({ root, container });
    return container;
  }

  afterEach(() => {
    for (const { root, container } of mounted.splice(0)) {
      act(() => root.unmount());
      container.remove();
    }
  });

  function renderAt(mode: 'stocks' | 'gems') {
    // The upgrade page fetches plan prices; a client with no retries keeps it offline-safe.
    return render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/stocks']}>
          <Routes>
            <Route element={<RequireMarketAccess mode={mode} />}>
              <Route path="/stocks" element={<div>STOCKS CONTENT</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it('renders child when the mode flag is set', () => {
    mockAuth = { isLoggedIn: true, hasStockAccess: true, hasGemAccess: false, isLoading: false };
    const container = renderAt('stocks');
    expect(container.textContent).toContain('STOCKS CONTENT');
  });

  it('renders the upgrade page when the mode flag is unset', () => {
    mockAuth = { isLoggedIn: true, hasStockAccess: false, hasGemAccess: false, isLoading: false };
    const container = renderAt('stocks');
    expect(container.textContent).not.toContain('STOCKS CONTENT');
    // The upgrade page's ledger title. Was 'Pro' (the eyebrow line)
    // until that eyebrow was dropped as redundant with the header wordmark.
    expect(container.textContent).toContain('Get a pass');
  });

  it('comped gem access still lets gems through', () => {
    mockAuth = { isLoggedIn: true, hasStockAccess: false, hasGemAccess: true, isLoading: false };
    const container = render(
      <MemoryRouter initialEntries={['/gems']}>
        <Routes>
          <Route element={<RequireMarketAccess mode="gems" />}>
            <Route path="/gems" element={<div>GEMS CONTENT</div>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
    expect(container.textContent).toContain('GEMS CONTENT');
  });
});
