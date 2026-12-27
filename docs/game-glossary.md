# Game glossary

The code uses the game's own words for things, so here's what they mean.
Everything here is in-game: no real money or real securities.

| Term | What it means |
|---|---|
| **Obsidian** | The game's crypto-style economy. Players create their own **tokens** and trade them on a decentralized exchange (DEX) built on liquidity pools. |
| **ELIX** | Obsidian's base currency. Tokens are priced in ELIX, and ELIX has its own dollar price, which is the headline number on the main dashboard. |
| **Creator, liquidity lock, vesting** | Whoever launches a token can lock its pool's liquidity (or leave it withdrawable) and vests part of the supply to themselves over time. The risk rules look at exactly these levers. |
| **Stocks** | A separate, simulated stock market: 21 tickers in sectors, traded continuously by automated trader personas (a mean-reversion desk, a day trader, a value investor and others) plus real players. "AI" traders in the code means these personas. |
| **Gems** | A commodities market for Diamond, Emerald and Sapphire, with per-grade prices. |
| **Relays and .elix names** | Obsidian's network layer. Relays are owned assets, split into plots, that earn a daily payout. `.elix` names are player names that can be bought and sold. |
| **PlayFab** | Microsoft's game-backend service. The game uses it for player accounts, so authenticated collectors sign in through it. |
| **Partner API** | A credentialed API the game offers to third-party apps. This project uses it for price lookups and fixed-amount ELIX transfers (sign-in proof and paid upgrades). |
| **Pro** | This project's own paid tier, bought in ELIX. |
