import { EntityLink } from '@/components/panels/entity-link';
import { fmt } from '@/lib/format';
import type { HolderRow } from '@/types/api';

export function HoldersTable({ holders }: { holders: HolderRow[] }) {
  if (!holders.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no data yet</div>;
  }

  // Sorted by balance -- for a single token, value_elix is just balance
  // scaled by that token's one current price, so sorting by either key
  // always produces the identical ranking. No toggle needed.
  const top10 = [...holders].sort((a, b) => (b.balance ?? 0) - (a.balance ?? 0)).slice(0, 10);

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              <th className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                #
              </th>
              <th className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                Player
              </th>
              <th className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                Balance
              </th>
              <th className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                Value (elix)
              </th>
              <th className="border-b border-white/10 pb-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
                % Supply
              </th>
            </tr>
          </thead>
          <tbody>
            {top10.map((h, i) => (
              <tr key={h.username}>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{i + 1}</td>
                <td className="border-b border-white/10 py-2.5 pr-2 text-[13px]">
                  <EntityLink to={`/obsidian/player/${encodeURIComponent(h.username)}`}>{h.username}</EntityLink>
                </td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(h.balance)}</td>
                <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(h.value_elix)}</td>
                <td className="border-b border-white/10 py-2.5 font-mono text-[12.5px]">
                  {h.pct_supply === null ? 'N/A' : `${fmt(h.pct_supply, 1)}%`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
