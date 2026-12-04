# Quant optimization UI fine-tuning

The functional work lives in the existing Quant Optimization panel. Its initial study is the full annual comparison. SPY, GLD and USO each supply 1,200 evaluations from 40 bots and 30 configurations. The later Profit 16 studies are separately selectable. Compare points within the selected study and ticker.

- Review the plot at the narrowest panel width. Keep dollar and percentage ticks legible, preserve the bot and market selectors, and leave enough separation for the frontier outlines and overlapping-point count.
- Check contrast between numeric color endpoints and between the base-strategy categories. Keep both the color legend and proportional-area key visible. Preserve keyboard selection and access to every configuration at a tied point.
- Keep study selection, ticker, bot and objective controls beside the chart. Study metadata, configuration details and financial summaries belong in the lower inspector. Retention filtering opens disabled.
- Keep the original strategy and its historical comparator available in the inspector. Show fill, cost and study provenance beside the configuration. Preserve the clone and export controls.
- Exercise Open Demo, Add Ticker and Custom Optimization using the existing slide-under workspace. Keep Main chat and the hieroglyph rail available. A chart mapping change must never submit an evaluation.

Trading owns the financial definitions, qualification rules, objective directions, model roster and evaluation code. X minimizes peak committed principal at cost. Y maximizes after-cost profit. Bubble area scales with maximum percentage drawdown, and the gradient shows net profit divided by peak principal. Connect distinct observed nondominated coordinates only when plotting the two selected objectives. Use outlines for membership, retain all exact ties in the inspector and label multidimensional projections. The two dollar axes, return versus percentage drawdown, and profit versus dollar drawdown all use the same receipt population.

The production components are `client/src/features/trading/QuantOptimization.tsx`, `QuantStudyControls.tsx` and `quantOptimization.css`. The real pilot cells, exact IDs and verified per-bot and cross-bot memberships are in [pilot-results.json](pilot-results.json).
