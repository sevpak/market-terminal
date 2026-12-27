# Terminal

A market terminal for an online game's economy. It records prices and trades around the clock, keeps the history the game throws away, and puts it all in a dark, chart-heavy web app.

![A tour of the landing page, market dashboards, a token page and the data health page](docs/screenshots/tour.gif)

I started building it mostly to practice UI, and also to mess around with market analysis tooling. It runs 24/7 on a small server, and other players sign in and use it.

## The game, quickly

The game has its own economy with three markets: **Obsidian**, a crypto-style exchange where players launch their own tokens (priced in a currency called **ELIX**), a **stock market** with 21 companies traded mostly by bots, and a **gem market**. It's all in-game money. None of it is real.

The game only shows you what's happening right now, plus the last couple hundred trades. There's no history to download and no list of what exists. If you want to know what happened last month, something had to be running last month to write it down. That's what this does.

Any other game word you run into in the code is in the [glossary](docs/game-glossary.md).

## What it does

- Dashboards for all three markets, each with its own accent color
- Line and candlestick charts for every token and stock, from an hour up to everything it has
- A page for every token, stock, gem, trader and player. Token pages have a badge that says when the price is unusual for that token
- Risk scores for tokens that list exactly which rules fired
- Correlation, volatility, short interest, order flow and trader profit boards
- A health page that checks the terminal's own data and flags when the game's behavior changes
- Sign-in with a game account, a paid tier bought with in-game currency, and an admin side

## A look around

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/token-detail.png" alt="Token page with daily candlesticks"></td>
    <td width="50%"><img src="docs/screenshots/stocks.png" alt="Stock market dashboard in its amber accent"></td>
  </tr>
  <tr>
    <td align="center"><sub>A token's page, in candles</sub></td>
    <td align="center"><sub>The stock market side. Same layout, different accent</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/data-health.png" alt="Health page with collection coverage, quote health and baselines"></td>
    <td width="50%" align="center"><img src="docs/screenshots/correlation-matrix.png" alt="21 by 21 stock correlation matrix grouped by sector"></td>
  </tr>
  <tr>
    <td align="center"><sub>Is the data complete, and is the market acting normal?</sub></td>
    <td align="center"><sub>How every stock moves with every other one</sub></td>
  </tr>
</table>

![Risk board where each token's score is broken into the rules that fired](docs/screenshots/risk-rules.png)

<p align="center"><sub>Every risk score shows its work</sub></p>

<p align="center">
  <img src="docs/screenshots/phone.png" width="280" alt="The landing page on a phone">
  <br>
  <sub>The landing page on a phone</sub>
</p>

On the design side, I wanted it to feel like an instrument and not a dashboard template. There are three typefaces with one job each (headings, numbers, everything else), color mostly means up, down or which market you're in, and hovering only ever lifts things. The market switcher and its tabs are drawn as one continuous piece of glass, using a clip path measured from the live layout. The full set of rules, and the bugs behind some of them, are in the [design notes](docs/frontend-design-notes.md).

## How it works

```mermaid
flowchart LR
  G["Game APIs"] --> P["Request pacer"] --> J["~40 scheduled jobs"] --> D[("SQLite<br/>80 tables")]
  D --> A["Analysis"] --> R["API<br/>~120 routes"] --> W["React app"]
  D --> R
```

**Collecting.** Fast jobs poll the markets every few seconds or minutes, and slower ones sweep every token and player it has ever seen. New ones get discovered by showing up in a trade. Polls overlap on purpose, and duplicate rows are dropped by their natural key.

**Storing.** It's one Flask process and one SQLite file. That's a choice: there's one server and one writer, so a separate database would be more to run without fixing anything.

**Signing in and paying.** You prove you own a game account by sending a tiny payment that gets refunded. Everything that moves in-game money goes through one file and gets logged, including attempts where the answer never came back.

There's more in [how it works, in detail](docs/how-it-works.md).

## The hard parts

**One request limit for everything.** The game allows 1,000 requests a minute from my server. My sweeps used to burn all of it in about 3 seconds, and then everything else got refused, including someone's sign-up payment. Now every background request goes through [one shared pacer](upstream_budget.py), and requests from a person using the site skip the line.

**Losing the database.** In August the live database got corrupted. I recovered it with SQLite's recovery tool, merged about 5 million rows back into the running site, and fixed five more bugs that turned up along the way. The [write-up](docs/incident-report-2026-08-16-db-corruption.md) has the timeline, and so does the one for [the time backups filled the disk](docs/incident-report-2026-11-06-disk-full.md).

**The data was backwards.** I'd assumed you could tell a buy from a sell by which way the price moved after it. For every bot in the game, that turned out to be exactly wrong. I only caught it by testing on trades where the answer had to be obvious, like a short sale, which has to push the price down.

## What I found in the data

These come from a [study of about 7.4 million trades](docs/analysis/stock-economy-pattern-analysis.md) from September 2026.

- **Two kinds of bot are most of the noise.** They basically flip coins, and in the week I measured they caused 88.8% of all price movement from trades.
- **The stocks barely move together.** The average correlation between any two was 0.009. There's no "the market is up today" like in real life, and what one stock does tells you nothing about the next.
- **Price impact was simple, until it changed.** In September, buying 1% of a company moved its price about 1%. By late December most of the biggest trades were moving it about 1.6 to 2.6 times that. The health page is what flagged it. It's the `impact.law_slope` breach in the screenshot above.

## Built with

- Python, Flask, APScheduler, SQLite
- React, TypeScript, Vite, Tailwind, TanStack Query
- visx and lightweight-charts, plus chart components from [Bklit UI](https://github.com/bklit/bklit-ui)
- pandas, NumPy and scikit-learn for the offline analysis

About 18,000 lines of Python and 41,000 of TypeScript, with around 1,300 tests that [run on every push](https://github.com/sevpak/market-terminal/actions/workflows/ci.yml).

## About this repo

This is a copy of a private project, here so people can see the code. It isn't set up to run on your machine: the game's addresses and keys are placeholders, the gem artwork is swapped out, and some features tied to my own account are left out.

## License

All rights reserved. The code is public so people can see it, but you can't copy or use it without my permission. See [LICENSE](LICENSE). Bklit UI's chart components and the fonts keep their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
