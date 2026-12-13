# CountCondor research and strategy sources

December 10, 2026 · Quant Workbench

## Evidence boundary

The links below pin the reviewed public revisions. Author credit uses the named author where available and the repository identity where the original authorship could not be independently established. A recent automated commit does not establish authorship. Native rules describe source behavior. The local library builds independent research drafts. No external source code, agent, data feed, credential handler or order router was imported. Upstream examples and performance claims were not rerun.

## Capital and execution

An intact four-leg credit condor uses one compatible expiry, a long lower put, short upper put, short lower call and long upper call. The estimate buys at the ask and sells at the bid. Subtract round-trip fees once per contract. The bigger wing times units less net credit is the expiration loss bound. Put and call breakevens use each short strike minus or plus credit per underlying unit where a root exists on that wing. Early assignment, legging, stale quotes, altered deliverables, pin risk and liquidation costs can invalidate a simplistic cash reservation. Broker collateral requires an observed buying-power response. [OIC payoff and assignment](https://www.optionseducation.org/strategies/all-strategies/short-condor) · [Alpaca options levels](https://docs.alpaca.markets/us/docs/options-level-3-trading)

Short options must carry the verified contract deliverable. Allocate covered shares only once. The options-compatible swing allocation may use deliverable-sized lots. Standard 100-share contracts are common. Adjusted contracts require explicit checks. A standalone condor needs spread collateral, while a covered call and a collar depend on owned, unencumbered stock.

For comparable completed trades use (after-cost gross wins − 2 × absolute after-cost gross losses) / dollar-days. Integrate capital over actual holding intervals. Deduct pending commitments from available capital. Attribute collateral to the portfolio once, including stock shared with an overlay. If elapsed time, fills or collateral are missing, efficiency is unknown. Funding released by an exit is available cash. Only an observed profitable redeployment supports a compounding claim.

## Rights review

MIT permits commercial distribution subject to retaining copyright and permission notices. Apache 2.0 requires license and attribution compliance including applicable notices and marking changes. AGPL 3.0 permits commercial use with source and copyleft obligations, including the network-use provision where applicable. A missing license grants no general commercial redistribution permission. Additional educational-use wording is flagged for clearance. Data access and redistribution are separate rights. [GitHub licensing](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository) · [MIT](https://opensource.org/license/mit) · [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0) · [AGPL 3.0](https://www.gnu.org/licenses/agpl-3.0.en.html)

## Pinned controls

### joncovington/meic-trader

Jon Covington · US options via tastytrade · [548bf3b0d46f7fb83d53754fad00c6f2cd1ad4b2](https://github.com/joncovington/meic-trader/tree/548bf3b0d46f7fb83d53754fad00c6f2cd1ad4b2)

Scheduled multi-entry condors. The documented profile starts with a 0.15 delta ceiling, three-point wings and slots at 10:55, 11:25, 12:25 and 13:35 ET. Strike conflicts can skip entries. After a spread fill, per-side stop-limits manage risk. [Source](https://github.com/joncovington/meic-trader/blob/548bf3b0d46f7fb83d53754fad00c6f2cd1ad4b2/strategy.py)

Profile-selected expiry, option chain, Greeks, order updates, tick sizes and available buying power. Reserve each spread and account for outstanding orders. A stop-limit can go unfilled.

Order orchestration and profile documentation. An independently verified historical chain run was unavailable.

No repository license located. Redistribution unavailable without permission.

### joncovington/MEICAgent

Jon Covington · US index and futures options via tastytrade · [333ff77b68aaba07c68bcbcacb6d439ebceda4b6](https://github.com/joncovington/MEICAgent/tree/333ff77b68aaba07c68bcbcacb6d439ebceda4b6)

Same-day expiry multiple-entry condors. The usual entry window is 10:00–14:30 ET. Short strikes start near 0.18 absolute delta and obey distance guards. Adjust wings to skew, gamma and buying power. Includes side stops and expiry handling. [Source](https://github.com/joncovington/MEICAgent/blob/333ff77b68aaba07c68bcbcacb6d439ebceda4b6/docs/strategy.md)

Time-stamped quotes, Greeks, product multiplier, exercise style, buying power and settlement calendar. Each complete spread has bounded expiry loss, with cumulative exposure across entries.

Paper profiles and optional SPX replay documented. The agent, scheduler and execution code remain external.

MIT, subject to notices. [License](https://github.com/joncovington/MEICAgent/blob/333ff77b68aaba07c68bcbcacb6d439ebceda4b6/LICENSE)

### nilabhsinha/Iron-condor

nilabhsinha · commit credit Neil · US SPY 0DTE · [a540eb4625612bf09c6482deca796e5b98a97b7b](https://github.com/nilabhsinha/Iron-condor/tree/a540eb4625612bf09c6482deca796e5b98a97b7b)

Volatility-based asymmetric short strikes and protection approximately 1.5% farther out. Close the threatened side on touch. A touch itself supplies no executable spread price. [Source](https://github.com/nilabhsinha/Iron-condor/blob/a540eb4625612bf09c6482deca796e5b98a97b7b/README.md)

Intraday SPY path, volatility inputs and contemporaneous option quotes for a fill study. The four-leg expiry bound applies only while intact.

Historical workbook and reconstructed pricing methodology. Simulated historical marks require separate verification.

No repository license located. Redistribution unavailable without permission.

### Alexanderk30/OpenclawDerivativeTrading

Alexanderk30 / OpenClaw Derivative Trading · US equity options via Alpaca · [f429c6d611b8a27fc561729f57566fe7d6eb219c](https://github.com/Alexanderk30/OpenclawDerivativeTrading/tree/f429c6d611b8a27fc561729f57566fe7d6eb219c)

OTM iron condor, directional credit spreads and wheel. Regime and strategy policy determine entry, delta, expiry and risk limits. The wheel rotates from secured puts to covered calls on assignment. [Source](https://github.com/Alexanderk30/OpenclawDerivativeTrading/blob/f429c6d611b8a27fc561729f57566fe7d6eb219c/docs/STRATEGIES.md)

Quotes, IV history, stock inventory, Greeks and contract specifications. Width less credit for intact spreads, secured strike cash and deliverable stock for wheel phases.

Backtest script and broker, risk, IV and strategy tests. No independently reproduced option fills.

MIT text with an additional educational or research-use statement. Commercial clearance unresolved. [License](https://github.com/Alexanderk30/OpenclawDerivativeTrading/blob/f429c6d611b8a27fc561729f57566fe7d6eb219c/LICENSE)

### gideonlim/Options-Analysis-Trading-Bot

gideonlim · commit credit gidzkidz5 · US equity options via Alpaca · [d87260e247071b9858c51294ca7ba4b9c523ee89](https://github.com/gideonlim/Options-Analysis-Trading-Bot/tree/d87260e247071b9858c51294ca7ba4b9c523ee89)

Volatility-risk-premium screen selects puts, verticals, condors or strangles. Liquidity and target delta choose contracts. Take-profit, loss limits and expiry rolls are configurable. [Source](https://github.com/gideonlim/Options-Analysis-Trading-Bot/blob/d87260e247071b9858c51294ca7ba4b9c523ee89/README.md)

IV and realized volatility, chains, Greeks, available capital and dated rolls. Short strangles can have unlimited upside loss. Secure short puts and reserve defined spreads.

Dry-run and signal pipeline documented. Historical execution-quality chain results unverified.

No repository license located. Redistribution unavailable without permission.

### technet365/TastyScanner-MCP-Server

technet365 · US options via tastytrade · [3add1ca7569452d12ef0ea755ec99e220446c89b](https://github.com/technet365/TastyScanner-MCP-Server/tree/3add1ca7569452d12ef0ea755ec99e220446c89b)

Condor screener with expiration and delta ranges and permitted wing widths. Returns credit, Greeks and buying-power estimates. Screening supplies no independent trade exit. [Source](https://github.com/technet365/TastyScanner-MCP-Server/blob/3add1ca7569452d12ef0ea755ec99e220446c89b/src/strategy-builder.ts)

Chain, delta, expiry, bid/ask and buying power. Intact wing risk applies. Any reported probability requires independent calibration.

Scanner and position tools. A historical strategy ledger was unavailable.

MIT, subject to notices. [License](https://github.com/technet365/TastyScanner-MCP-Server/blob/3add1ca7569452d12ef0ea755ec99e220446c89b/LICENSE)

### resp76/option-trading-bot

resp76 · repository credits upstream OptionStrat-AI · US equity options, simulated broker · [c807a124bd78d908dec174230bf039d4c6dc5d43](https://github.com/resp76/option-trading-bot/tree/c807a124bd78d908dec174230bf039d4c6dc5d43)

Directional credit spreads and neutral condors selected by sentiment and volatility. Profile delta and liquidity filters, 20–60 DTE. Exits include half-credit profit, twice-credit loss and two days remaining. [Source](https://github.com/resp76/option-trading-bot/blob/c807a124bd78d908dec174230bf039d4c6dc5d43/bot/strategy/recommender.py)

Spot, quote, IV, OI, volume, DTE, historical volatility and external sentiment. Spread loss depends on width and actual net premium.

Pricing, recommendation, broker and exit tests. Paper marks require independent historical verification.

No repository license located. Redistribution unavailable without permission.

### sbauwow/schwagent

sbauwow · commit credit Stathis · US options via Schwab · [8efd57a7c5705130afbd826bd9305bb2ba940fb5](https://github.com/sbauwow/schwagent/tree/8efd57a7c5705130afbd826bd9305bb2ba940fb5)

Wheel and covered calls with defensive DTE exits. The call screen respects stock basis. Also exposes condor and vertical analysis. Strike and DTE settings vary by strategy. [Source](https://github.com/sbauwow/schwagent/blob/8efd57a7c5705130afbd826bd9305bb2ba940fb5/src/schwabagent/strategies/theta.py)

Option chain, quotes, Greeks, cost basis, assignment and cash. Reserve strike cash for a secured put and full contract deliverables for a call.

CSV backtest and validation tools plus options tests. Equity backtests do not establish chain replay coverage.

MIT, subject to notices. [License](https://github.com/sbauwow/schwagent/blob/8efd57a7c5705130afbd826bd9305bb2ba940fb5/LICENSE)

### goldspanlabs/optopsy

Goldspan Labs / Michael Chu · Historical listed option datasets · [e6b31379891d87eccdad7b3bda4327a351e59903](https://github.com/goldspanlabs/optopsy/tree/e6b31379891d87eccdad7b3bda4327a351e59903)

Research engine for singles, covered positions, straddles, strangles, spreads, butterflies, calendars, diagonals and condors. Strategies accept delta, entry, exit and DTE settings. [Source](https://github.com/goldspanlabs/optopsy/blob/e6b31379891d87eccdad7b3bda4327a351e59903/docs/strategies.md)

Dated option chain, underlying data, spreads, costs and optional Greeks. Risk varies by structure. Uncovered calls and some ratios are unbounded.

Simulator, comparison samples and regression data. External engine and datasets were excluded from the integration.

AGPL-3.0, copyleft review required before integration. [License](https://github.com/goldspanlabs/optopsy/blob/e6b31379891d87eccdad7b3bda4327a351e59903/LICENSE)

### QuantConnect/Lean

QuantConnect and LEAN contributors · Listed equity, index and futures options by data subscription · [58c3d0e53eae4e39b51afab36c58bba6a5fdd680](https://github.com/QuantConnect/Lean/tree/58c3d0e53eae4e39b51afab36c58bba6a5fdd680)

Factories include verticals, butterflies, calendars, condors, conversion and reversal, protective stock and naked positions. Calling algorithms choose entries, exact strikes, expiry and exit. [Source](https://github.com/QuantConnect/Lean/blob/58c3d0e53eae4e39b51afab36c58bba6a5fdd680/Common/Securities/Option/OptionStrategies.cs)

Market calendar, chain, assignment model, brokerage, fill and margin models. Risk and collateral depend on the selected product and broker.

Engine regression and example algorithms. Example code and market-data licensing are distinct.

Apache-2.0, subject to attribution and applicable notices. [License](https://github.com/QuantConnect/Lean/blob/58c3d0e53eae4e39b51afab36c58bba6a5fdd680/LICENSE)

### dremg/osbt-public

DrEMG · SPX options · [063d8b046abddb65757fe037f5bc0cee7d00f249](https://github.com/dremg/osbt-public/tree/063d8b046abddb65757fe037f5bc0cee7d00f249)

Vertical, balanced and broken-wing butterfly, condor, calendar, diagonal, single and custom structures. Strike choices include ATM, delta, moneyness, points and distance from short leg. Configured DTE, stops and exits. [Source](https://github.com/dremg/osbt-public/blob/063d8b046abddb65757fe037f5bc0cee7d00f249/src/osbt/strategies/iron_condor.py)

User-supplied 15-minute SPX quotes, IV and delta. Cash-settled index terms differ from ETF exercise. Mixed expirations require a far-leg mark.

Backtest and strategy tests, example output. Required historical chain data excluded upstream.

MIT, subject to notices. [License](https://github.com/dremg/osbt-public/blob/063d8b046abddb65757fe037f5bc0cee7d00f249/LICENSE)

### 4nhy/options-backtest-engine

4nhy · US premium-selling research · [35726f8f2684d4eda073df44eac4977e09925603](https://github.com/4nhy/options-backtest-engine/tree/35726f8f2684d4eda073df44eac4977e09925603)

Configurable bull put spreads, condors and wheel examples. Entry, risk, delta, expiry and regime settings are examples. Integrity checks cover strike order, credit and expiry. [Source](https://github.com/4nhy/options-backtest-engine/blob/35726f8f2684d4eda073df44eac4977e09925603/README.md)

OPRA data or clearly marked synthetic pricing. Reserve spread risk or secured put cash and account for assigned stock.

Historical interface, integrity checks and walk-forward examples. Demo settings convey no validated edge.

MIT text with an additional educational or research-use statement. Commercial clearance unresolved. [License](https://github.com/4nhy/options-backtest-engine/blob/35726f8f2684d4eda073df44eac4977e09925603/LICENSE)

### Viprasol-Tech/options-trading-bot

Viprasol Tech · Model-based European-style option pricing · [e8659b1588d99def7d8694fc8083de5c9f07826e](https://github.com/Viprasol-Tech/options-trading-bot/tree/e8659b1588d99def7d8694fc8083de5c9f07826e)

Single options, spreads, condors and butterfly payoff functions. Explicit strikes, expiration and price inputs. No timed position management inferred from a payoff calculator. [Source](https://github.com/Viprasol-Tech/options-trading-bot/blob/e8659b1588d99def7d8694fc8083de5c9f07826e/src/options_trading_bot/strategies.py)

Spot, strike, time, IV, rates and premiums. Bounded debit or wing loss by structure. Unsupported uncovered legs remain disabled.

Unit tests for pricing, IV, payoff and strategy building. No observed broker fills established.

MIT, subject to notices. [License](https://github.com/Viprasol-Tech/options-trading-bot/blob/e8659b1588d99def7d8694fc8083de5c9f07826e/LICENSE)

### Vira-Kanishka/Option-Trading-Platform

Kanishk Devgan / Vira-Kanishka · Options strategy construction and suitability research · [7fe3339bcb626a7f72a38c1b40d2b953e3c1a279](https://github.com/Vira-Kanishka/Option-Trading-Platform/tree/7fe3339bcb626a7f72a38c1b40d2b953e3c1a279)

Twenty defined-risk structures include stock overlays, four verticals, long volatility and butterfly variants. Suitability, risk and utility guide selection. Execution, entries and exit assumptions depend on the chosen scenario. [Source](https://github.com/Vira-Kanishka/Option-Trading-Platform/blob/7fe3339bcb626a7f72a38c1b40d2b953e3c1a279/engine/strategies.py)

Quotes or pricing inputs, IV, Greeks, portfolio capacity and share basis. Exact share coverage is essential for overlays.

Quantitative engine and tests with a web prototype. Historical chain execution unverified.

MIT, subject to notices. [License](https://github.com/Vira-Kanishka/Option-Trading-Platform/blob/7fe3339bcb626a7f72a38c1b40d2b953e3c1a279/LICENSE)

## Validation sequence

1. Confirm exact expiry, ordered legs, usable bid and ask, multiplier, settlement and share deliverables. Compare payoff at every strike, both tails and breakevens against the scenario engine. Keep spot, quote and forecast timestamps visible.
2. Use one immutable underlying forecast per origin and configuration for every candidate. Compare persistence, realized moves, empirical returns, IV moves, delta screens, equal-vintage and calibrated-vintage scenarios. Assess each against subsequent closed sessions, retaining overlapping samples as correlated evidence.
3. Require point-in-time option chains, listed strikes, quote size, synchronized four-leg pricing, costs and documented early-assignment behavior for a historical options backtest. Reject unsupported fills and impossible credits. [Alpaca market data](https://docs.alpaca.markets/us/docs/historical-option-data)
4. Before any approved paper order, check verified options level, buying power, pending collateral, deliverables and portfolio concentration. Route the complete spread through Trader as a single supported multi-leg order. Record broker acknowledgments and complete or partial fills independently of theoretical marks. Quant supplies deterministic decisions and agents provide observation.
5. Validate against a shared account with capital-time accounting and chronological holdouts before any large forecast-generation or optimization campaign.
