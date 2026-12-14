// Entity: Builder Card
// Relationship: Lets the signed-in workstation owner choose an existing working directory for Builder's terminal in the mounted Project.

import { useEffect, useRef, useState } from 'react';
import { hermesWebappHost } from '../features/hermes/hermesHost';

type Folder = { name: string; path: string; isDirectory: boolean };

export function BuilderDirectory({ value, onChange }: { value: string; onChange: (path: string) => void }) {
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [draft, setDraft] = useState(value);
  const [listed, setListed] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);

  async function browse(path: string) {
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setError(false);
    setListed('');
    setFolders([]);
    try {
      const host = hermesWebappHost();
      if (!host.fetchJSON) throw Error();
      const options = { signal: controller.signal, cache: 'no-store' as const };
      const target = path.trim() || (await host.fetchJSON<{ cwd: string }>(
        '/api/fs/default-cwd?profile=builder', options)).cwd;
      if (!/^(?:[A-Za-z]:[\\/]|\/)/.test(target) || /[\0\r\n]/.test(target)) throw Error();
      const query = new URLSearchParams({ profile: 'builder', path: target });
      const listing = await host.fetchJSON<{ entries: Folder[]; error?: string }>('/api/fs/list?' + query, options);
      if (listing.error || !Array.isArray(listing.entries)) throw Error();
      if (controller.signal.aborted) return;
      setFolders(listing.entries.filter(row => row.isDirectory && row.path && row.name));
      setDraft(target);
      setListed(target);
    } catch {
      if (!controller.signal.aborted) setError(true);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  function finish(path: string) {
    pending.current?.abort();
    setBusy(false);
    setFolders(null);
    setDraft(path);
    if (path !== value) onChange(path);
  }

  return <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr)', gap: 6, minWidth: 0, fontSize: 12 }}>
    <span>Builder working directory</span>
    <span style={{ overflowWrap: 'anywhere' }}>{value || 'Profile default'}</span>
    {folders === null ? <div>
      <button type="button" onClick={() => void browse(value)}>Choose folder</button>
      {value && <button type="button" onClick={() => finish('')}>Use default</button>}
    </div> : <>
      <input aria-label="Folder path" value={draft} disabled={busy} placeholder="Absolute folder path"
        onChange={e => setDraft(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); void browse(draft); } }} />
      <div>
        <button type="button" disabled={busy} onClick={() => void browse(draft)}>Browse</button>
        <button type="button" disabled={busy || !listed || !/[^\\/:][\\/]*$/.test(listed)}
          onClick={() => void browse(listed.replace(/[^\\/]+[\\/]*$/, ''))}>Up</button>
      </div>
      {busy ? <span role="status">Reading folders…</span> : error
        ? <span role="alert">Cannot open this folder. Check its path and Builder’s access.</span>
        : listed === draft && <select size={5} value="" aria-label="Subfolders"
            onChange={e => void browse(e.target.value)} style={{ minWidth: 0, height: 'auto' }}>
            <option disabled value="">{folders.length ? 'Open a subfolder' : 'No subfolders'}</option>
            {folders.map(folder => <option key={folder.path} value={folder.path}>{folder.name}</option>)}
          </select>}
      <div>
        <button type="button" disabled={busy || !listed || listed !== draft} onClick={() => finish(listed)}>Use this folder</button>
        <button type="button" onClick={() => finish(value)}>Cancel</button>
      </div>
    </>}
    <small>Switches Builder’s terminal in this tab. Existing tasks keep their folder. File permissions stay unchanged.</small>
  </div>;
}
