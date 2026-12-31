/**
 * Entity: Trading
 * Relationship: Draws held market value and pending broker entries together on the Portfolio exposure map.
 * Entity: Portfolio
 * Relationship: Distinguishes held exposure, pending entries and missing valuations for the broker positions and orders supplied by the selected Card.
 */
import { optionMoney } from './OptionPayoff';
import type { PaperOrder, PaperPosition } from './tradingState';

type Deal = {
  id: string;
  symbol: string;
  amount: number;
  tone: 'gain' | 'loss' | 'neutral' | 'pending';
};
type Region = { x: number; y: number; width: number; height: number };
type Tile = Deal & Region;

const finite = (value: number | null | undefined): value is number => typeof value === 'number' && Number.isFinite(value);

function tileLayout(deals: Deal[], region: Region, total: number): Tile[] {
  if (deals.length <= 1) return deals.map(deal => ({ ...deal, ...region }));
  let split = 1;
  let left = deals[0].amount;
  while (split < deals.length - 1 && Math.abs(left + deals[split].amount - total / 2) < Math.abs(left - total / 2)) {
    left += deals[split].amount;
    split += 1;
  }
  const fraction = left / total;
  const first = { ...region };
  const second = { ...region };
  if (region.width * 2.4 >= region.height) {
    first.width *= fraction;
    second.width -= first.width;
    second.x += first.width;
  } else {
    first.height *= fraction;
    second.height -= first.height;
    second.y += first.height;
  }
  return [...tileLayout(deals.slice(0, split), first, left), ...tileLayout(deals.slice(split), second, total - left)];
}

export default function PortfolioExposureMap({ positions, orders, selectedSymbol, onSelectSymbol }: {
  positions?: PaperPosition[];
  orders?: PaperOrder[] | null;
  selectedSymbol?: string;
  onSelectSymbol?: (symbol:string)=>void;
}) {
  const deals: Deal[] = [];
  let unpriced = false;
  for (const position of positions ?? []) {
    const value = position.marketValueUsd;
    if (!finite(value)) {
      unpriced = true;
    } else if (value !== 0) {
      const pnl = position.unrealizedPnlUsd ?? 0;
      deals.push({ id: `held:${position.instrumentId || position.symbol}`, symbol: position.symbol,
        amount: Math.abs(value), tone: pnl > 0 ? 'gain' : pnl < 0 ? 'loss' : 'neutral' });
    }
  }
  for (const order of orders ?? []) {
    if (order.positionIntent?.endsWith('_to_close')) continue;
    const value = order.pendingEntryValueUsd;
    if (finite(value) && value > 0) {
      deals.push({ id: `order:${order.orderId}`, symbol: order.symbol, amount: value, tone: 'pending' });
    } else if (!finite(value)) {
      unpriced = true;
    }
  }
  deals.sort((left, right) => right.amount - left.amount || left.id.localeCompare(right.id));
  const total = deals.reduce((sum, deal) => sum + deal.amount, 0);
  const tiles = tileLayout(deals, { x: 0, y: 0, width: 100, height: 100 }, total);

  return <section className="portfolio-exposure" aria-label="Exposure map">
    <h3>Exposure map</h3>
    {tiles.length > 0 && <div className="portfolio-exposure-map" role="group" aria-label="Held value and pending entries">
      {tiles.map(tile => {
        const name = `${tile.symbol} · ${tile.tone === 'pending' ? 'Pending' : 'Held'} · ${optionMoney(tile.amount)}`;
        const TileElement=onSelectSymbol?'button':'div';
        return <TileElement key={tile.id} type={onSelectSymbol?'button':undefined} role={onSelectSymbol?undefined:'img'}
          aria-pressed={onSelectSymbol?selectedSymbol===tile.symbol:undefined} onClick={onSelectSymbol?()=>onSelectSymbol(tile.symbol):undefined}
          aria-label={name} title={name} className="portfolio-exposure-tile" data-tone={tile.tone}
          style={{ left: `${tile.x}%`, top: `${tile.y}%`, width: `${tile.width}%`, height: `${tile.height}%` }}>
          <strong>{tile.symbol}</strong>
          <span>{tile.tone === 'pending' ? 'Pending · ' : ''}{optionMoney(tile.amount)}</span>
        </TileElement>;
      })}
    </div>}
    {positions == null || orders == null ? <p>Broker exposure partially unavailable.</p>
      : !tiles.length && !unpriced ? <p>No open positions or pending entries.</p> : null}
    {unpriced && <p>Some exposures have no observed value.</p>}
  </section>;
}
