#!/usr/bin/env python3
"""Jiji Night-Shift Watchdog — MVP.

A self-running agent that watches a Solana wallet + token watchlist and
writes a grounded morning brief. Every number comes from the CoinGecko API.

- No API key: price/market half works on the public Demo API
  (https://api.coingecko.com/api/v3). Onchain calls need a key and are
  skipped (marked in the brief) when no key is set.
- With a key (COINGECKO_API_KEY in .env): uses the Pro API
  (https://pro-api.coingecko.com/api/v3) with the x-cg-pro-api-key header,
  which unlocks onchain token info, pools, megafilter and wallet PnL.
  The script loads .env itself (tiny built-in loader, stdlib only).

Standard library only. Usage:  python3 watchdog.py [--config config.yaml]
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

DEMO_BASE = "https://api.coingecko.com/api/v3"
PRO_BASE = "https://pro-api.coingecko.com/api/v3"
DEFAULT_COINS = ["solana", "bitcoin"]
DEFAULT_THRESHOLD_PCT = 5.0


def load_dotenv(path=".env"):
    """Minimal .env loader (KEY=value lines only). No third-party deps."""
    if not os.path.exists(path):
        return
    for raw in open(path, encoding="utf-8"):
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def load_config(path):
    """Tiny YAML-ish loader for our own simple config format (no PyYAML)."""
    cfg = {"coins": list(DEFAULT_COINS), "threshold_pct": DEFAULT_THRESHOLD_PCT,
           "wallets": [], "mints": []}
    if not os.path.exists(path):
        return cfg
    section = None
    for raw in open(path, encoding="utf-8"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.endswith(":") and not line.startswith("-"):
            section = line[:-1]
            continue
        if line.startswith("- "):
            item = line[2:].strip().strip('"').strip("'")
            if section in ("coins", "wallets", "mints"):
                cfg[section].append(item)
        elif ":" in line and section is None:
            key, val = line.split(":", 1)
            key, val = key.strip(), val.strip()
            if key == "threshold_pct":
                try:
                    cfg["threshold_pct"] = float(val)
                except ValueError:
                    pass
    return cfg


class CoinGecko:
    def __init__(self, api_key=None):
        self.api_key = api_key or os.environ.get("COINGECKO_API_KEY")
        self.base = PRO_BASE if self.api_key else DEMO_BASE

    def get(self, path):
        req = urllib.request.Request(self.base + path)
        if self.api_key:
            req.add_header("x-cg-pro-api-key", self.api_key)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, json.load(resp)
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                body = ""
            return e.code, {"error": body}
        except Exception as e:  # network down etc.
            return 0, {"error": str(e)}

    def simple_prices(self, coin_ids):
        ids = ",".join(coin_ids)
        return self.get(
            f"/simple/price?ids={ids}&vs_currencies=usd"
            "&include_24hr_change=true")

    def markets(self, coin_ids):
        ids = ",".join(coin_ids)
        return self.get(
            f"/coins/markets?vs_currency=usd&ids={ids}"
            "&price_change_percentage=24h")

    def token_info(self, mint):
        """Onchain: needs an API key (401 without one)."""
        return self.get(f"/onchain/networks/solana/tokens/{mint}/info")

    def trending_pools(self):
        """Onchain: needs an API key (401 without one)."""
        return self.get("/onchain/networks/solana/trending_pools?include=base_token")

    def megafilter(self):
        """Onchain new-pool screen. Path is /onchain/pools/megafilter
        (networks go in the query string); the networks-in-path form 404s."""
        return self.get("/onchain/pools/megafilter?networks=solana")

    def new_pools(self):
        """Onchain: needs an API key (401 without one)."""
        return self.get("/onchain/networks/solana/new_pools")

    def wallet_pnl(self, address):
        """Onchain: needs an API key (401 without one)."""
        return self.get(f"/onchain/wallets/{address}/pnl?networks=solana")


def flag_for_change(pct, threshold):
    if pct is None:
        return None
    if pct >= threshold:
        return "UP"
    if pct <= -threshold:
        return "DOWN"
    return None


def fmt_price(val):
    """Short human price: 6 significant digits, so API's 60-digit
    decimal strings don't flood the brief."""
    try:
        return f"${float(val):.6g}"
    except (TypeError, ValueError):
        return str(val)


