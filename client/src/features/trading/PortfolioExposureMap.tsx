/**
 * Entity: Trading
 * Relationship: Shows broker-held value, pending equity entries, draft targets and cash in the Portfolio's proportional map.
 */
import { useState } from 'react';
import { optionMoney } from './OptionPayoff';
import type { PaperOrder, PaperPosition } from './tradingState';
import type { PortfolioPlan } from './PortfolioPlans';

type View = 'positions' | 'pending' | 'cash';
const axes = {instrument:'Instrument',industry:'Industry',theme:'Theme',holdingPeriod:'Holding period',assetClass:'Asset class',strategy:'Strategy'};
type Axis = keyof typeof axes;
type Deal = {
  id: string;
  symbol: string;
  amount: number;
  tone: 'gain' | 'loss' | 'neutral' | 'pending';
  details: [label: string, value: string][];
  groups?: Partial<Record<Axis,string|null>>;
};
type Region = { x: number; y: number; width: number; height: number };
type Tile = Deal & Region;

const finite = (value: number | null | undefined): value is number => typeof value === 'number' && Number.isFinite(value);
const quantity = (value: number | null) => value?.toLocaleString(undefined, { maximumFractionDigits: 6 }) ?? '—';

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

export default function PortfolioExposureMap({ positions, orders, plans, cash, observedAt }: {
  positions?: PaperPosition[];
  orders?: PaperOrder[] | null;
  plans?: PortfolioPlan[];
  cash?: number | null;
  observedAt?: string | null;
}) {
  const [choice, setChoice] = useState<View>();
  const [selectedId, setSelectedId] = useState<string>();
  const [axis,setAxis] = useState<Axis>('instrument');
  const [groupControls,setGroupControls] = useState(false);
  const held = (positions ?? []).filter(position => finite(position.marketValueUsd) && position.marketValueUsd !== 0);
  const entries = (orders ?? []).filter(order => order.positionIntent === 'buy_to_open' || order.positionIntent === 'sell_to_open');
  const pending = entries.filter(order => finite(order.pendingEntryValueUsd) && order.pendingEntryValueUsd > 0);
  const pendingUnknown = entries.filter(order => !finite(order.pendingEntryValueUsd)).length
    + (orders ?? []).filter(order => !order.positionIntent).length;
  const pendingUsd=pending.reduce((sum,order)=>sum+order.pendingEntryValueUsd!,0);
  const cashAfter=finite(cash)&&orders!=null&&pendingUnknown===0?Math.max(0,cash-pendingUsd):null;
  const groups=(plan:PortfolioPlan|undefined,assetClass?:string|null):Deal['groups']=>({
    assetClass,
    ...plan?.draft.groups,
    theme:plan?.draft.groups?.theme || plans?.find(sleeve=>sleeve.planId===plan?.draft.sleeveId)?.draft.title,
    strategy:plan?.draft.groups?.strategy || plan?.draft.options?.strategy,
  });
  const view = choice ?? (held.length === 0 && pending.length > 0 ? 'pending' : 'positions');
  const available = view === 'positions' ? positions != null : view === 'pending' ? orders != null
    : cashAfter != null;
  const omitted = view === 'positions'
    ? (positions ?? []).filter(position => !finite(position.marketValueUsd)).length
    : view === 'pending' ? pendingUnknown : 0;
  const metrics={positions:'gross market value',pending:'unfilled at entry limits',cash:'cash after priced entry limits'};
  const empty={positions:'No open positions.',pending:'No pending entries.',cash:'No cash after priced entry limits.'};

  const individual: Deal[] = !available ? [] : view === 'positions' ? held.map(position => ({
    id: position.instrumentId || position.symbol, symbol: position.symbol, amount: Math.abs(position.marketValueUsd!),
    tone: (position.unrealizedPnlUsd ?? 0) > 0 ? 'gain' : (position.unrealizedPnlUsd ?? 0) < 0 ? 'loss' : 'neutral',
    details: [['Quantity', quantity(position.quantity)], ['Side', position.side ?? '—'],
      ['Cost basis', optionMoney(position.costBasisUsd)], ['Unrealized P/L', optionMoney(position.unrealizedPnlUsd)]],
    groups:{assetClass:position.assetClass,strategy:position.strategy},
  })) : view === 'pending' ? pending.map(order => ({
    id: order.orderId, symbol: order.symbol, amount: order.pendingEntryValueUsd!, tone: 'pending',
    details: [['Remaining', quantity(order.quantity != null && order.filledQuantity != null ? order.quantity - order.filledQuantity : null)],
      ['Limit', optionMoney(order.limitPrice)], ['Broker status', order.status?.replaceAll('_', ' ') ?? '—'],
      ['Broker order', order.orderId]],
    groups:groups(plans?.find(plan=>plan.planId===order.portfolioPlan?.planId && plan.revision===order.portfolioPlan?.revision),order.assetClass),
  })) : cashAfter! > 0 ? [{id:'cash',symbol:'Cash',amount:cashAfter!,tone:'neutral',
    details:[['Broker cash',optionMoney(cash)],['Priced pending',optionMoney(pendingUsd)]]}] : [];
  const categories=new Map<string,Deal>();
  if (axis !== 'instrument' && view !== 'cash') {
    for (const deal of individual) {
      const symbol=deal.groups?.[axis]?.trim()||'Unassigned';
      const group:Deal=categories.get(symbol)??{id:symbol,symbol,amount:0,tone:deal.tone,details:[]};
      group.amount+=deal.amount;
      group.details.push([deal.symbol,optionMoney(deal.amount)]);
      if (group.tone!==deal.tone) group.tone='neutral';
      categories.set(symbol,group);
    }
  }
  const deals=axis==='instrument'||view==='cash'?individual:[...categories.values()];
  deals.sort((left, right) => right.amount - left.amount || left.id.localeCompare(right.id));
  const total = deals.reduce((sum, deal) => sum + deal.amount, 0);
  const tiles = tileLayout(deals, { x: 0, y: 0, width: 100, height: 100 }, total);
  const selected = deals.find(deal => deal.id === selectedId);
  const compact = (tile: Tile) => tile.width < 14 || tile.height < 16;
  const label = (deal: Deal) => `${deal.symbol} · ${optionMoney(deal.amount)} · ${(deal.amount / total * 100).toFixed(1)}%`;
  const choose = (mode: View) => { setChoice(mode); setSelectedId(undefined); };

  return <section className="portfolio-exposure" aria-label="Exposure map">
    <h3>Exposure map</h3>
    <div className="portfolio-exposure-controls">
      <div role="group" aria-label="Exposure map view">
        <button type="button" aria-pressed={view === 'positions'} onClick={() => choose('positions')}>Open positions</button>
        <button type="button" aria-pressed={view === 'pending'} onClick={() => choose('pending')}>Pending entries</button>
        <button type="button" aria-pressed={view === 'cash'} onClick={() => choose('cash')}>Cash after commitments</button>
      </div>
      {view!=='cash'&&<button type="button" aria-expanded={groupControls} onClick={()=>setGroupControls(!groupControls)}>
        Group by {axes[axis]}</button>}
      {available && (total > 0 || omitted === 0) &&
        <span>{optionMoney(total)} · {metrics[view]}</span>}
    </div>
    {groupControls&&view!=='cash'&&<div className="portfolio-exposure-small" role="group" aria-label="Group exposures by">
      {Object.entries(axes).map(([key,name])=><button type="button" key={key} aria-pressed={axis===key}
        onClick={()=>{setAxis(key as Axis);setSelectedId(undefined);setGroupControls(false);}}>{name}</button>)}
    </div>}
    {tiles.length > 0 && <>
      <div className="portfolio-exposure-map" role="group" aria-label={metrics[view]}>
        {tiles.map(tile => {
          const style = { left: `${tile.x}%`, top: `${tile.y}%`, width: `${tile.width}%`, height: `${tile.height}%` };
          return compact(tile)
            ? <div key={tile.id} className="portfolio-exposure-tile" data-tone={tile.tone} style={style} aria-hidden="true" />
            : <button key={tile.id} type="button" className="portfolio-exposure-tile" data-tone={tile.tone} style={style}
              aria-label={label(tile)} aria-pressed={tile.id === selectedId} onClick={() => setSelectedId(tile.id)}>
              <strong>{tile.symbol}</strong><span>{optionMoney(tile.amount)}</span>
            </button>;
        })}
      </div>
      {tiles.some(compact) && <div className="portfolio-exposure-small" role="group" aria-label="Smaller exposures">
        {tiles.filter(compact).map(tile => <button key={tile.id} type="button" aria-pressed={tile.id === selectedId}
          onClick={() => setSelectedId(tile.id)} aria-label={label(tile)}>{tile.symbol} · {optionMoney(tile.amount)}</button>)}
      </div>}
    </>}
    {!available ? <p>Broker exposure unavailable.</p>
      : tiles.length === 0 && omitted === 0 ? <p>{empty[view]}</p> : null}
    {view==='cash'&&finite(cash)&&<p>Reported broker cash {optionMoney(cash)}</p>}
    {observedAt&&<small>Alpaca · <time dateTime={observedAt}>{new Date(observedAt).toLocaleString()}</time></small>}
    {omitted > 0 && <p>{view === 'positions' ? 'Some positions are missing a market value.' : 'Some orders lack verified entry pricing or terms.'}</p>}
    {selected && <div className="portfolio-exposure-detail" aria-label="Selected exposure">
      <strong>{label(selected)}</strong>
      <dl>{selected.details.map(([name, value],index) => <div key={name+index}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    </div>}
  </section>;
}
