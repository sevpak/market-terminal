import { describe, expect, it } from 'vitest';
import { ownerFeedItems, unmatchedSellQuantity } from './owner-activity';
import type { TokenOwnerTrade } from '@/types/api';

const buybackTrade: TokenOwnerTrade = {
  at: '2026-08-17T00:00:00Z',
  trader: 'anonymous',
  anonymous: 1,
  buyback: 1,
  side: 'buy',
  ticker: 'TEST',
  token_amount: 10,
  elix_amount: 20,
  price: 2,
  attribution: 'buyback_mechanic',
  est_tax_elix: 0,
  est_burn_elix: 0,
  est_basis: 'current_rate',
};

describe('ownerFeedItems', () => {
  it('shows the known owner for inferred buybacks while preserving attribution', () => {
    const [item] = ownerFeedItems([buybackTrade], 'owner');

    expect(item).toMatchObject({
      kind: 'dex',
      trader: 'owner',
      anonymous: 0,
      attribution: 'buyback_mechanic',
    });
  });
});

describe('unmatchedSellQuantity', () => {
  it('sums only negative positions', () => {
    expect(unmatchedSellQuantity([{ quantity: -12 }, { quantity: 5 }, { quantity: -3 }])).toBe(15);
  });
});
