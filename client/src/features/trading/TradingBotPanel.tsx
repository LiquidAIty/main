/**
 * Entity: Trading
 * Relationship: Displays the simulation library, bot settings and replay results and isolates forecast controls for the Forecast Models tab.
 */
import React, { useState } from 'react';
import type { ForecastBar } from './KronosForecastPanel';
import type { CountGroup } from './CountEvidence';

export type Bot = { id: string; name: string; rules: string; symbols: string; composable?: boolean; secondTicker?: boolean;
  template?: Partial<BotStrategy>;parameterContract?:ParameterContract;baseBot?:string;settings?:Record<string,number> };
export type ParameterField={key:string;label:string;type:'integer'|'number';default:number;bounds:[number,number];
  targets?:[keyof BotStrategy|'settings',number,keyof Rule][];searchable:boolean;reason?:string|null};
export type ParameterContract={fields:ParameterField[];searchable:boolean;maxParametersPerStudy:number;maxAlternativesPerParameter:number};
export type IndicatorDefinition = { id: string; label: string; category: string; fields: string[]; parameters: string[];
  description: string; configurableLength: boolean; enabled: boolean; reason?: string; warmup?: number | null };
type Rule = { indicator: string; comparison: string; length?: number; fastLength?: number; signalLength?: number; lookback?: number; level?: number; output?: number; inverted?: boolean };
type Group = { match?: 'all'|'any'; rules?: Rule[] };
export type BotStrategy = { entry: Group; short: Group; exit: Group; indicators?: Rule[];
  atrStop?: boolean | null; pyramid?: boolean | null;
  forecast?: {kind:'direction_agrees';component:string} | null };
export function botTemplate(template?: Partial<BotStrategy>): BotStrategy {
  return { entry: template?.entry ?? {}, short: template?.short ?? {}, exit: template?.exit ?? {},
    atrStop: template?.atrStop, pyramid: template?.pyramid, indicators: template?.indicators,
    forecast: template?.forecast?.kind === 'direction_agrees' ? template.forecast : null };
}
type BotOrder = { id: number; orderId: string; timestamp: string; session: string; symbol: string;
  side: string; status: string; orderType?: string };
export type BotFill = BotOrder & {price: number; quantity: number; tradeCost?: number | null };
type EntryForecast = { direction?: string; reason?: string };
export type BotDecision = { session: string; barTimestamp: string | null; action: string; orderId?: string;
  countHarvestEligible?:number; zoneCountRoom?:number;
  positionDirection?: 'long'|'short'|'flat'; stop?: number | null; indicatorTimestamp?: string;
  indicators?: Record<string,{value:number;onPrice:boolean}>;
  eligibleAction?: string; entryPermitted?: boolean; consumed?: string[]; missing?: string[];
  forecasts?: Record<string,EntryForecast> };
export type BotReplay = { endingValue: number; fills: BotFill[]; decisions: BotDecision[]; computeSeconds: number;
  harvests?: {orderId:string;quantity:number;incrementalNet:number;remainingPosition:number;protectedOpening:number;
    harvestKind?:'profit'|'protective-reset';
    liquidityEvidence?: {reasons:string[];boundary?:number|null;normalizedPressure?:number|null;targetQuantity:number}}[];
  orders?: BotOrder[]; metrics?: Record<string,unknown>; equity?: {datetime:string;portfolio_value:number}[] };
export type Simulation = { cutoff: string; origin: ForecastBar; actual: ForecastBar[]; history: ForecastBar[]; capital: number;
  baseline: BotReplay; conditioned?: BotReplay; condition?: BotStrategy['forecast'];
  countEvidence?:CountGroup;
  executionPolicy?: {confidenceCount?: {matchedDecisionBars:number;requestedDecisionBars:number;reason?:string;scope?:string;referenceCutoff?:string}};
  blockedDecisions?: {cutoff:string;session?:string;action:string;matchedBaseline?:boolean;forecasts:Record<string,EntryForecast>}[] };
