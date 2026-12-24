# Desk ruleset v1 (operator-supplied, 2026-12-23)

Current stage: 1, RESEARCH AND BACKTEST. No paper or live orders. Only the operator advances the stage.

## Markets
- US-regulated spot crypto, long only, 1.0x. No shorting, margin, perpetuals, leveraged tokens or DeFi.
- Equity $1.50-$49: BTC only. $50-$249: BTC, or ETH if minimums allow. $250-$3,000: BTC, ETH, optional SOL.
- Venues: Kraken, Coinbase Advanced, Interactive Brokers. Reference venue for stages 1-2: Coinbase Advanced (working choice).
- Excluded: meme coins, low-liquidity alts, tokens under 1 year old, wrapped/bridged, algorithmic or unverified stablecoins, assets under delisting or regulatory notice.

## Sources
- Primary: chosen exchange's own API. Cross-check: CoinGecko or CoinMarketCap.
- History: exchange OHLCV, CoinDesk Data, Twelve Data. Macro dates: Federal Reserve, FRED, BLS.
- Never execute on social media, Telegram, unverified collectors or delayed free feeds.

## Risk
- Starting equity $1.50. Ruleset cap $3,000.
- Size = (equity x risk %) / (entry - stop), then reduced to exposure caps.
- Tier 0 ($1.50-$49): exchange-minimum override, 1 trade at a time. Halt if fees exceed stop distance or balance is under the exchange minimum.
- Tier 1 ($50-$249): up to 1.0% or minimum viable size. Tier 2 ($250-$999): 0.5%-1.0%. Tier 3 ($1,000-$3,000): 0.5%; 1.0% only after 50-100+ profitable live trades.
- Total exposure 50%-60%. Single asset 20%-25% (60%-100% only in Tier 0 to meet minimums).
- Positions: 1 under $250; 2-3 from $250.
- Daily loss 2.0% of starting equity including unrealized and fees; resets at the UTC day. In Tier 0, one closed loss halts the day.
- Weekly loss 5.0%. Peak-to-trough drawdown 10.0%.
- 3 straight losses in a session or 5 in a week: 24-hour cooldown.
- Slippage max 0.15% BTC/ETH, 0.25% SOL. Spread max 0.10% BTC/ETH, 0.15% SOL.
- Liquidity: $500M+ 24h global spot volume and $50k+ depth within 0.1% of mid.
- Skip if round-trip fees exceed 0.5x target profit. No averaging down. Exchange-side stop on every fill.

## Approval
- Stages: research/backtest, then paper, then live with per-trade approval.
- EXECUTOR shows the full ticket: asset, direction, limit entry, size, stop, take-profit, max dollar risk, fees, tier. It expires after 15 minutes.
- APPROVE [ID]; REDUCE [ID] TO [$X] (back to RISK); REJECT [ID]. Silence, ambiguity or expiry = NO TRADE.
- Never request, store or print credentials or wallet addresses.

## Hours (America/Chicago)
- Monitor 7:30 AM-3:30 PM. Trade 8:30 AM-2:30 PM, Monday-Friday, excluding major US bank/market holidays. No weekends.
- Intraday positions flat before 2:30 PM. Overnight only for swing setups with an active exchange-side stop and reduced size.
- Scan every 15 minutes in trading hours, or once daily at 6:00 PM for swing setups.

## Stop the desk
Daily, weekly or drawdown limit; primary feed lost or >5 seconds behind; 3+ consecutive order rejections or rate-limit errors; price >1.0% from the aggregator; exchange halt.
No new entries within 15 minutes of FOMC, CPI or NFP.

## Working interpretations (operator may change)
1. Where a range was given, the stricter end applies: 50% total, 20% single asset, 0.5% risk in Tier 2, 2 positions.
2. "Cancel all open orders" on a halt means entry orders. Protective stops stay, or an open position would have no stop.
3. In Tier 0 the $0.25-$0.50 daily floor is not used: it exceeds the 10% drawdown limit at $1.50 ($0.15).
4. Position value at the stop price must still meet the exchange minimum, so the stop can be accepted.
5. A trade is rejected if its loss at the stop, with fees, exceeds what is left of the 2.0% daily limit. This applies in Tier 0 too, although the one-loss floor could be read as allowing more.
6. From Tier 1 up, sizing counts fees inside the risk percentage, so sizes come out slightly smaller than the plain formula.
