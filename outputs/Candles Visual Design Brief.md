# Candles visual design

## What the chart does

The existing Candles page is the trading workspace. A user should be able to choose a ticker or bot, see what price actually did, see the next decision and forecasts, and inspect where price could encounter measured Liquidity. All of those views share a price axis and a session timeline. The chart controls which evidence the user is inspecting. The saved replay controls which bot settings, fills and forecasts apply.

Keep the existing shell, layout, standard market candles, toolbar, chart divider, replay controls and bot selector. The layout reads left to right from observed candles to the next-session H, then through Kronos to the right price wall. The two Liquidity groups sit at the price wall. A forecast is free to run into them at its actual predicted prices. No empty column is set aside to keep the models away from Liquidity. [Combined design drawing](<C:/Users/jerem/AppData/Local/Temp/codex-clipboard-ae47b1b8-2cfc-4ea8-a65e-31440d1a2610.png>)

## Liquidity Zones

The zones describe price structure and its measured trading history. On a daily chart, draw the weekly, daily and hourly Donchian highs and lows from completed observations. The initial Liquidity windows use eight weekly, 30 daily and 30 hourly candles. For another supported chart timeframe, use the corresponding higher and lower intervals. The chart zoom must not change any structural price.

On the upper side, the prices run from the weekly high through the daily high and hourly high toward the inward ATR cap. On the lower side they run from the weekly low through the daily low and hourly low toward the inward ATR cap. The caps use the lower timeframe's ATR. For daily, the upper cap is the hourly high minus hourly ATR, and the lower cap is the hourly low plus hourly ATR. Use small muted reference marks for those caps. The ATR is a distance. It supplies clearance and a search area for inner Liquidity.

Thin, low-contrast horizontal guides identify the actual structural levels. Their short timeframe labels sit on the left. Coincident levels share a line and produce no zero-height candle. A genuine break outside a higher-timeframe extreme keeps its true price. The indicator preserves the original reference and omits invalid intervals. If the inward caps meet or cross, the chart records that there is insufficient middle clearance. The middle stays visually clear of any Liquidity fill or histogram. [Nested Donchian and ATR drawing](<C:/Users/jerem/AppData/Local/Temp/codex-clipboard-5b70d34d-6c86-486e-b279-27fcee1e8e85.png>)

## Liquidity Candles

There are normally three upper and three lower horizontal candles. Each one spans the actual prices between two adjacent structural boundaries. A fourth candle requires a genuine subdivision in an inward strip that the measured volume supports.

| Mark | Meaning and placement |
| --- | --- |
| **Body height** | The exact price interval. Its top and bottom align with the structural prices on the shared scale. |
| **Body width** | The allocated volume inside that interval. The flat edge is against the right price wall, and the body extends left. Both sides use one width scale based on edge volume alone. |
| **Green and rose segments** | Estimated up and down volume within the interval. Each segment occupies its actual share of the body width. Use soft mint and dusty rose, with transparent fill and a light border so forecasts stay readable through the instrument. |
| **Horizontal wick** | The number of distinct completed five-minute candles that visited the interval, used as a TPO occupancy proxy. It extends left from the body at the representative price. |
| **Node** | A small muted amber dot at the end of the wick. Its area encodes relative volume intensity. Its vertical position is the calculated price. |
| **Price guide** | A fine muted guide along the node's price. Use a restrained hue and opacity so the chart keeps its visual hierarchy. |

The ordinary red and green market candles carry observed OHLC. The Liquidity bodies carry an entirely different pair of dimensions on the same price chart. Keeping their bodies horizontal, right-anchored, and translucent makes that difference legible. The relative dot area also lets the user distinguish equally wide bodies where one concentrated its volume in many fewer visits. As an observed or displayed forecast range approaches a band, the corresponding body and node brighten. The historical candles keep their own color. Hover names the source of the contact or approach and gives precise readings. [Body, wick, and node drawing](<C:/Users/jerem/AppData/Local/Temp/codex-clipboard-bfa81f52-a6d6-46d5-b16a-59f1285f6a12.png>)

### What the measurements establish

Use one stream of completed five-minute OHLCV observations. Weekly, daily, and hourly bars supply boundaries. Allocate the five-minute volume to each price interval by overlap with the source candle's range, handling a flat bar once at its observed price. Green and rose show estimated up and down components from the source candles. The body includes neither middle-range volume nor a second copy from another timeframe.

Each completed source bar can count once per structural interval for occupancy. Distinct sessions are counted separately. For intensity, compare allocated volume per visit on a consistent price-width basis. The dot radius scales with the square root so that the area, rather than the radius, encodes intensity. Five-minute occupancy approximates visits. OHLCV-derived volume at price and directional delta are estimates. Neither measure identifies resting liquidity, aggressor-side trade prints, or the location of stop orders.

