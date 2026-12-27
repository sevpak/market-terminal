import { EntityLink } from '@/components/panels/entity-link';
import { fmt } from '@/lib/format';

export interface VolumeRow {
  name: string;
  href: string;
  trades: number;
  elix_volume: number;
}

export function VolumeTable({ rows, nameHeader }: { rows: VolumeRow[]; nameHeader: string }) {
  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no data yet</div>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            <th className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
              {nameHeader}
            </th>
            <th className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
              Trades
            </th>
            <th className="border-b border-white/10 pb-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">
              Vol (elix)
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name}>
              <td className="border-b border-white/10 py-2.5 pr-2 text-[13px] last:border-b-0">
                <EntityLink to={r.href}>{r.name}</EntityLink>
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{r.trades}</td>
              <td className="border-b border-white/10 py-2.5 font-mono text-[12.5px]">{fmt(r.elix_volume)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
