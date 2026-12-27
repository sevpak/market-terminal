import type { StockAnalysisMetadata } from '@/types/api';
import { formatStockAnalysisMetadata } from './stock-analysis-details-utils';

export interface StockAnalysisDetailSection {
  label: string;
  metadata: StockAnalysisMetadata;
}

export function StockAnalysisDetails({ sections }: { sections: StockAnalysisDetailSection[] }) {
  return (
    <div className="w-80 max-w-[calc(100vw-2.5rem)] text-left font-mono text-[10px] normal-case leading-relaxed tracking-normal">
      <div className="mb-1.5 uppercase tracking-wider text-foreground">Analysis data</div>
      <div className="max-h-64 space-y-1.5 overflow-y-auto pr-1 text-muted-foreground">
        {sections.map(({ label, metadata }) => (
          <div key={label}>
            <span className="text-foreground">{label}: </span>
            {formatStockAnalysisMetadata(metadata)}
          </div>
        ))}
      </div>
    </div>
  );
}
