/**
 * Entity: Automated Trading Bots
 * Relationship: Lists this Project's saved StrategyRules definitions and saves one named strategy definition through the Trading route so the bot appears in trading.list_bots and trading.backtest.
 */

import { useCallback, useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';

type Scope = { projectId: string; deckId: string; cardId: string };
type SavedBot = { botId: string; name: string; updatedAt?: string | null };

const DEFAULT_RULES = JSON.stringify({
  entry: { match: 'all', rules: [{ indicator: 'sma', comparison: 'crosses_above', length: 20, fastLength: 10 }] },
  exit: { match: 'all', rules: [{ indicator: 'sma', comparison: 'crosses_below', length: 20, fastLength: 10 }] },
}, null, 2);

export function SavedStrategyPanel({ scope }: { scope: Scope }) {
  const { projectId, deckId } = scope;
  const [bots, setBots] = useState<SavedBot[]>([]);
  const [name, setName] = useState('');
  const [rules, setRules] = useState(DEFAULT_RULES);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams({ projectId, deckId });
      const response = await applicationFetch(`/api/trading/strategy-definitions?${params}`, { credentials: 'include' });
      const result = await response.json();
      setBots(Array.isArray(result?.bots) ? result.bots : []);
    } catch {
      setBots([]);
    }
  }, [projectId, deckId]);

  useEffect(() => { void load(); }, [load]);

  async function save() {
    let parsed: unknown;
    try {
      parsed = JSON.parse(rules);
    } catch {
      setStatus('Rules must be valid JSON.');
      return;
    }
    setBusy(true);
    setStatus('');
    try {
      const response = await applicationFetch('/api/trading/strategy-definitions', {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId, deckId, name: name.trim(), rules: parsed }),
      });
      const result = await response.json();
      if (!response.ok) {
        setStatus(result?.error || 'The strategy was not saved.');
        return;
      }
      setStatus(`Saved ${result?.definition?.botId || name.trim()}.`);
      setName('');
      await load();
    } catch {
      setStatus('Could not reach the Trading service.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <details data-testid="saved-strategy-panel" style={{ marginTop: 10 }}>
      <summary>My saved strategies ({bots.length})</summary>
      <div style={{ display: 'grid', gap: 8, paddingTop: 8 }}>
        {bots.length ? (
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {bots.map(bot => <li key={bot.botId}><code>{bot.botId}</code> · {bot.name}</li>)}
          </ul>
        ) : <p style={{ margin: 0 }}>No saved strategies in this Project yet.</p>}
        <label>Strategy name
          <input aria-label="Strategy name" value={name} maxLength={80} disabled={busy}
            onChange={event => setName(event.target.value)} />
        </label>
        <label>Strategy rules (JSON)
          <textarea aria-label="Strategy rules JSON" value={rules} rows={8} disabled={busy}
            onChange={event => setRules(event.target.value)} />
        </label>
        <div>
          <button type="button" disabled={busy || !name.trim()} onClick={() => void save()}>Save strategy</button>
          {status && <span role="status" style={{ marginLeft: 8 }}>{status}</span>}
        </div>
      </div>
    </details>
  );
}