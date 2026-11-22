/**
 * Entity: Trading
 * Relationship: Displays the LumiBot library, simulation settings, and recorded replay results in the shared Workbench.
 */
import React, { useState } from 'react';
import type { ForecastBar } from './KronosForecastPanel';
import { CountReadback, type CountResult, type CountSetup } from './DirectionalCountPanel';

export type Bot = { id: string; name: string; rules: string; symbols: string; composable?: boolean; secondTicker?: boolean; countEntryFilter?: boolean;
  template?: Partial<BotStrategy> };
export type IndicatorDefinition = { id: string; label: string; category: string; fields: string[]; parameters: string[];
  description: string; configurableLength: boolean; enabled: boolean; reason?: string; warmup?: number | null };
type Rule = { indicator: string; comparison: string; length?: number; fastLength?: number; level?: number; output?: number; inverted?: boolean };
type Group = { match?: 'all'|'any'; rules?: Rule[] };
export type BotStrategy = { entry: Group; short: Group; exit: Group; indicators?: Rule[];
  atrStop?: boolean | null; pyramid?: boolean | null;
  forecast?: {kind:'direction_agrees';component:string} | {kind:'count_agrees'} | SignedCountRule | null;
  positionCount?: SignedCountRule|null };
type SignedCountRule = {kind:'signed_count';setup?:CountSetup;comparison:'gt'|'lt'|'eq';threshold:number;
  minimumAdmitted:number;minimumQualified:number;onUnavailable:'block'|'bypass'|''};
export function botTemplate(template?: Partial<BotStrategy>): BotStrategy {
  return { entry:{}, short:{}, exit:{}, ...template };
}
type BotOrder = { id: number; orderId: string; timestamp: string; session: string; symbol: string;
  side: string; status: string; orderType?: string };
export type BotFill = BotOrder & {price: number; quantity: number; tradeCost?: number | null };
type EntryForecast = { direction?: string; reason?: string; bullCount?: number; bearCount?: number;
  bullCountCoverage?: number; bearCountCoverage?: number } & Partial<CountResult>;
export type BotDecision = { session: string; barTimestamp: string | null; action: string; orderId?: string;
  positionDirection?: 'long'|'short'|'flat'; stop?: number | null; indicatorTimestamp?: string;
  indicators?: Record<string,{value:number;onPrice:boolean}>;
  eligibleAction?: string; entryPermitted?: boolean; consumed?: string[]; missing?: string[];
  positionCount?: CountResult; countExitMatched?: boolean|null;
  forecasts?: Record<string,EntryForecast> };
export type BotReplay = { endingValue: number; fills: BotFill[]; decisions: BotDecision[]; computeSeconds: number;
  orders?: BotOrder[]; metrics?: Record<string,unknown>; equity?: {datetime:string;portfolio_value:number}[] };
export type Simulation = { cutoff: string; origin: ForecastBar; actual: ForecastBar[]; history: ForecastBar[]; capital: number;
  baseline: BotReplay; conditioned?: BotReplay; condition?: BotStrategy['forecast'];
  blockedDecisions?: {cutoff:string;session?:string;action:string;matchedBaseline?:boolean;forecasts:Record<string,EntryForecast>}[] };
export type SimulationState = { status: 'queued'|'running'|'complete'|'unavailable'|'error'; data?: Simulation; message?: string };
export const botLayers = {
  entries: 'Entries', exits: 'Exits', adds: 'Adds', stops: 'Stops', position: 'Position', signals: 'Signals',
} as const;
export type BotLayer = keyof typeof botLayers;
export type BotDisplay = Record<BotLayer, boolean> & { indicators?: Record<string,boolean> };
export const defaultBotDisplay: BotDisplay = { entries: true, exits: true, adds: true, stops: true, position: false, signals: false };

