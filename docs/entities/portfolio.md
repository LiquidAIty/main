# Portfolio

Shows positions, pending orders and exposure and opens saved analysis in the Options editor.

## Source

- [`client/src/features/trading/PortfolioExposureMap.tsx`](../../client/src/features/trading/PortfolioExposureMap.tsx)

  Distinguishes held exposure, pending entries and missing valuations for the broker positions and orders supplied by the selected Card.

- [`client/src/pages/tradingui.tsx`](../../client/src/pages/tradingui.tsx)

  Presents positions, working orders and broker exposure and opens saved Portfolio analysis drafts in the shared Options editor.

## Associated tests

- [`client/src/features/trading/PortfolioExposureMap.spec.tsx`](../../client/src/features/trading/PortfolioExposureMap.spec.tsx)
- [`client/src/pages/tradingui.spec.tsx`](../../client/src/pages/tradingui.spec.tsx)

## Related Entities

- [Trading](trading.md) shares [`PortfolioExposureMap.tsx`](../../client/src/features/trading/PortfolioExposureMap.tsx).
