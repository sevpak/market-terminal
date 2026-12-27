import { Link } from 'react-router-dom';
import { useDocumentTitle } from '@/lib/use-document-title';

export function NotFound() {
  useDocumentTitle('Not Found');
  return (
    <div className="mx-auto max-w-md py-16 text-center">
      <div className="font-display text-6xl font-medium text-primary">404</div>
      <p className="mt-3 text-[13px] text-muted-foreground">Nothing here. That entity hasn't traded yet, or never existed.</p>
      <Link to="/" className="mt-6 inline-block rounded-[10px] border border-white/10 px-4 py-1.5 font-mono text-xs text-muted-foreground no-underline hover:border-palette-700 hover:text-primary">
        ← Live Dashboard
      </Link>
    </div>
  );
}
