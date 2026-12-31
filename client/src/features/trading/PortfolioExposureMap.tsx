/**
 * Entity: Trading
 * Relationship: Draws held market value and pending broker entries together on the Portfolio exposure map.
 * Entity: Portfolio
 * Relationship: Distinguishes held exposure, pending entries and missing valuations for the broker positions and orders supplied by the selected Card.
 */
import { useEffect, useRef, useState } from 'react';
import { optionMoney } from './OptionPayoff';
import { heatTone, positionPnlPct } from './portfolioHeat';
import type { PaperOrder, PaperPosition } from './tradingState';

type Deal = {
  id: string;
  symbol: string;
  amount: number;
  tone: 'neutral' | 'pending';
  pct: number | null;
};
type Region = { x: number; y: number; width: number; height: number };
type Tile = Deal & Region;

const finite = (value: number | null | undefined): value is number => typeof value === 'number' && Number.isFinite(value);

function tileLayout(deals: Deal[], region: Region): Tile[] {
  const total = deals.reduce((sum, deal) => sum + deal.amount, 0);
  if (!total || !deals.length) return [];
  const scale = region.width * region.height / total;
  const areas = deals.map(deal => ({ deal, area: deal.amount * scale }));
  const tiles: Tile[] = [];
  const worst = (row: number[], side: number) => {
    const sum = row.reduce((value, area) => value + area, 0);
    const maximum = Math.max(...row), minimum = Math.min(...row);
    return Math.max(side * side * maximum / (sum * sum), sum * sum / (side * side * minimum));
  };
  let x = region.x, y = region.y, width = region.width, height = region.height;
  let index = 0;
  while (index < areas.length) {
    const side = Math.min(width, height);
    const row = [areas[index].area];
    let next = index + 1;
    while (next < areas.length) {
      const candidate = [...row, areas[next].area];
      if (worst(candidate, side) < worst(row, side)) { row.push(areas[next].area); next += 1; }
      else break;
    }
    const rowSum = row.reduce((value, area) => value + area, 0);
    if (width >= height) {
      const rowWidth = rowSum / height;
      let top = y;
      for (let i = index; i < next; i++) {
        const tileHeight = areas[i].area / rowWidth;
        tiles.push({ ...areas[i].deal, x, y: top, width: rowWidth, height: tileHeight });
        top += tileHeight;
      }
      x += rowWidth; width -= rowWidth;
    } else {
      const rowHeight = rowSum / width;
      let left = x;
      for (let i = index; i < next; i++) {
        const tileWidth = areas[i].area / rowHeight;
        tiles.push({ ...areas[i].deal, x: left, y, width: tileWidth, height: rowHeight });
        left += tileWidth;
      }
      y += rowHeight; height -= rowHeight;
    }
    index = next;
  }
  return tiles;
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
      deals.push({ id: `held:${position.instrumentId || position.symbol}`, symbol: position.symbol,
        amount: Math.abs(value), tone: 'neutral', pct: positionPnlPct(position) });
    }
  }
  for (const order of orders ?? []) {
    if (order.positionIntent?.endsWith('_to_close')) continue;
    const value = order.pendingEntryValueUsd;
    if (finite(value) && value > 0) {
      deals.push({ id: `order:${order.orderId}`, symbol: order.symbol, amount: value, tone: 'pending', pct: null });
    } else if (!finite(value)) {
      unpriced = true;
    }
  }
  deals.sort((left, right) => right.amount - left.amount || left.id.localeCompare(right.id));
  const hasMap = deals.length > 0;
  const mapRef = useRef<HTMLDivElement|null>(null);
  const [aspect, setAspect] = useState(1);
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const measure = () => {
      const box = map.getBoundingClientRect();
      if (box.width > 0 && box.height > 0) setAspect(box.width / box.height);
    };
    measure();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(map);
    window.addEventListener('resize', measure);
    return () => { observer?.disconnect(); window.removeEventListener('resize', measure); };
  }, [hasMap]);
  const layoutWidth = 100 * Math.max(.4, Math.min(8, aspect));
  const tiles = tileLayout(deals, { x: 0, y: 0, width: layoutWidth, height: 100 });

  return <section className="portfolio-exposure" aria-label="Exposure map">
    <h3>Exposure map</h3>
    {tiles.length > 0 && <div ref={mapRef} className="portfolio-exposure-map" role="group" aria-label="Held value and pending entries">
      {tiles.map(tile => {
        const name = `${tile.symbol} · ${tile.tone === 'pending' ? 'Pending' : 'Held'} · ${optionMoney(tile.amount)}`;
        const heat = tile.tone === 'pending' ? heatTone(null) : heatTone(tile.pct);
        const TileElement=onSelectSymbol?'button':'div';
        return <TileElement key={tile.id} type={onSelectSymbol?'button':undefined} role={onSelectSymbol?undefined:'img'}
          aria-pressed={onSelectSymbol?selectedSymbol===tile.symbol:undefined} onClick={onSelectSymbol?()=>onSelectSymbol(tile.symbol):undefined}
          aria-label={name} title={tile.pct==null?name:`${name} · ${tile.pct>0?'+':''}${(tile.pct*100).toFixed(2)}%`}
          className="portfolio-exposure-tile" data-tone={tile.tone}
          style={{ left: `${tile.x/layoutWidth*100}%`, top: `${tile.y}%`, width: `${tile.width/layoutWidth*100}%`, height: `${tile.height}%`,
            background:heat.background, color:heat.color }}>
          <strong>{tile.symbol}</strong>
          {tile.pct!=null?<span>{tile.pct>0?'+':''}{(tile.pct*100).toFixed(2)}%</span>
            : tile.tone==='pending'?<span>Pending</span>:null}
          <small>{optionMoney(tile.amount)}</small>
        </TileElement>;
      })}
    </div>}
    {positions == null || orders == null ? <p>Broker exposure partially unavailable.</p>
      : !tiles.length && !unpriced ? <p>No open positions or pending entries.</p> : null}
    {unpriced && <p>Some exposures have no observed value.</p>}
  </section>;
}
