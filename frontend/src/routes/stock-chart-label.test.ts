import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

function chartProps(file: string): string {
  const source = readFileSync(resolve(process.cwd(), 'src/routes', file), 'utf8');
  const match = source.match(/<Price(?:Glow|History)Chart([\s\S]*?)\/>/);
  if (!match) throw new Error(`No price chart found in ${file}`);
  return match[1];
}

describe('stock chart labels', () => {
  it.each(['stock-overview.tsx', 'stock-detail.tsx'])('uses dollars in %s', (file) => {
    expect(chartProps(file)).toContain('valueLabel="$"');
  });
});