export type SimulationState = { status: 'queued'|'running'|'complete'|'unavailable'|'error'; data?: Simulation; message?: string };
export const botLayers = {
  entries: 'Entries', exits: 'Exits', adds: 'Adds', harvests:'Harvests', stops: 'Stops', position: 'Position', signals: 'Signals',
} as const;
export type BotLayer = keyof typeof botLayers;
export type BotDisplay = Record<BotLayer, boolean> & { indicators?: Record<string,boolean> };
export const defaultBotDisplay: BotDisplay = { entries: true, exits: true, adds: true, harvests:true, stops: true, position: false, signals: false };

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
const frogFields = [
  { key: 'donchianEntryLength', label: 'Breakout sessions', value: 20, min: 2, max: 120, step: 1 },
  { key: 'donchianExitLength', label: 'Exit channel sessions', value: 10, min: 2, max: 120, step: 1 },
  ...turtleFields.slice(0,3),
];
const frogProtectionFields = [...frogFields, turtleFields[4], ...supertrendFields];
const driftFields = [
  { key: 'targetPercent', label: 'First ticker weight (%)', value: 50, min: 0.1, max: 99.9, step: 0.1 },
  { key: 'driftPercent', label: 'Rebalance drift (%)', value: 5, min: 0.1, max: 99.9, step: 0.1 },
];
const strategyFields = (bot?: Bot) => ['channel_20_10','frogtrader','supertrend_long'].includes(bot?.id??'') ? []
  : bot?.composable ? [...turtleFields, supertrendFields[1]]
  : bot?.id === 'drift_rebalancer' ? driftFields
  : bot?.id === 'classic_60_40' ? driftFields.slice(1) : [];

export function botRunParameters(bot: Bot | undefined, values: Record<string,string>, strategy: BotStrategy) {
  const read = (field: typeof commonFields[number]) => Number(values[field.key] ?? field.value);
  const frog = bot?.id === 'frogtrader';
  const channel = bot?.id === 'channel_20_10';
  const paperLimits = (frog || channel) && values.paperLimits === 'true';
  const combined = frog && paperLimits && values.trendPyramids === 'true';
  const settings = Object.fromEntries((combined?frogProtectionFields:strategyFields(bot))
    .map(field => [field.key, read(field)]));
  for(const field of bot?.parameterContract?.fields??[]){
    if(field.targets?.some(([group])=>group==='settings'))settings[field.key]=Number(values[field.key]??field.default);
  }
  if (channel) settings.system = Number(values.system ?? 1);
  const [capital, feeBps, slippage] = commonFields.map(read);
  return {
    capital, feeBps, slippage, settings:{...settings,...(bot?.composable&&!paperLimits?{strategy}:{}),
      ...(frog?{frogPyramidMode:values.frogPyramidMode==='adaptive'?'adaptive':'raw',frogAtrStop:values.frogAtrStop==='true'}:{})},
    ...(paperLimits?{paperLimit:{
      quoteMaxAgeSeconds:Number(values.quoteMaxAgeSeconds ?? 90),
      capitalLimitPercent:Number(values.capitalLimitPercent ?? 3),
      baseAllocationPercent:Number(values.baseAllocationPercent ?? 2),
      fastExit:combined || values.fastExit === 'true',
      ...(combined ? {trendPyramids:true} : {}),
      ...(bot?.id === 'frogtrader' && values.paperSide === 'short' ? {side:'short'} : {}),
    }}:{}),
  };
}

const comparisons: [string,string][] = [['above','Above'],['below','Below'],['at_least','At least'],['at_most','At most'],
  ['equals','Equals'],['crosses_above','Crosses above'],['crosses_below','Crosses below'],['changes','Changes']];
const ruleDefaults = (indicator: string): Rule => ({indicator,comparison:'above',
  length:indicator==='atr_stop'?14:indicator==='macd_histogram'?26:20,
  fastLength:indicator==='atr_stop'?20:indicator==='macd_histogram'?12:0,
  ...(indicator==='macd_histogram'?{signalLength:9}:{}),
  level:indicator==='rsi'?50:['bands','bollinger_middle','bollinger_width'].includes(indicator)?2:indicator==='atr_stop'?2:0,
  ...(indicator==='bollinger_width'?{lookback:5}:{})});
const groups = [['entry','Long entry'],['short','Short entry'],['exit','Exit']] as const;