const commonFields = [
  { key: 'capital', label: 'Capital', value: 10000, min: 1, max: 1000000, step: 1 },
  { key: 'feeBps', label: 'Fee per side (bps)', value: 0, min: 0, max: 1000, step: 0.1 },
  { key: 'slippage', label: 'Slippage (zero for daily fills)', value: 0, min: 0, max: 0, step: 0.01 },
];
const turtleFields = [
  { key: 'atrLength', label: 'ATR length', value: 20, min: 2, max: 60, step: 1 },
  { key: 'unitRiskPercent', label: 'Unit risk (%)', value: 1, min: 0.01, max: 5, step: 0.01 },
  { key: 'stopN', label: 'Stop (N)', value: 2, min: 0.1, max: 10, step: 0.1 },
  { key: 'addN', label: 'Add interval (N)', value: 0.5, min: 0.1, max: 5, step: 0.1 },
  { key: 'maxUnits', label: 'Max units', value: 4, min: 1, max: 8, step: 1 },
];
const supertrendFields = [
  { key: 'trendLength', label: 'ATR length', value: 10, min: 2, max: 60, step: 1 },
  { key: 'trendMultiplier', label: 'ATR multiplier', value: 3, min: 0.1, max: 12, step: 0.1 },
];
const driftFields = [
  { key: 'targetPercent', label: 'First ticker weight (%)', value: 50, min: 0.1, max: 99.9, step: 0.1 },
  { key: 'driftPercent', label: 'Rebalance drift (%)', value: 5, min: 0.1, max: 99.9, step: 0.1 },
];
const strategyFields = (bot?: Bot) => bot?.id === 'channel_20_10' ? turtleFields
  : bot?.id === 'supertrend_long' ? [...supertrendFields, ...turtleFields.slice(1)]
  : bot?.composable ? [...turtleFields, supertrendFields[1]]
  : bot?.id === 'drift_rebalancer' ? driftFields
  : bot?.id === 'classic_60_40' ? driftFields.slice(1) : [];

export function botRunParameters(bot: Bot | undefined, values: Record<string,string>, strategy: BotStrategy) {
  const read = (field: typeof commonFields[number]) => Number(values[field.key] ?? field.value);
  const settings = Object.fromEntries(strategyFields(bot).map(field => [field.key, read(field)]));
  if (bot?.id === 'channel_20_10') settings.system = Number(values.system ?? 1);
  const [capital, feeBps, slippage] = commonFields.map(read);
  return { capital, feeBps, slippage, settings:{...settings,...(bot?.composable?{strategy}:{})} };
}

const comparisons: [string,string][] = [['above','Above'],['below','Below'],['at_least','At least'],['at_most','At most'],
  ['equals','Equals'],['crosses_above','Crosses above'],['crosses_below','Crosses below'],['changes','Changes']];
const ruleDefaults = (indicator: string): Rule => ({indicator,comparison:'above',length:indicator==='rsi'?14:20,
  level:indicator==='rsi'?50:indicator==='bands'?2:0});
const groups = [['entry','Long entry'],['short','Short entry'],['exit','Exit']] as const;

function RuleFields({ rule, catalog, onChange, onRemove }: {
  rule: Rule; catalog: IndicatorDefinition[]; onChange: (rule:Rule) => void; onRemove: () => void;
}) {
  const definition = catalog.find(item => item.id === rule.indicator);
  const average = ['ema','sma'].includes(rule.indicator);
  const threshold = !['supertrend','donchian','sma','ema','obv','macd'].includes(rule.indicator) || !!rule.output;
  return <div className="wb-rule">
    <select aria-label="Rule indicator" value={rule.indicator} onChange={event=>onChange(ruleDefaults(event.target.value))}>
      {!definition && <option value={rule.indicator}>{rule.indicator}</option>}
      {catalog.filter(item=>item.enabled).map(item=><option key={item.id} value={item.id}>{item.label} · {item.category}</option>)}
    </select>
    <select aria-label="Rule comparison" value={rule.comparison} onChange={event=>onChange({...rule,comparison:event.target.value})}>
      {comparisons.map(([value,label])=><option key={value} value={value}>{label}</option>)}
    </select>
    {(definition?.configurableLength||['donchian','bands'].includes(rule.indicator))&&
      <label>Period <input type="number" min="2" max="120" value={rule.length??20}
        onChange={event=>onChange({...rule,length:Number(event.target.value)})}/></label>}
    {average&&<label>Fast <input aria-label="Fast period, zero uses price" title="Zero uses price" type="number" min="0" max="119"
      value={rule.fastLength??0} onChange={event=>onChange({...rule,fastLength:Number(event.target.value)})}/></label>}
    {threshold&&<label>{rule.indicator==='bands'?'Deviations':'Value'} <input type="number" step="any" value={rule.level??0}
      onChange={event=>onChange({...rule,level:Number(event.target.value)})}/></label>}
    {definition?.category!=='candlestick pattern' && !['supertrend','donchian','sma','ema','rsi','obv','bands','atr','adx'].includes(rule.indicator)&&
      <label>Output <input aria-label="Output index, zero is first" type="number" min="0" max="63" value={rule.output??0}
        onChange={event=>onChange({...rule,output:Number(event.target.value)})}/></label>}
    <button type="button" aria-pressed={!!rule.inverted} onClick={()=>onChange({...rule,inverted:!rule.inverted})}>NOT</button>
    <button type="button" aria-label="Remove rule" onClick={onRemove}>×</button>
  </div>;
}

