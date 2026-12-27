import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Star } from 'lucide-react';
import { api, type ApiError } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';

/** Star/unstar toggle for a token or player detail page's hero -- Pro-only.
 * Non-Pro/logged-out viewers see the same icon as a CTA to /upgrade instead
 * of a working toggle; the server hard-gates the real data (require_pro), this
 * link is just the discovery path, same role as ProLock elsewhere. */
export function StarToggle({ kind, entityRef: rawEntityRef }: { kind: 'token' | 'player'; entityRef: string }) {
  const { isPro, isLoggedIn } = useAuth();
  const queryClient = useQueryClient();
  const entityRef = kind === 'token' ? rawEntityRef.toUpperCase() : rawEntityRef;
  const starred = useQuery({ queryKey: ['starred'], queryFn: api.starred, enabled: isPro });
  const list = kind === 'token' ? starred.data?.tokens : starred.data?.players;
  const isStarred = list?.includes(entityRef) ?? false;
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const toggle = useMutation({
    mutationFn: () => (isStarred ? api.unstarEntity(kind, entityRef) : api.starEntity(kind, entityRef)),
    onSuccess: () => {
      setErrorMessage(null);
      queryClient.invalidateQueries({ queryKey: ['starred'] });
    },
    onError: (e: unknown) => {
      const err = e as ApiError;
      const code = (err.body as { error?: string } | undefined)?.error;
      setErrorMessage(code === 'starred_full' ? 'Starred limit reached (50)' : 'Something went wrong. Try again.');
    },
  });

  const buttonClass =
    'glass inline-flex h-9 w-9 items-center justify-center rounded-full text-muted-foreground ' +
    'transition-transform duration-300 ease-instrument hover:-translate-y-0.5 hover:text-foreground';

  if (!isLoggedIn || !isPro) {
    return (
      <Link aria-label="Star requires Pro" className={buttonClass} to="/upgrade">
        <Star aria-hidden className="h-4 w-4" />
      </Link>
    );
  }

  return (
    <button
      aria-label={isStarred ? 'Unstar' : 'Star'}
      aria-pressed={isStarred}
      className={buttonClass}
      disabled={toggle.isPending}
      onClick={() => toggle.mutate()}
      style={isStarred ? { color: 'hsl(var(--mode-accent))' } : undefined}
      title={errorMessage ?? undefined}
      type="button"
    >
      <Star aria-hidden className="h-4 w-4" fill={isStarred ? 'currentColor' : 'none'} />
    </button>
  );
}
