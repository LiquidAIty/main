// Entity: Card Profiles
// Relationship: Displays and updates Builder's image or video model through Hermes's existing toolset catalog.

import { useEffect, useState } from 'react';
import { hermesWebappHost } from '../features/hermes/hermesHost';

type MediaToolset = 'image_gen' | 'video_gen';
type MediaModel = { id: string; display: string; price?: string };

export function HermesMediaModel({ toolset, profile, enabled }: {
  toolset: MediaToolset; profile: string; enabled: boolean;
}) {
  const [models, setModels] = useState<MediaModel[]>([]);
  const [current, setCurrent] = useState('');
  const [status, setStatus] = useState<'loading' | 'ready' | 'unavailable' | 'saving'>('loading');
  const title = toolset === 'image_gen' ? 'Image' : 'Video';
  const path = `/api/tools/toolsets/${toolset}`;
  const profileQuery = `?profile=${encodeURIComponent(profile)}`;

  useEffect(() => {
    let active = true;
    setModels([]);
    setCurrent('');
    setStatus('loading');
    try {
      const fetchJSON = hermesWebappHost().fetchJSON;
      if (!fetchJSON) throw new Error('media_models_unavailable');
      void fetchJSON<{ models?: MediaModel[]; current?: string | null }>(`${path}/models${profileQuery}`)
        .then(result => {
          if (!active) return;
          const options = Array.isArray(result.models) ? result.models.filter(model => model && typeof model.id === 'string') : [];
          setModels(options);
          setCurrent(typeof result.current === 'string' ? result.current : '');
          setStatus(options.length ? 'ready' : 'unavailable');
        }).catch(() => { if (active) setStatus('unavailable'); });
    } catch {
      setStatus('unavailable');
    }
    return () => { active = false; };
  }, [path, profileQuery]);

  const selectModel = async (model: string) => {
    if (!models.some(option => option.id === model)) return;
    setStatus('saving');
    try {
      const fetchJSON = hermesWebappHost().fetchJSON;
      if (!fetchJSON) throw new Error('media_models_unavailable');
      const result = await fetchJSON<{ ok?: boolean; model?: string }>(`${path}/model${profileQuery}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model }),
      });
      if (result.ok !== true || result.model !== model) throw new Error('media_model_not_saved');
      setCurrent(result.model);
      setStatus('ready');
    } catch {
      setStatus('unavailable');
    }
  };

  return <div>
    <label htmlFor={`${toolset}-model`} style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>{title} model</label>
    <select id={`${toolset}-model`} aria-label={`${title} model`} value={current}
      disabled={status !== 'ready'} onChange={event => { void selectModel(event.target.value); }}>
      {!current ? <option value="">Select {title.toLowerCase()} model</option> : null}
      {current && !models.some(model => model.id === current) ? <option value={current}>{current} (saved)</option> : null}
      {models.map(model => <option key={model.id} value={model.id}>{model.display || model.id}{model.price ? ` · ${model.price}` : ''}</option>)}
    </select>
    {status === 'unavailable' ? <div role="status" style={{ color: '#80969F', fontSize: 11 }}>{title} models unavailable. Check the generation setup in Hermes.</div> : null}
    {!enabled ? <div role="status" style={{ color: '#80969F', fontSize: 11 }}>{title} generation is off in Tools.</div> : null}
  </div>;
}
