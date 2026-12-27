import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

/** Catches render-time errors anywhere below it (a bad payload shape, a
 * null-deref in a chart calculation) so one bug doesn't white-screen the
 * whole SPA -- see issue #137. frontend/src/types/api.ts is hand-maintained
 * against the backend with no runtime validation, so this is the last line
 * of defense, not a substitute for keeping those types accurate. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Uncaught render error:', error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="mx-auto max-w-md py-16 text-center">
          <div className="font-display text-4xl font-medium text-primary">Something broke.</div>
          <p className="mt-3 text-[13px] text-muted-foreground">
            This page hit an unexpected error. Reloading usually fixes it.
          </p>
          <a
            href="/"
            className="mt-6 inline-block rounded-[10px] border border-white/10 px-4 py-1.5 font-mono text-xs text-muted-foreground no-underline hover:border-palette-700 hover:text-primary"
          >
            ← Reload
          </a>
        </div>
      );
    }
    return this.props.children;
  }
}
