/**
 * Entity: Automated Trading Bots
 * Relationship: Copies a Quant bot draft into a named Project StrategyRules definition, lists saved strategies and reopens their current or previous versions through the Trading route.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { BotStrategy } from './TradingBotPanel';

type Scope = { projectId: string; deckId: string; cardId: string };
type SavedVersion = {version:number;name?:string;rules?:BotStrategy;baseBot?:string;settings?:Record<string,number>};
type SavedBot = {botId:string;name:string;rules?:BotStrategy;version?:number;baseBot?:string;settings?:Record<string,number>;previousVersions?:SavedVersion[]};

export function SavedStrategyPanel({scope,strategy,sourceName,baseBot,settings,canSave,onOpen,onOpenBot,onSaved}:{
    scope:Scope;strategy:BotStrategy;sourceName?:string;baseBot?:string;settings?:Record<string,number>;canSave:boolean;
    onOpen:(rules:BotStrategy,id:string)=>void;onOpenBot?:(id:string,definition?:SavedBot)=>void;onSaved?:()=>void}) {
  const { projectId, deckId } = scope;
  const [bots, setBots] = useState<SavedBot[]>([]);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [opened,setOpened] = useState(false);
  const nameInput = useRef<HTMLInputElement>(null);
  const hasDefinition = !!baseBot || !!strategy.entry.rules?.length;

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams({ projectId, deckId });
      const response = await applicationFetch(`/api/trading/strategy-definitions?${params}`, { credentials: 'include' });
      const result = await response.json();
      if(!response.ok||!Array.isArray(result.bots))throw new Error(result.error||'Saved strategies are unavailable.');
      setBots(result.bots);
    } catch(error) {
      setStatus(error instanceof Error?error.message:'Saved strategies are unavailable.');
    }
  }, [projectId, deckId]);

  useEffect(() => { if(opened)void load(); }, [load,opened]);

  async function save() {
    setBusy(true);
    setStatus('');
    try {
      const response = await applicationFetch('/api/trading/strategy-definitions', {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(baseBot ? { projectId, deckId, name: name.trim(), baseBot, settings }
          : { projectId, deckId, name: name.trim(), rules: strategy }),
      });
      const result = await response.json();
      if (!response.ok) {
        setStatus(result?.error || 'The strategy was not saved.');
        return;
      }
      setStatus(`Saved ${name.trim()} · v${result?.definition?.version??1}.`);
      setName('');
      onSaved?.();
      await load();
    } catch {
      setStatus('Could not reach the Trading service.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section data-testid="saved-strategy-panel" className="saved-strategy-copy">
      <div className="forecast-topbar quant-backtests-toolbar">
        <label>Copy name<input ref={nameInput} aria-label="Strategy name" placeholder={`${sourceName??'Strategy'} copy`}
          value={name} maxLength={80} disabled={busy} onChange={event => setName(event.target.value)} /></label>
        <button type="button" disabled={busy||!canSave||!hasDefinition} title={
          canSave?'Name and save a separate strategy from this draft.':'Copy is available for indicator-rule strategies.'}
          onClick={() => {
            if(!name.trim())setName(`${sourceName??'Strategy'} copy`.slice(0,80));
            setStatus('');
            requestAnimationFrame(()=>nameInput.current?.focus());
          }}>Make a copy</button>
        <button type="button" disabled={busy||!canSave||!hasDefinition||!name.trim()}
          onClick={() => void save()}>Save new strategy</button>
        {status && <span role="status">{status}</span>}
      </div>
      {!canSave&&<small>Copies are available for templates with an executable parameter contract.</small>}
      <details onToggle={event=>{if(event.currentTarget.open)setOpened(true);}}>
        <summary>Saved strategies</summary>
        <div style={{ display: 'grid', gap: 8, paddingTop: 8 }}>
          {bots.length ? (
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {bots.map(bot => <li key={bot.botId}><button type="button" disabled={busy} onClick={()=>{
                setName(bot.name);setStatus('');
                if(bot.baseBot)onOpenBot?.(bot.botId,bot);else if(bot.rules)onOpen(bot.rules,bot.botId);
              }}>{bot.name} · v{bot.version??1}</button>
                {!!bot.previousVersions?.length&&<select aria-label={`${bot.name} previous versions`} value="" onChange={event=>{
                  const previous=bot.previousVersions?.find(version=>String(version.version)===event.target.value);
                  if(previous){setName(bot.name);setStatus(`Opened v${previous.version} as a draft.`);
                    if(previous.baseBot)onOpenBot?.(bot.botId,{...bot,...previous,name:bot.name,botId:bot.botId});
                    else if(previous.rules)onOpen(previous.rules,bot.botId);}
                }}><option value="">Previous versions</option>{bot.previousVersions.map(version=>
                  <option key={version.version} value={version.version}>v{version.version}</option>)}</select>}
              </li>)}
            </ul>
          ) : <p style={{ margin: 0 }}>No saved strategies in this Project yet.</p>}
        </div>
      </details>
    </section>
  );
}