High POC and Low POC are two independent volume maxima on the underlying fine grids. Their calculation excludes the middle. A representative Liquidity price can use the volume-weighted median inside a structural band. The qualified actionable support and resistance edges require separate evidence of recurring concentration and subsequent price response. These prices can differ, and hover should keep their meaning distinct. Existing research can compare local POC, volume-weighted median, recurring density peaks, and measured volume coverage. The chart should never present an unqualified candidate as an established trading rule. [Local POCs and candidate boundaries](<C:/Users/jerem/AppData/Local/Temp/codex-clipboard-dee883b7-bb15-45f6-81ba-1267fd08f1e7.png>)

## The next-session H Supercandle

The H is a compact, narrow decision glyph in the first forecast time slot. Put it directly after the observed candles. The two rails belong to that fixed session and stay anchored as the mean changes. The **crossbar** alone moves to the actual fitness-weighted predicted close. When a comparable forecast price is missing, that model remains in the directional evidence if eligible and contributes no price to the mean. The Count number is separate from the crossbar price.

Above the mean, tint the thin rails sea blue. Below it, use muted sun orange. Each rail endpoint carries its own recorded direction tip. A bullish tip points up in soft green, a bearish tip points down in dusty red, and all four may point the same way. Arrow strength reflects fitness. A neutral vote and a missing vote should be distinguishable in hover, with the latter carrying no invented arrow or price. Put a positive Count above the H and a negative Count below. The zero case can use a quiet neutral readout.

Use tiny, optional target-price marks within the H and show the exact number and model on hover. A hovered price projects a thin reference across the chart. Default display should leave the H and its crossbar legible without a column of overlapping text. Soft lavender for GARCH and dusty magenta for GJR-GARCH distinguish the two volatility assessments. Both mists stay inside the decision area. Their spread follows measured forecast volatility, with weaker saturation for contraction. Their width and opacity are separate from model vote strength.

This is why the H is useful. A user can see the expected next price, the direction-only evidence, net Count and volatility in the **same decision slot**, while each remains inspectable and can disagree with the others. A forecast can have a narrow consensus price range and still carry a weak or divided Count. Making those facts visible together is the point of the glyph. [Independent crossbar and tips](<C:/Users/jerem/AppData/Local/Temp/codex-clipboard-73b1977d-44f2-4b29-a72f-5bcb4bcae429.png>) · [Thin-gradient H dashboard](<C:/Users/jerem/Downloads/Thin Gradient H_ USO Forecast Dashboard.png>)

## Forecasts beyond the H

After the H, place the remaining Kronos candles at their saved exchange-session timestamps with their own OHLC and wicks. For a seven-period forecast this means the next-session H and six later positions where those prices exist. Use light pastel aqua and warm amber distinct from the stronger observed green and red. Respect the existing layer visibility controls. Preserve each saved forecast's model, prices, origin, horizon, and target dates. A replay may show the subsequent observed candles in normal market colors alongside the saved projections. It must continue to distinguish the forecast from what later happened. [Forecast placement and palette](<C:/Users/jerem/Downloads/Candles Forecasting Dashboard.png>)

## Bots and replay

Selecting a native bot displays its actual indicator and settings on the ordinary candle area where it has a price-aligned indicator. The user can inspect its executable behavior in the existing Trading Bots panel. Different bots should look different when they use different indicators. Use the recorded strategy readings for native lines or fills. A missing indicator stays absent.

A saved replay binds the chart to one ticker, selected bot configuration, and decision cutoff. Load the matching saved market forecasts, Count, and model evidence from that cutoff. Forecasts can be shared by multiple bots at the same ticker and cutoff. Their native entries, stops, exits, and exposure are attributable to the selected configuration. **Bot only / With Count** compares the same native strategy with and without the saved Count additions. A recorded harvest marker comes from a real fill that closes Count-added exposure. A protective reset and a positive full harvest have separate labels. Leave the original bot exposure attributable to the bot.

The chart makes the decision sequence inspectable in one place. The user can see **where the bot traded, what the models had said at that point, which Liquidity price was nearby, and what occurred next**. Chart selection and hover change what evidence is displayed. They do not run a study, recalculate forecasts, or place an order.

## Implementation and demo acceptance

1. **Liquidity first.** Show actual historical candles on the existing page. Verify each valid right-wall body against the actual Donchian/ATR interval, the common volume scale, and its source observations. Verify the synchronized price placement, the two POCs, and observed versus projected illumination.
2. **H and forecast next.** Verify the genuine weighted price and the unchanged forecast timestamps. Move the crossbar with a change in the measured mean while the rails stay fixed. Check unanimous and mixed directional tips, missing evidence, the two local volatility mists, and actual contact with a Liquidity Candle.
3. **Bot replay on the same chart.** Verify a real recorded native indicator and native fill, then the exact saved forecast alignment and a recorded harvest. The original selection, drag, and scale interactions must remain usable at wide and narrow pane sizes.

This brief states the design. The first overlay implementation and real-chart verification are separate work. The finished H and combined Liquidity replay require their own visual acceptance.
