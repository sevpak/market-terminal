import { useState } from 'react';
import { Navigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { useAuth } from '@/lib/use-auth';
import { useDocumentTitle } from '@/lib/use-document-title';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';

type ExportScope = 'full' | 'crypto' | 'stock' | 'gem';

const SCOPES: { key: ExportScope; label: string }[] = [
  { key: 'full', label: 'Full' },
  { key: 'crypto', label: 'Crypto' },
  { key: 'stock', label: 'Stock' },
  { key: 'gem', label: 'Gem' },
];

/** Reachable by the owner OR a granted admin, same as admin-tracking.tsx --
 * the whole point of this page is giving a delegated admin real data
 * access without VM/SSH access (see
 * the internal design notes). Guards
 * client-side on isAdmin in addition to the API's own 403/401, matching
 * every other admin route in this app. */
export function AdminExport() {
  useDocumentTitle('Admin · Export');
  const { isAdmin, isLoading } = useAuth();
  const [scope, setScope] = useState<ExportScope>('full');
  // A plain `<a download>` gives no signal while the export is being
  // assembled server-side (it can take a while for the full scope) --
  // clicking it again before the first download starts fired multiple
  // concurrent exports (issue #234). Fetching manually lets this track an
  // in-flight state (spinner + disabled button, so a repeat click is a
  // no-op) and only trigger the actual file save once the response is
  // fully in hand.
  const [downloading, setDownloading] = useState(false);

  async function handleDownload() {
    if (downloading) return;
    setDownloading(true);
    try {
      const res = await fetch(`/api/admin/export-db?scope=${scope}`, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`export failed: ${res.status}`);
      const blob = await res.blob();
      // Server sets the real filename (includes a UTC timestamp) via
      // Content-Disposition -- parse it rather than reconstructing a
      // client-side timestamp that wouldn't match.
      const disposition = res.headers.get('Content-Disposition') ?? '';
      const match = /filename="?([^"; ]+)"?/.exec(disposition);
      const filename = match ? match[1] : `market-terminal-export-${scope}.db`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error(err);
    } finally {
      setDownloading(false);
    }
  }

  if (isLoading) return null;
  if (!isAdmin) return <Navigate replace to="/" />;

  return (
    <div>
      <PageIntro eyebrow="Admin" title="Database Export" />
      <Reveal className="mb-16 sm:mb-20">
        <Panel title="Export">
          <p className="mb-5 text-[13px] text-muted-foreground">
            Downloads a consistent snapshot of the database as a SQLite file. Full includes
            everything you have access to; Crypto, Stock, and Gem scope it to just that side's
            tables.
          </p>
          <div className="mb-5 flex gap-1">
            {SCOPES.map((s) => (
              <button
                key={s.key}
                type="button"
                onClick={() => setScope(s.key)}
                className={`rounded-[7px] px-3 py-1.5 font-mono text-[11px] uppercase tracking-wider transition-colors ${
                  scope === s.key ? 'bg-foreground text-background' : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>
          <button
            className="glass glass-hover inline-flex items-center gap-2 rounded-[10px] px-5 py-2.5 text-[13px] font-semibold text-foreground disabled:cursor-not-allowed disabled:opacity-70"
            disabled={downloading}
            onClick={handleDownload}
            type="button"
          >
            {downloading && <Loader2 aria-hidden className="h-3.5 w-3.5 animate-spin" />}
            {downloading ? 'Preparing export…' : `Download ${SCOPES.find((s) => s.key === scope)?.label} Export`}
          </button>
        </Panel>
      </Reveal>
    </div>
  );
}
