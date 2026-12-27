import { describe, expect, it } from 'vitest';
import { gemReserveCashHeroValue, stockMarketCapHeroValue } from './hero-value';
import type { GemPrice, StockPrice } from '@/types/api';

function stock(market_cap: number | null, in_index = true): StockPrice {
  return { symbol: 'X', market_cap, in_index } as StockPrice;
}

function gem(reserve_cash: number | null): GemPrice {
  return { gem_type: 'Diamond', reserve_cash } as GemPrice;
}

describe('stockMarketCapHeroValue', () => {
  it('sums market_cap across all stocks', () => {
    expect(stockMarketCapHeroValue([stock(100), stock(200)])).toBe(300);
  });

  it('counts only index members (a company stock is left out)', () => {
    expect(stockMarketCapHeroValue([stock(100), stock(1e9, false)])).toBe(100);
    expect(stockMarketCapHeroValue([stock(1e9, false)])).toBeNull();
  });

  it('treats null market_cap as 0', () => {
    expect(stockMarketCapHeroValue([stock(100), stock(null)])).toBe(100);
  });

  it('returns null for an empty list', () => {
    expect(stockMarketCapHeroValue([])).toBeNull();
  });
});

describe('gemReserveCashHeroValue', () => {
  it('sums reserve_cash across all gems', () => {
    expect(gemReserveCashHeroValue([gem(50), gem(75)])).toBe(125);
  });

  it('treats null reserve_cash as 0', () => {
    expect(gemReserveCashHeroValue([gem(50), gem(null)])).toBe(50);
  });

  it('returns null for an empty list', () => {
    expect(gemReserveCashHeroValue([])).toBeNull();
  });
});