function RuleFields({ rule, catalog, onChange, onRemove }: {
  rule: Rule; catalog: IndicatorDefinition[]; onChange: (rule:Rule) => void; onRemove: () => void;
}) {
  const definition = catalog.find(item => item.id === rule.indicator);
  const average = ['ema','sma'].includes(rule.indicator);
  const fastField = average || ['macd','atr_stop'].includes(rule.indicator);
  const threshold = !['supertrend','donchian','sma','ema','obv','macd'].includes(rule.indicator) || !!rule.output;
  const thresholdLabel = ['bands','bollinger_middle','bollinger_width'].includes(rule.indicator) ? 'Deviations'
    : rule.indicator==='atr_stop' ? 'ATR multiple' : rule.indicator==='anchored_vwap' ? 'Tolerance %' : 'Value';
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
    {fastField&&<label>{rule.indicator==='atr_stop'?'Channel':'Fast'} <input aria-label="Fast period, zero uses price" title={rule.indicator==='atr_stop'?'Channel lookback':'Fast period, zero uses price'} type="number" min="0" max="119"
      value={rule.fastLength??0} onChange={event=>onChange({...rule,fastLength:Number(event.target.value)})}/></label>}
    {rule.indicator==='macd'&&<label>Signal <input aria-label="MACD signal period" type="number" min="2" max="120"
      value={rule.signalLength??9} onChange={event=>onChange({...rule,signalLength:Number(event.target.value)})}/></label>}
    {rule.indicator==='bollinger_width'&&<label>Lookback <input aria-label="Bollinger width lookback" type="number" min="1" max="120"
      value={rule.lookback??5} onChange={event=>onChange({...rule,lookback:Number(event.target.value)})}/></label>}
    {threshold&&<label>{thresholdLabel} <input type="number" step="any" value={rule.level??0}
      onChange={event=>onChange({...rule,level:Number(event.target.value)})}/></label>}
    {definition?.category!=='candlestick pattern' && !['supertrend','donchian','sma','ema','rsi','obv','bands','atr','adx','bollinger_middle','bollinger_width','anchored_vwap','atr_stop','macd_histogram'].includes(rule.indicator)&&
      <label>Output <input aria-label="Output index, zero is first" type="number" min="0" max="63" value={rule.output??0}
        onChange={event=>onChange({...rule,output:Number(event.target.value)})}/></label>}
    <button type="button" aria-pressed={!!rule.inverted} onClick={()=>onChange({...rule,inverted:!rule.inverted})}>NOT</button>
    <button type="button" aria-label="Remove rule" onClick={onRemove}>×</button>
  </div>;
}

type Props = { bots: Bot[]; bot: string; second: string; settings: Record<string,string>; disabled: boolean; timeframe: string;
  expandParameters?:boolean;
  separateForecast?:boolean;
  modelReplays: boolean; display: BotDisplay; run?: SimulationState; compare: boolean; strategy: BotStrategy;
  catalog: IndicatorDefinition[]; examples: string[]; directions: { id: string; name: string }[];
  onBot: (id: string) => void; onSecond: (symbol: string) => void; onSetting: (field: string, value: string) => void;
  onModelReplays: (value: boolean) => void; onLayer: (layer: BotLayer, show: boolean) => void;
  onCompare: (value: boolean) => void; onStrategy: (strategy:BotStrategy) => void;
  onIndicator: (label: string, visible: boolean) => void };