type Props = { bots: Bot[]; bot: string; second: string; settings: Record<string,string>; disabled: boolean; timeframe: string;
  modelReplays: boolean; display: BotDisplay; run?: SimulationState; compare: boolean; strategy: BotStrategy;
  catalog: IndicatorDefinition[]; examples: string[]; directions: { id: string; name: string }[];
  onBot: (id: string) => void; onSecond: (symbol: string) => void; onSetting: (field: string, value: string) => void;
  onModelReplays: (value: boolean) => void; onLayer: (layer: BotLayer, show: boolean) => void;
  onCompare: (value: boolean) => void; onStrategy: (strategy:BotStrategy) => void;
  onIndicator: (label: string, visible: boolean) => void };

export function TradingBotPanel({ bots, bot, second, settings, disabled, timeframe, modelReplays, display, run,
  compare, strategy, catalog, examples, directions, onBot, onSecond, onSetting, onModelReplays, onLayer,
  onCompare, onStrategy, onIndicator }: Props) {
  const [indicatorSearch,setIndicatorSearch]=useState('');
  const selected = bots.find(item => item.id === bot);
  const forecastComponent = strategy.forecast?.kind==='direction_agrees' ? strategy.forecast.component : '';
  const result = run?.data;
  const signedReplay = result?.condition?.kind==='signed_count';
  const countReplay = signedReplay||result?.condition?.kind==='count_agrees';
  const signedRule = strategy.forecast?.kind==='signed_count'?strategy.forecast:null;
  const positionRule = strategy.positionCount;
  const replay = compare && result?.conditioned ? result.conditioned : result?.baseline;
  const fills = replay?.fills || [];
  const readings = new Map<string,{value:number;onPrice:boolean}>();
  replay?.decisions?.forEach(decision=>Object.entries(decision.indicators||{}).forEach(([name,value])=>readings.set(name,value)));
  const updateRule=(key:'entry'|'short'|'exit'|'indicators', index:number, rule?:Rule)=>{
    const rows=key==='indicators'?strategy.indicators||[]:strategy[key].rules||[];
    const edited=rule ? rows.map((value,i)=>i===index?rule:value) : rows.filter((_,i)=>i!==index);
    onStrategy(key==='indicators'?{...strategy,indicators:edited}:{...strategy,[key]:{...strategy[key],rules:edited}});
  };
  return <div className="wb-bot-panel">
    <div className="wb-bot-selector">
      <label>Strategy <select aria-label="Historical strategy" value={bot} disabled={disabled} onChange={e => onBot(e.target.value)}>
        <option value="">No bot</option>{bots.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      {(selected?.secondTicker||bot==='momentum_rotation') && <label>Second ticker <input value={second} disabled={disabled}
        onChange={e => onSecond(e.target.value.toUpperCase())} /></label>}
      {bot && <label><input type="checkbox" checked={modelReplays} disabled={disabled}
        onChange={e => onModelReplays(e.target.checked)} /> Include model replays</label>}
    </div>
    {selected && <>
      <p>{timeframe === '1Day' ? selected.rules : 'Select 1D to run this LumiBot strategy.'}</p>
      <details><summary>Settings</summary>
        <div className="wb-bot-fields">
          {bot === 'channel_20_10' && <label>Channels <select value={settings.system ?? '1'} disabled={disabled}
            onChange={e => onSetting('system', e.target.value)}><option value="1">20 / 10</option><option value="2">55 / 20</option></select></label>}
          {[...commonFields, ...strategyFields(selected)].map(field => <label key={field.key}>{field.label}
            <input type="number" min={field.min} max={field.max} step={field.step} value={settings[field.key] ?? field.value}
              disabled={disabled} onChange={e => onSetting(field.key, e.target.value)} />
          </label>)}
        </div>
      </details>
      {selected.composable&&<details><summary>Strategy rules</summary>
        <fieldset disabled={disabled} className="wb-strategy-rules">
          {groups.map(([key,label])=><section key={key}>
            <header><strong>{label}</strong><select aria-label={label+' combination'} value={strategy[key].match??'all'}
              onChange={e=>onStrategy({...strategy,[key]:{...strategy[key],match:e.target.value as Group['match']}})}>
              <option value="all">AND</option><option value="any">OR</option></select>
              <button type="button" disabled={(strategy[key].rules?.length||0)>=6}
                onClick={()=>onStrategy({...strategy,[key]:{...strategy[key],rules:[...(strategy[key].rules||[]),ruleDefaults('ema')]}})}>Add rule</button>
            </header>
            {(strategy[key].rules||[]).map((rule,index)=><RuleFields key={index} rule={rule} catalog={catalog}
              onChange={value=>updateRule(key,index,value)} onRemove={()=>updateRule(key,index)}/>)}
          </section>)}
          <div className="wb-bot-overlays">
            <label><input type="checkbox" checked={strategy.atrStop??(bot==='channel_20_10')}
              onChange={e=>onStrategy({...strategy,atrStop:e.target.checked})}/> ATR stop</label>
            <label><input type="checkbox" checked={strategy.pyramid??(bot==='channel_20_10')}
              onChange={e=>onStrategy({...strategy,pyramid:e.target.checked})}/> Pyramid</label>
            <label>Entry forecast <select aria-label="Entry forecast" value={signedRule?'signed_count':
              strategy.forecast?.kind==='count_agrees'?'count_agrees':forecastComponent}
              onChange={e=>onStrategy({...strategy,forecast:e.target.value==='signed_count'?{kind:'signed_count',comparison:'gt',threshold:0,
                minimumAdmitted:0,minimumQualified:0,onUnavailable:''}:
                e.target.value?{kind:'direction_agrees',component:e.target.value}:null})}>
              <option value="">None</option>
              {selected.countEntryFilter&&<option value="signed_count">Signed Count</option>}
              {strategy.forecast?.kind==='count_agrees'&&<option value="count_agrees" disabled>Previous Count pilot · choose a new rule</option>}
              {forecastComponent&&!directions.some(item=>item.id===forecastComponent)&&
                <option value={forecastComponent}>Select this model in Forecast Models</option>}
              {directions.map(item=><option key={item.id} value={item.id}>{item.name} agrees</option>)}
            </select></label>
          </div>
          {signedRule&&<>
            <label>Count comparison <select value={signedRule.comparison} onChange={event=>
              onStrategy({...strategy,forecast:{...signedRule,comparison:event.target.value as SignedCountRule['comparison']}})}>
              <option value="gt">Greater than</option><option value="lt">Less than</option><option value="eq">Equals</option>
            </select></label>
            <label>Threshold <input type="number" step="1" value={signedRule.threshold} onChange={event=>
              onStrategy({...strategy,forecast:{...signedRule,threshold:Number(event.target.value)}})}/></label>
            <label>Minimum admitted <input type="number" min="0" max="100" value={signedRule.minimumAdmitted} onChange={event=>
              onStrategy({...strategy,forecast:{...signedRule,minimumAdmitted:Number(event.target.value)}})}/></label>
            <label>Minimum qualified <input type="number" min="0" max="100" value={signedRule.minimumQualified} onChange={event=>
              onStrategy({...strategy,forecast:{...signedRule,minimumQualified:Number(event.target.value)}})}/></label>
            <label>When Count is unavailable <select value={signedRule.onUnavailable} onChange={event=>
              onStrategy({...strategy,forecast:{...signedRule,onUnavailable:event.target.value as SignedCountRule['onUnavailable']}})}>
              <option value="">Choose a policy</option><option value="block">Block entry</option><option value="bypass">Use ordinary RSI rule</option>
            </select></label>
          </>}
          {selected.countEntryFilter&&(!strategy.forecast||signedRule)&&<div>
            <label><input type="checkbox" checked={!!positionRule} onChange={event=>onStrategy({...strategy,
              positionCount:event.target.checked?{kind:'signed_count',comparison:'lt',threshold:0,
                minimumAdmitted:0,minimumQualified:0,onUnavailable:'bypass'}:null})}/> Use Count for an additional exit</label>
            {positionRule&&<>
              <label>Exit comparison <select value={positionRule.comparison} onChange={event=>onStrategy({...strategy,
                positionCount:{...positionRule,comparison:event.target.value as SignedCountRule['comparison']}})}>
                <option value="gt">Greater than</option><option value="lt">Less than</option><option value="eq">Equals</option>
              </select></label>
              <label>Exit threshold <input type="number" step="1" value={positionRule.threshold} onChange={event=>onStrategy({...strategy,
                positionCount:{...positionRule,threshold:Number(event.target.value)}})}/></label>
              <p>When Count is unavailable the ordinary exit and stop rules apply.</p>
            </>}
          </div>}
        </fieldset>
      </details>}
      {selected.composable&&<details><summary>Indicator library · {catalog.length}</summary>
        <input aria-label="Find an indicator" placeholder="Find an indicator" value={indicatorSearch} onChange={e=>setIndicatorSearch(e.target.value)}/>
        <div className="wb-indicator-catalog">
          {catalog.filter(item=>(item.label+' '+item.id+' '+item.category).toLowerCase().includes(indicatorSearch.toLowerCase()))
            .map(item=><div key={item.id}>
              <strong>{item.label}</strong> · {item.category}
              <button type="button" disabled={disabled||!item.enabled||(strategy.indicators?.length||0)>=12}
                onClick={()=>onStrategy({...strategy,indicators:[...(strategy.indicators||[]),ruleDefaults(item.id)]})}>Track</button>
              <small>{item.reason||item.description} · {item.fields.join(', ')}{item.warmup? ` · Default period ${item.warmup}`:''}</small>
            </div>)}
        </div>
        {(strategy.indicators||[]).map((rule,index)=><RuleFields key={index} rule={rule} catalog={catalog}
          onChange={value=>updateRule('indicators',index,value)} onRemove={()=>updateRule('indicators',index)}/>)}
      </details>}
      <div className="wb-bot-overlays" role="group" aria-label="Bot chart layers">
        {(Object.keys(botLayers) as BotLayer[]).map(layer => <button key={layer} type="button" aria-pressed={display[layer]}
          onClick={() => onLayer(layer, !display[layer])}>{botLayers[layer]}</button>)}
      </div>
      <div aria-label="Bot replay result">
        {result && replay ? <>
          {result.conditioned&&<div className="wb-bot-overlays" role="group" aria-label="Matched bot replays">
            <button type="button" aria-pressed={!compare} onClick={()=>onCompare(false)}>{signedReplay?'Baseline RSI':'Bot only'}</button>
            <button type="button" aria-pressed={compare} onClick={()=>onCompare(true)}>{signedReplay?'RSI + signed Count':countReplay?'With Count':'With forecast'}</button>
            <span>{result.blockedDecisions?.length||0} {countReplay?'entries':'matched decisions'} blocked</span>
          </div>}
          {countReplay&&!!result.blockedDecisions?.length&&<details><summary>Blocked entries</summary>
            {result.blockedDecisions.map(block=>{
              const signal=block.forecasts.count;
              return <p key={block.cutoff+':'+block.action}>{block.session||block.cutoff} · {block.action}
                {signal?.bullCount!==undefined&&` · Bull ${signal.bullCount} (${signal.bullCountCoverage} votes) · Bear ${signal.bearCount} (${signal.bearCountCoverage} votes)`}
                {' · '}{signal?.reason||signal?.direction}
                {block.matchedBaseline&&' · Baseline took this entry'}</p>;
            })}
          </details>}
          <strong>{((replay.endingValue / result.capital - 1) * 100).toFixed(2)}%</strong>
          {' · '}${(replay.endingValue-result.capital).toFixed(2)} P&amp;L · {fills.length} fills · {replay.computeSeconds}s
          {readings.size>0&&<div className="wb-bot-overlays" role="group" aria-label="Indicator layers">
            {[...readings].map(([label,value])=><button type="button" key={label} aria-pressed={display.indicators?.[label]!==false}
              onClick={()=>onIndicator(label,display.indicators?.[label]===false)}>{label} {value.value.toPrecision(4)}</button>)}
          </div>}
          <details><summary>Fills and decisions</summary>
            {fills.map(fill => <p key={fill.id}>{fill.session} · {fill.symbol} · {fill.side} {fill.quantity} @ {fill.price.toFixed(2)}
              {typeof fill.tradeCost==='number' ? ` · Fee ${fill.tradeCost.toFixed(2)}` : ''}</p>)}
            {(replay.decisions || []).map((decision,index) => <p key={decision.session+':'+index}>
              {decision.session} · {decision.action}{decision.positionDirection ? ` · ${decision.positionDirection}` : ''}
              {typeof decision.stop === 'number' ? ` · Stop ${decision.stop.toFixed(2)}` : ''}
              {!!decision.consumed?.length&&` · Forecast ${Object.values(decision.forecasts||{}).map(item=>item.direction).join(', ')}${decision.entryPermitted?'':' blocked '+decision.eligibleAction}`}
              {!!decision.missing?.length&&' · Forecast unavailable at decision cutoff'}
            </p>)}
            {signedReplay&&replay.decisions?.filter(decision=>decision.forecasts?.count?.votes).map(decision=>
              <details key={decision.session+':'+decision.eligibleAction}><summary>{decision.session} · {decision.entryPermitted?'Permitted':'Vetoed'} · {decision.eligibleAction}</summary>
                {decision.forecasts?.count?.reason&&<p>{decision.forecasts.count.reason}</p>}
                <CountReadback result={decision.forecasts?.count as CountResult}/></details>)}
            {signedReplay&&replay.decisions?.filter(decision=>decision.positionCount).map(decision=>
              <details key={decision.session+':position'}><summary>{decision.session} · Open position
                {decision.countExitMatched?' · Count exit matched':''}</summary><CountReadback result={decision.positionCount}/></details>)}
          </details>
          {!!replay.orders?.length&&<details><summary>Order events</summary>
            {replay.orders.map(order=><p key={order.id}>{order.session} · {order.symbol} · {order.side} · {order.orderType} · {order.status}</p>)}
          </details>}
          <details><summary>Equity and drawdown</summary><pre>{JSON.stringify(replay.metrics,null,2)}</pre>
            {replay.equity?.map((point,index)=><p key={index}>{point.datetime} · {point.portfolio_value?.toFixed(2)}</p>)}
          </details>
        </> : run?.message || (run ? `Replay ${run.status}` : 'Select a dated backtest to inspect the bot replay.')}
      </div>
    </>}
    {examples.length>0&&<details><summary>Installed LumiBot example inventory · {examples.length}</summary>
      <p>The Strategy picker lists the examples wired to this daily equity replay. The other installed scripts span broker demos, options, crypto, futures, external agents, and separate market sessions.</p>
      <div className="wb-indicator-catalog">{examples.map(example=><div key={example}>{example}</div>)}</div>
    </details>}
  </div>;
}
