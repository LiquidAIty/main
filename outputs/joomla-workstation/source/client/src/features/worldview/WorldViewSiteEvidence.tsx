/**
 * Entity: WorldView
 * Relationship: Shows the selected Project's cited site history and forwards a precise location to the existing globe.
 */
import { useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { GodsEyeSelectionRef } from '../../components/worldsignal/GodsEyeSurface';

type Observation = {
  knowId: string; geometryId: string | null; sourcePassageId?: string | null;
  metric: string; value: string; eventAt: string; retrievedAt: string; availableAt?: string | null; quality: string;
  unit?: string | null; previousValue?: string; access: string;
  longitude: number | null; latitude: number | null; precision: string; crs: string | null;
  region?: string | null; locationMethod?: string | null;
  observation: string; citation: { url: string; title: string; publisher: string; publishedAt?: string };
};
type Site = { siteId: string; name: string; latest: Observation; observations: Observation[];
  sourceChecks?: Array<{ url: string; status: string; checkedAt: string; providerLastModified?: string | null }> };

export default function WorldViewSiteEvidence({ projectId, globeReady, onLocate }: {
  projectId: string; globeReady: boolean; onLocate: (selection: GodsEyeSelectionRef) => void;
}) {
  const [query, setQuery] = useState('');
  const [data, setData] = useState<Site[]>();
  const [selected, setSelected] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const site = data?.find(row => row.siteId === selected);
  const point = site?.latest.longitude != null && site.latest.latitude != null
    ? { longitude: site.latest.longitude, latitude: site.latest.latitude } : null;
  const read = async (search: string, siteId?: string) => {
    if (loading) return;
    setLoading(true);
    setError('');
    const params = new URLSearchParams(siteId ? { siteId, checkSources: 'true' } : { query: search });
    try {
      const response = await applicationFetch(`/api/worldview/projects/${encodeURIComponent(projectId)}/sites?${params}`, {
        credentials: 'include',
      });
      const body = await response.json();
      if (!response.ok || !Array.isArray(body.sites)) throw new Error();
      setData(previous => siteId && body.sites[0] ? (previous ?? []).map(row => row.siteId === siteId ? body.sites[0] : row) : body.sites);
    } catch {
      setError('Site observations are unavailable. Last evidence is retained.');
    } finally { setLoading(false); }
  };

  return <details onToggle={event => { if (event.currentTarget.open && data === undefined) void read(''); }}>
    <summary>Site observations</summary>
    <form onSubmit={event => { event.preventDefault(); void read(query); }}>
      <label>Site or connected company <input value={query} onChange={event => setQuery(event.target.value)} maxLength={150} /></label>
      <button type="submit" disabled={loading}>Find sites</button>
    </form>
    {loading && <p role="status">Reading cited observations…</p>}
    {error && <p role="alert">{error}</p>}
    {data?.length === 0 && <p>No cited sites match this Project search.</p>}
    {data && data.length > 0 && <label>Site <select value={selected} onChange={event => setSelected(event.target.value)}>
      <option value="">Select a site</option>{data.map(row => <option key={row.siteId} value={row.siteId}>{row.name}</option>)}
    </select></label>}
    {site && <section aria-label="Selected site evidence">
      <strong>{site.name}</strong>
      <p>{site.latest.value}{site.latest.unit && ` ${site.latest.unit}`} · {site.latest.quality} · {site.latest.eventAt}</p>
      <p>{point ? `${site.latest.precision} point · ${site.latest.crs}` :
        site.latest.region ? `${site.latest.region} · pin unavailable` : 'Location unresolved'}</p>
      {site.latest.locationMethod && <p>{site.latest.locationMethod}</p>}
      {point && <button type="button" disabled={!globeReady} onClick={() => onLocate({ id: site.siteId, label: site.name,
        type: 'site', position: point })}>Locate on globe</button>}
      <button type="button" disabled={loading} onClick={() => void read('', site.siteId)}>Check cited sources</button>
      {site.sourceChecks?.map(check => <p key={check.url}>{new URL(check.url).hostname} · {check.status.replaceAll('_', ' ')} · {check.checkedAt}
        {check.providerLastModified && <> · Source last modified {check.providerLastModified}</>}</p>)}
      <details><summary>History and citations</summary>
        <p>Site <code>{site.siteId}</code></p>
        {site.observations.map(item => <article key={item.knowId}>
          <strong>{item.eventAt} · {item.metric}</strong>
          <p>{item.previousValue && `${item.previousValue} → `}{item.value}{item.unit && ` ${item.unit}`}</p>
          <p>{item.observation}</p>
          <p>{item.citation.publisher}{item.citation.publishedAt && ` · published ${item.citation.publishedAt}`}
            {' · retrieved '}{item.retrievedAt}{item.availableAt && ` · first available ${item.availableAt}`} · {item.access}</p>
          <a href={item.citation.url} target="_blank" rel="noreferrer">{item.citation.title}</a>
          <p>Know <code>{item.knowId}</code></p>
          {item.sourcePassageId && <p>Passage <code>{item.sourcePassageId}</code></p>}
        </article>)}
      </details>
    </section>}
  </details>;
}