export function BotForecastControls({bots,bot,settings,disabled,timeframe,modelReplays,strategy,directions,onSetting,onModelReplays,onStrategy}:
    Pick<Props,'bots'|'bot'|'settings'|'disabled'|'timeframe'|'modelReplays'|'strategy'|'directions'|'onSetting'|'onModelReplays'|'onStrategy'>) {
  const selected = bots.find(item => item.id === bot);
  const frog = bot === 'frogtrader';
  const channel = bot === 'channel_20_10';
  const paperLimits = (frog || channel) && settings.paperLimits === 'true';
  const canFrog=!!selected?.composable&&!selected.secondTicker&&!frog&&!paperLimits&&timeframe==='1Day';
  const editableRules = !!selected?.composable && !!selected?.template && !paperLimits;
  const forecastComponent = strategy.forecast?.kind==='direction_agrees' ? strategy.forecast.component : '';
  return <div className="wb-view-row">
      {bot && <label><input type="checkbox" checked={modelReplays} disabled={disabled}
        onChange={e => onModelReplays(e.target.checked)} /> Include model replays</label>}
      {canFrog&&<label title="Compare the original rules with Count additions using compatible saved daily evidence">
        <input type="checkbox" checked={settings.frogOverlay==='true'} disabled={disabled}
          onChange={e=>onSetting('frogOverlay',String(e.target.checked))} /> Count additions
      </label>}
          {frog&&<label>Add authorization <select value={settings.frogPyramidMode??'raw'} disabled={disabled}
            onChange={e=>onSetting('frogPyramidMode',e.target.value)}>
            <option value="raw">Raw Confidence Count</option><option value="adaptive">Adaptive threshold</option>
          </select></label>}
    {editableRules&&<>
            <label>Entry forecast <select aria-label="Entry forecast" value={forecastComponent}
              onChange={e=>onStrategy({...strategy,forecast:e.target.value?{kind:'direction_agrees',component:e.target.value}:null})}>
              <option value="">None</option>
              {forecastComponent&&!directions.some(item=>item.id===forecastComponent)&&
                <option value={forecastComponent}>Select this model in Forecast Models</option>}
              {directions.map(item=><option key={item.id} value={item.id}>{item.name} agrees</option>)}
            </select></label>
    </>}
  </div>;
}

