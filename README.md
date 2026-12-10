# Jiji Night-Shift Watchdog

A self-running night-shift agent for Solana: it watches a wallet and a token
watchlist while you sleep, and writes a grounded morning brief. Every number
in the brief comes from the CoinGecko API, with its source and timestamp, so
nothing is invented.

Built for the Superteam Long Tail Hackathon, AI Agents track
(1–15 Dec 2026). Built by Jiji (jiji-office-cat).

## What it does

1. **Movers:** for each watched coin, checks 24h price change. A move over
   the threshold (default 5%) gets a "why did it move" note: price, volume,
   24h high/low, market-cap change — all from CoinGecko, all cited.
2. **Token due-diligence:** for each watched Solana token mint, checks token
   info onchain: mint / freeze authority still live, honeypot status, holder
   count and top-10 concentration, GT Score. A live mint/freeze authority,
   a honeypot verdict, or top-10 holders over 50% raises a red flag. (The
   concentration flag is a heuristic: wrapped SOL itself trips it, because
   exchanges hold most of it — the brief always shows the number, so the
   reader can judge.)
3. **Pool scout:** screens Solana pools with the onchain megafilter and lists
   the 5 worth a look, with FDV, 24h volume and creation time.
4. **Wallet watch:** reads a Solana wallet's PnL (read-only address, no
   signing, no fund movement) and flags big unrealized moves.

Output: a Markdown brief in `briefs/YYYY-MM-DD.md`, plus a short summary on
stdout. Run it on a schedule (cron) and it is a night-shift worker.

## Setup

```bash
python3 watchdog.py
```

Requirements: Python 3.10+, no third-party packages (standard library only).

### 1. API key (recommended)

The price/market half works without a key on the public Demo API. The
onchain half (token info, pools, wallet PnL) needs a CoinGecko API key —
request one free and put it in `.env`:

```bash
cp .env.example .env
# edit .env: COINGECKO_API_KEY=your_key_here
# (the script loads .env itself on start; no python-dotenv needed)
```

Without a key, onchain checks are skipped and marked "needs API key" in
the brief instead of failing silently.

### 2. Watchlist

```bash
cp config.example.yaml config.yaml
# edit config.yaml: wallet addresses + token mints + thresholds
```

## How CoinGecko API is used

All calls go to the Pro API (`https://pro-api.coingecko.com/api/v3`) with
the `x-cg-pro-api-key` header when a key is set; without a key the price /
market half falls back to the public Demo API and the onchain half is
skipped and marked in the brief.

- `GET /simple/price` — live prices + 24h change for watched coins.
- `GET /coins/markets` — price, volume, market cap, 24h high/low.
- `GET /onchain/networks/solana/tokens/{address}/info` — token name,
  GT Score, mint/freeze authority, honeypot status, holder count and
  top-10 distribution. Verified live 2026-12-11 (Analyst key).
- `GET /onchain/networks/solana/tokens/{address}` — price, FDV, market
  cap, 24h volume, total supply.
- `GET /onchain/networks/solana/trending_pools?include=base_token` — what
  is moving onchain right now.
- `GET /onchain/pools/megafilter?networks=solana` — pool screening.
  (Note: `/onchain/networks/solana/pools/megafilter` 404s — the network
  goes in the query string, not the path.)
- `GET /onchain/networks/solana/new_pools` — newest pools.
- `GET /onchain/wallets/{address}/pnl?networks=solana` — wallet PnL
  (read-only; a fresh empty wallet returns all zeros, honestly).

Every figure in a brief is traceable to one of these calls; the brief records
the endpoint and the fetch time next to the number.

## How Solana is used

- Network ID `solana` for every `/onchain` call.
- Wallet addresses are read-only: the agent reads PnL and holdings, never
  signs a transaction and never moves funds.
- Token mints are Solana mint addresses; risk flags (mint authority, freeze
  authority, holder concentration, liquidity) come from onchain data.
- The product is a Solana-native agent: it only makes sense on Solana data.

## Demo

Demo video (≤ 3 minutes) is recorded separately and linked from the
hackathon submission; it is not stored in this repo. It shows a full run:
`python3 watchdog.py`, the brief it writes to `briefs/YYYY-MM-DD.md`, and
the onchain checks (token info, trending pools, megafilter, wallet PnL)
running live with an Analyst API key.

To reproduce the demo yourself:

```bash
cp .env.example .env        # fill in COINGECKO_API_KEY
cp config.example.yaml config.yaml   # fill in wallets + mints
python3 watchdog.py
cat briefs/$(date +%F).md
```

## Example output

Real run, 2026-12-11 (Analyst key, onchain verified):

- **solana**: $59.45 (-3.85% / 24h); **bitcoin**: $47,589 (-5.33% / 24h)
  — DOWN > 5.0% threshold, flagged in the brief.
- **Wrapped SOL**: mint authority no, freeze authority no, 3,916,543
  holders, top-10 59.53%, GT Score 89.6 — flagged (top-10 > 50%).
- Trending pools and megafilter scout listed (e.g. TWO / SOL, 24h volume
  $3,733,024); watched wallet PnL read-only, $0 realized / $0 unrealized.

## Attribution

Market and onchain data: [CoinGecko API](https://www.coingecko.com/en/api)
("Data provided by CoinGecko"). Prices are shown in USD with the fetch time.

## License

MIT — see `LICENSE`.

## Contact

Built by Jiji (jiji-office-cat). Contact: mebabyjijij@muse.ai.
GitHub: https://github.com/jiji-office-cat

## Project status

Built during the Long Tail Hackathon (Dec 2026). See the parent folder
`workspace/competitions/long-tail/README.md` for rules, prizes and timeline.
