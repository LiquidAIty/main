/**
 * Entity: Trading
 * Relationship: Edits settings sent to Quant for a new Count run and its entry-size preview.
 */

type Action = 'exit' | 'pyramid';
type Threshold = { mode: 'adaptive' | 'manual'; manual: string; historyLength: string; halfLife: string; uniform: boolean };
type Settings = {
  fitWindow: string; fitHalfLife: string; latestShare: string;
  kronosHorizon: string; kronosDecay: string;
  thresholds: Record<Action, Threshold>; entryBase: string;
  enabled: Record<'entry' | Action, boolean>;
  selectedModelsOnly?: boolean;
};

export const defaultCountSettings: Settings = {
  fitWindow: '30', fitHalfLife: '15', latestShare: String(1/3),
  kronosHorizon: '7', kronosDecay: '0.5', entryBase: '',
  enabled: {entry:false,exit:true,pyramid:true},
  thresholds: {
    exit: { mode: 'adaptive', manual: '-0.5', historyLength: '30', halfLife: '15', uniform: false },
    pyramid: { mode: 'adaptive', manual: '1', historyLength: '30', halfLife: '15', uniform: false },
  },
};

export function countRunSettings(settings: Settings) {
  function numeric(raw: string, label: string, valid: (number: number) => boolean) {
    const value=Number(raw);
    if (!raw.trim() || !Number.isFinite(value) || !valid(value)) throw new Error(`Check ${label}.`);
    return value;
  }
  const positive=(value: number)=>value>0;
  const whole=(value: number)=>Number.isInteger(value)&&positive(value);
  const threshold=(action: Action)=>{
    const {mode,manual,historyLength,halfLife,uniform}=settings.thresholds[action];
    return {mode,manual:numeric(manual,`${action} threshold`,action==='exit'?value=>value<=0:positive),
      historyLength:numeric(historyLength,`${action} history length`,whole),
      halfLife:uniform?null:numeric(halfLife,`${action} half-life`,positive)};
  };
  return {
    fitness:{window:numeric(settings.fitWindow,'fit history length',whole),
      halfLife:numeric(settings.fitHalfLife,'fit half-life',positive),
      latestShare:numeric(settings.latestShare,'newest result weight',value=>value>=0&&value<=1)},
    thresholds:{exit:threshold('exit'),pyramid:threshold('pyramid')},
    kronos:{horizon:numeric(settings.kronosHorizon,'Kronos candle count',value=>whole(value)&&value<=64),
      decay:numeric(settings.kronosDecay,'Kronos decay',value=>value>=0&&value<1)},
    management:{...settings.enabled,...(settings.entryBase.trim()?{
      baseInvestmentUsd:numeric(settings.entryBase,'original base investment',value=>value>0&&value<=1e8),
    }:{})},
  };
}

export function CountSettings({ value, onChange, disabled, initiallyOpen }: {
  value: Settings; onChange: (next: Settings) => void; disabled: boolean; initiallyOpen?: boolean;
}) {
  const input=(label: string, current: string, update: (next: string) => void, step: number | 'any' = 1)=>
    <label>{label} <input type="number" step={step} value={current}
      onChange={event=>update(event.target.value)} /></label>;
  const update=(key: Exclude<keyof Settings,'thresholds'|'enabled'|'selectedModelsOnly'>, next: string)=>onChange({...value,[key]:next});
  const enabled=(key: keyof Settings['enabled'], label: string)=><label>
    <input type="checkbox" checked={value.enabled[key]} onChange={event=>onChange({
      ...value,enabled:{...value.enabled,[key]:event.target.checked},
    })}/> {label}
  </label>;
  const action=(key: Action, label: string)=>{
    const row=value.thresholds[key];
    const change=(patch: Partial<Threshold>)=>onChange({...value,thresholds:{...value.thresholds,[key]:{...row,...patch}}});
    return <fieldset className="wb-layer-settings" disabled={disabled}>
      <legend>{label}</legend>
      {enabled(key,`Use ${label.toLowerCase()}`)}
      <label>Mode <select value={row.mode} onChange={event=>change({mode:event.target.value==='manual'?'manual':'adaptive'})}>
        <option value="adaptive">Adaptive</option><option value="manual">Manual</option>
      </select></label>
      {input(row.mode==='manual'?'Threshold':'Fallback threshold',row.manual,manual=>change({manual}),'any')}
      {row.mode==='adaptive'&&<>
        {input('Decision history',row.historyLength,historyLength=>change({historyLength}))}
        <label><input type="checkbox" checked={row.uniform} onChange={event=>change({uniform:event.target.checked})}/> Equal weights</label>
        {!row.uniform&&input('Decision half-life',row.halfLife,halfLife=>change({halfLife}),'any')}
      </>}
    </fieldset>;
  };
  return <details open={initiallyOpen}>
    <summary>Confidence Count settings</summary>
    <p>Settings apply when you initialize the next Count run.</p>
    <label><input type="checkbox" disabled={disabled} checked={value.selectedModelsOnly??false}
      onChange={event=>onChange({...value,selectedModelsOnly:event.target.checked})}/>
      Use only the Count models selected in Forecast Models</label>
    <fieldset className="wb-layer-settings" disabled={disabled}>
      <legend>Adaptive fit</legend>
      {input('Resolved predictions',value.fitWindow,next=>update('fitWindow',next))}
      {input('Older results half-life',value.fitHalfLife,next=>update('fitHalfLife',next),'any')}
      {input('Newest result weight (0–1)',value.latestShare,next=>update('latestShare',next),'any')}
    </fieldset>
    {action('exit','Count exits')}
    {action('pyramid','Count pyramiding')}
    <fieldset className="wb-layer-settings" disabled={disabled}>
      <legend>Entry sizing</legend>
      {enabled('entry','Use Count entry sizing')}
      {input('Original base investment (USD)',value.entryBase,next=>update('entryBase',next),'any')}
    </fieldset>
    <fieldset className="wb-layer-settings" disabled={disabled}>
      <legend>Kronos</legend>
      {input('Kronos forecast candles',value.kronosHorizon,next=>update('kronosHorizon',next))}
      {input('Kronos future decay (0–1)',value.kronosDecay,next=>update('kronosDecay',next),'any')}
    </fieldset>
    <p>Entry orders and native additions use 1 + sizing Count. A sizing Count of zero keeps the bot’s original amount. Later Kronos candles contribute to sizing.</p>
  </details>;
}