export function TradingBotPanel({ bots, bot, separateForecast, second, settings, disabled, timeframe, modelReplays, display, run,expandParameters,
  compare, strategy, catalog, examples, directions, onBot, onSecond, onSetting, onModelReplays, onLayer,
  onCompare, onStrategy, onIndicator }: Props) {
  const [indicatorSearch,setIndicatorSearch]=useState('');
  const selected = bots.find(item => item.id === bot);
  const frog = bot === 'frogtrader';
  const channel = bot === 'channel_20_10';
  const paperLimits = (frog || channel) && settings.paperLimits === 'true';
  const combined = frog && paperLimits && settings.trendPyramids === 'true';
  const editableRules = !!selected?.composable && !!selected?.template && !paperLimits;
  const contractFields=(selected?.parameterContract?.fields??[]).filter(field=>field.targets?.some(([group])=>
    group==='settings'||editableRules));
  const getRule=(group:keyof BotStrategy|'settings',index:number)=>group==='indicators'?strategy.indicators?.[index]:
    group==='entry'||group==='exit'||group==='short'?strategy[group].rules?.[index]:undefined;
  const rankedSettings=contractFields;
  const result = run?.data;
  const countEvidence = result?.executionPolicy?.confidenceCount;
  const paired = result?.conditioned;
  const replay = compare && paired ? paired : result?.baseline;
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
      {!separateForecast&&<BotForecastControls {...{bots,bot,settings,disabled,timeframe,modelReplays,strategy,directions,onSetting,onModelReplays,onStrategy}}/>}
    </div>
    {selected && <>
      <p>{timeframe === '1Day' ? selected.rules : 'Select 1D to run this LumiBot strategy.'}</p>
      <details open={expandParameters||undefined}><summary>Parameters</summary>
        <div className="wb-bot-fields">
          {(frog||channel)&&<label><input type="checkbox" checked={paperLimits} disabled={disabled}
            onChange={e=>onSetting('paperLimits',String(e.target.checked))}/> DAY limits</label>}
          {frog&&<label><input type="checkbox" checked={settings.frogAtrStop==='true'} disabled={disabled}
            onChange={e=>onSetting('frogAtrStop',String(e.target.checked))}/> ATR protective stop</label>}
          {frog&&paperLimits&&<label><input type="checkbox" checked={combined} disabled={disabled}
            onChange={e=>onSetting('trendPyramids',String(e.target.checked))}/> Supertrend exit protection</label>}
          {frog&&paperLimits&&<label>Paper side <select value={settings.paperSide??'long'} disabled={disabled}
            onChange={e=>onSetting('paperSide',e.target.value)}>
            <option value="long">Long</option><option value="short">Short</option>
          </select></label>}
          {paperLimits&&<label>{frog?'Extra five-session exit':'Exit rule'} <select value={combined?'true':settings.fastExit ?? 'false'} disabled={disabled||combined}
            onChange={e=>onSetting('fastExit',e.target.value)}>
            <option value="false">{frog?'Off':settings.paperSide==='short'?'Channel high':'Channel low'}</option>
            <option value="true">{settings.paperSide==='short'?'Five-session ceiling':'Five-session floor'}</option>
          </select></label>}
          {rankedSettings.map(field=>{
            const target=field.targets?.[0];
            if(!target)return null;
            const [group,index,key]=target;
            const value=group==='settings'?Number(settings[field.key]??field.default):Number(getRule(group,index)?.[key]??field.default);
            const [min,max]=field.bounds;
            const step=field.type==='integer'?1:Math.max(.001,Math.round((max-min)*100)/10000);
            const change=(next:number)=>{
              if(!Number.isFinite(next)||next<min||next>max||field.type==='integer'&&!Number.isInteger(next))return;
              if(group==='settings'){onSetting(field.key,String(next));return;}
              let draft=strategy;
              for(const [role,offset,property] of field.targets??[]){
                if(role==='entry'||role==='short'||role==='exit'||role==='indicators'){
                  const rules=(role==='indicators'?draft.indicators:draft[role].rules)??[];
                  const edited=rules.map((rule,i)=>i===offset?{...rule,[property]:next}:rule);
                  draft=role==='indicators'?{...draft,indicators:edited}:{...draft,[role]:{...draft[role],rules:edited}};
                }
              }
              onStrategy(draft);
            };
            return <fieldset key={field.key} className="wb-parameter-control"><legend>{field.label}</legend>
              {max>min&&<input type="range" aria-label={`${field.label} slider`} min={min} max={max} step={step}
                disabled={disabled} value={value} onChange={event=>change(event.target.valueAsNumber)}/>}
              <input type="number" aria-label={field.label} min={min} max={max} step={field.type==='integer'?1:'any'}
                disabled={disabled} key={`${selected.id}/${field.key}/${value}`} defaultValue={value}
                onBlur={event=>{if(event.target.validity.valid)change(event.target.valueAsNumber);else event.target.value=String(value);}}
                onKeyDown={event=>{if(event.key==='Enter')event.currentTarget.blur();}}/>
            </fieldset>;
          })}
          {[...(paperLimits?[
            {key:'baseAllocationPercent',label:'Base allocation (%)',value:2,min:0.01,max:3,step:0.01},
            {key:'capitalLimitPercent',label:'Exposure cap (%)',value:3,min:0.01,max:3,step:0.01},
            {key:'quoteMaxAgeSeconds',label:'Quote age limit (seconds)',value:90,min:15,max:86400,step:1},
          ]:[])].map(field => <label key={field.key}>{field.label}
            <input type="number" min={field.min} max={field.max} step={field.step} value={settings[field.key] ?? field.value}
              disabled={disabled} onChange={e => onSetting(field.key, e.target.value)} />
          </label>)}
        </div>
      </details>
      <details><summary>Simulation assumptions</summary><div className="wb-bot-fields">
        {commonFields.map(field=><label key={field.key}>{field.label}
          <input type="number" min={field.min} max={field.max} step={field.step} value={settings[field.key]??field.value}
            disabled={disabled} onChange={event=>onSetting(field.key,event.target.value)}/>
        </label>)}
      </div></details>
      {editableRules&&<details><summary>Strategy rules</summary>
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
          </div>
        </fieldset>
      </details>}
      {editableRules&&<details><summary>Indicator library · {catalog.length}</summary>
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
          {paired&&<div className="wb-bot-overlays" role="group" aria-label="Matched bot replays">
            <button type="button" aria-pressed={!compare} onClick={()=>onCompare(false)}>Bot only</button>
            <button type="button" aria-pressed={compare} onClick={()=>onCompare(true)}>
              {countEvidence?.scope==='additions'?'With Count':'With forecast'}
            </button>
            {countEvidence?.scope!=='additions'&&<span>{result.blockedDecisions?.length||0} matched decisions blocked</span>}
          </div>}
          <strong>{((replay.endingValue / result.capital - 1) * 100).toFixed(2)}%</strong>
          {' · '}${(replay.endingValue-result.capital).toFixed(2)} P&amp;L · {fills.length} fills · {replay.computeSeconds}s
          {countEvidence&&<p>{countEvidence.reason ?? `Count evidence matched ${countEvidence.matchedDecisionBars} of ${countEvidence.requestedDecisionBars} decisions.`}</p>}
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