def build_brief(cfg, api):
    now = datetime.now(timezone.utc)
    lines = []
    lines.append(f"# Night-shift brief — {now.strftime('%Y-%m-%d %H:%M UTC')}")
    lines.append("")
    lines.append("Data: CoinGecko API. Every figure below is cited with its "
                 "endpoint and fetch time; nothing is estimated.")
    lines.append("")

    # --- 1. Movers (works without a key) ---
    status, prices = api.simple_prices(cfg["coins"])
    lines.append("## 1. Movers")
    lines.append("")
    if status != 200:
        lines.append(f"Price fetch failed (HTTP {status}). "
                     f"Source: GET /simple/price at {now.isoformat()}.")
    else:
        moved = []
        for coin, data in prices.items():
            pct = data.get("usd_24h_change")
            flag = flag_for_change(pct, cfg["threshold_pct"])
            price = data.get("usd")
            note = (f"- **{coin}**: ${price} ({pct:+.2f}% / 24h)"
                    if pct is not None else f"- **{coin}**: ${price}")
            if flag:
                note += f" — **{flag} > {cfg['threshold_pct']}%**"
                moved.append(coin)
            lines.append(note)
        if not moved:
            lines.append(f"No coin moved more than {cfg['threshold_pct']}% "
                         "in 24h. Quiet night.")
        lines.append("")
        lines.append("Source: GET /simple/price, "
                     f"fetched {now.isoformat()}.")
    lines.append("")

    # --- 2. Market detail for movers (works without a key) ---
    status, markets = api.markets(cfg["coins"])
    lines.append("## 2. Market detail")
    lines.append("")
    if status == 200:
        for m in markets:
            lines.append(
                f"- **{m['name']} ({m['symbol'].upper()})**: "
                f"price ${m['current_price']}, 24h high "
                f"${m['high_24h']} / low ${m['low_24h']}, volume "
                f"${m['total_volume']:,.0f}, market cap "
                f"${m['market_cap']:,.0f} "
                f"({m['price_change_percentage_24h']:+.2f}% / 24h).")
        lines.append("")
        lines.append("Source: GET /coins/markets, "
                     f"fetched {now.isoformat()}.")
    else:
        lines.append(f"Market fetch failed (HTTP {status}).")
    lines.append("")

    # --- 3. Onchain checks (need a key) ---
    lines.append("## 3. Solana onchain checks")
    lines.append("")
    if not api.api_key:
        lines.append("Skipped: no CoinGecko API key set. Onchain endpoints "
                     "(token info, trending pools, wallet PnL) return 401 "
                     "without a key. Set COINGECKO_API_KEY in .env to enable.")
        if cfg["mints"]:
            lines.append(f"Watched mints (not checked): "
                         + ", ".join(cfg["mints"]))
        if cfg["wallets"]:
            lines.append(f"Watched wallets (not checked): "
                         + ", ".join(cfg["wallets"]))
    else:
        # --- 3a. Token due-diligence ---
        for mint in cfg["mints"]:
            status, info = api.token_info(mint)
            if status != 200:
                lines.append(f"- **{mint[:8]}…**: token info failed "
                             f"(HTTP {status}).")
                continue
            attrs = info.get("data", {}).get("attributes", {})
            holders = attrs.get("holders") or {}
            count = holders.get("count")
            top10 = (holders.get("distribution_percentage") or {}).get("top_10")
            flags = []
            if attrs.get("mint_authority") not in (None, "no"):
                flags.append("mint authority LIVE")
            if attrs.get("freeze_authority") not in (None, "no"):
                flags.append("freeze authority LIVE")
            if attrs.get("is_honeypot") == "yes":
                flags.append("honeypot")
            try:
                if top10 is not None and float(top10) > 50:
                    flags.append(f"top-10 holders {top10}%")
            except (TypeError, ValueError):
                pass
            flag_txt = (" — **RED FLAG: " + ", ".join(flags) + "**"
                        if flags else " — no red flags")
            lines.append(
                f"- **{attrs.get('name')} ({attrs.get('symbol')})** "
                f"`{mint[:8]}…`: mint authority "
                f"{attrs.get('mint_authority')}, freeze authority "
                f"{attrs.get('freeze_authority')}, holders "
                f"{count if count is not None else 'n/a'}"
                + (f" (top-10 {top10}%)" if top10 else "")
                + f", GT Score {attrs.get('gt_score')}"
                + (f", honeypot: {attrs.get('is_honeypot')}"
                   if attrs.get('is_honeypot') else "")
                + flag_txt)
        # --- 3b. Trending pools ---
        status, pools = api.trending_pools()
        if status == 200:
            data = pools.get("data", [])[:5]
            lines.append("")
            lines.append("Trending Solana pools:")
            for p in data:
                attr = p.get("attributes", {})
                vol = attr.get("volume_usd", {}).get("h24")
                try:
                    vol_txt = f"${float(vol):,.0f}" if vol else "n/a"
                except (TypeError, ValueError):
                    vol_txt = str(vol)
                lines.append(f"- {attr.get('name')} — 24h volume {vol_txt}, "
                             f"price {fmt_price(attr.get('base_token_price_usd'))}")
        else:
            lines.append(f"Trending pools fetch failed (HTTP {status}).")
        # --- 3c. New-pool scout (megafilter) ---
        status, mega = api.megafilter()
        if status == 200:
            data = mega.get("data", [])[:5]
            lines.append("")
            lines.append("Pool scout (megafilter, Solana):")
            for p in data:
                attr = p.get("attributes", {})
                vol = attr.get("volume_usd", {}).get("h24")
                try:
                    vol_txt = f"${float(vol):,.0f}" if vol else "n/a"
                except (TypeError, ValueError):
                    vol_txt = str(vol)
                fdv = attr.get("fdv_usd")
                try:
                    fdv_txt = f"${float(fdv):,.0f}" if fdv else "n/a"
                except (TypeError, ValueError):
                    fdv_txt = str(fdv)
                lines.append(f"- {attr.get('name')} — created "
                             f"{attr.get('pool_created_at')}, FDV {fdv_txt}, "
                             f"24h volume {vol_txt}")
        else:
            lines.append(f"Megafilter fetch failed (HTTP {status}).")
        # --- 3d. Wallet PnL (read-only) ---
        for wallet in cfg["wallets"]:
            status, pnl = api.wallet_pnl(wallet)
            if status != 200:
                lines.append(f"- Wallet `{wallet[:8]}…`: PnL fetch failed "
                             f"(HTTP {status}).")
                continue
            attrs = pnl.get("data", {}).get("attributes", {})
            lines.append(
                f"- Wallet `{wallet[:8]}…`: realized PnL "
                f"${attrs.get('total_realized_pnl_usd')}, unrealized PnL "
                f"${attrs.get('total_unrealized_pnl_usd')}, tokens held "
                f"{attrs.get('total_tokens')}.")
        lines.append("")
        lines.append("Source: CoinGecko onchain API (network=solana), "
                     f"fetched {now.isoformat()}.")
    lines.append("")
    lines.append("---")
    lines.append("Data provided by CoinGecko. "
                 "Generated by Jiji Night-Shift Watchdog.")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--out-dir", default="briefs")
    args = parser.parse_args()

    cfg = load_config(args.config)
    load_dotenv()
    api = CoinGecko()
    print(f"CoinGecko base: {api.base} "
          f"({'pro key set' if api.api_key else 'demo, no key'})")

    brief = build_brief(cfg, api)
    os.makedirs(args.out_dir, exist_ok=True)
    date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_path = os.path.join(args.out_dir, f"{date}.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(brief)
    print(f"Brief written: {out_path}")
    print(brief)
    return 0


if __name__ == "__main__":
    sys.exit(main())
