/**
 * Entity: WorldView
 * Relationship: Hosts the one Earth workspace, its Project layers, WorldSignals reads and controls in the shared Inspector, and relays scoped saved-Card actions through the mounted bridge.
 */

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import scopedWorldViewStyles from 'virtual:worldview-native-css';
import inspectorOverrides from './worldviewInspector.css?raw';
import WorldViewSiteEvidence from './WorldViewSiteEvidence';
import { applicationFetch } from '../../lib/applicationApi';
import type { WorldViewFeature } from '../../components/worldsignal/loadWorldViewNative';

import GodsEyeSurface, {
  type GodsEyeBridge,
  type GodsEyeCommandResult,
  type GodsEyeLayerState,
  type GodsEyeSelectionRef,
} from '../../components/worldsignal/GodsEyeSurface';
import { GraphPaperBackground } from '../../components/graph/GraphCanvasChrome';
import { GraphNavigationControls } from '../../components/graph/GraphCanvasChrome';
import {
  loadProjectWorldview,
  setProjectWorldviewCapability,
  type ProjectWorldviewState,
} from './projectWorldview';

type WorldViewSurfaceProps = {
  projectId: string | null;
  cardId: string | null;
  onBridgeChange?: (bridge: GodsEyeBridge | null) => void;
  inspectorContainer: HTMLElement | null;
};

const INSPECTOR_TABS = [
  { id: 'data', label: 'Data' },
  { id: 'explore', label: 'Explore' },
  { id: 'view', label: 'View' },
  { id: 'scenes', label: 'Scenes' },
  { id: 'cameras', label: 'Cameras' },
  { id: 'selection', label: 'Selection' },
] as const;
type InspectorTab = typeof INSPECTOR_TABS[number]['id'];
const observationSources = [
  ['weather_alerts', 'US weather alerts'],
  ['volcanoes', 'Volcano catalog'],
  ['earthquakes', 'Earthquakes · magnitude 2.5+'],
  ['radar_scenes', 'Gulf Coast · radar scenes'],
  ['gulf_imagery', 'Gulf Coast · optical imagery'],
  ['sites', 'KnowGraph · study locations'],
  ['tanker_calls', 'US tanker traffic'],
  ['crude_stocks', 'US commercial crude stocks'],
  ['crude_flows', 'US crude flows'],
];
type ObservationRead = {
  projectId: string; source: string; provider: string; retrievedAt: string;
  sourceUrl: string; scope: string; sourceCount: number;
  features: WorldViewFeature[]; rows: string[];
};
const inspectorStyles = `${scopedWorldViewStyles.replaceAll('#worldview-gods-eye-root', '#worldview-inspector-controls')}\n${inspectorOverrides}`;
const NAVIGATION_INSET = 16;

type ViewRect = Pick<DOMRect, 'left' | 'top' | 'right' | 'bottom' | 'width' | 'height'>;

function visibleRect(pane: ViewRect, clip: ViewRect): ViewRect {
  const left = Math.max(pane.left, clip.left);
  const right = Math.min(pane.right, clip.right);
  const top = Math.max(pane.top, clip.top);
  const bottom = Math.min(pane.bottom, clip.bottom);
  return { left, right, top, bottom, width: Math.max(0, right - left), height: Math.max(0, bottom - top) };
}

function navigationPlacement(pane: ViewRect, clip: ViewRect, drawer: ViewRect | null,
  control: ViewRect): { right: number; bottom: number } | null {
  const exposed = visibleRect(pane, clip);
  if (!exposed.width || !exposed.height || !control.width || !control.height) return null;
  const overlap = drawer ? visibleRect(exposed, drawer) : null;
  const areas = !overlap?.width || !overlap.height ? [exposed] : [
    { left: exposed.left, right: overlap.left, top: exposed.top, bottom: exposed.bottom },
    { left: overlap.right, right: exposed.right, top: exposed.top, bottom: exposed.bottom },
    { left: exposed.left, right: exposed.right, top: exposed.top, bottom: overlap.top },
    { left: exposed.left, right: exposed.right, top: overlap.bottom, bottom: exposed.bottom },
  ];
  const fits = areas.filter((area) => area.right - area.left >= control.width + NAVIGATION_INSET * 2
    && area.bottom - area.top >= control.height + NAVIGATION_INSET * 2);
  fits.sort((a, b) => (exposed.right - a.right) + (exposed.bottom - a.bottom)
    - (exposed.right - b.right) - (exposed.bottom - b.bottom));
  const target = fits[0];
  return target ? {
    right: pane.right - target.right + NAVIGATION_INSET,
    bottom: pane.bottom - target.bottom + NAVIGATION_INSET,
  } : null;
}

export default function WorldViewSurface({ projectId, cardId, onBridgeChange, inspectorContainer }: WorldViewSurfaceProps) {
  const bridgeRef = useRef<GodsEyeBridge | null>(null);
  const globePaneRef = useRef<HTMLDivElement | null>(null);
  const inspectorControlsRef = useRef<HTMLDivElement | null>(null);
  const inspectorAttachmentRef = useRef<{ detach: () => void } | null>(null);
  const satelliteViewRequestRef = useRef<string | null>(null);
  const currentProjectRef = useRef(projectId);
  const confirmedProjectRef = useRef<ProjectWorldviewState | null>(null);
  const nextProjectWriteRef = useRef(0);
  const ownedLayerWritesRef = useRef(new Map<string, {
    projectId: string;
    queued: boolean | null;
  }>());
  const [sourceVersion, setSourceVersion] = useState<string | null>(null);
  const [navigationPosition, setNavigationPosition] = useState<{ right: number; bottom: number } | null>(null);
  const [layerState, setLayerState] = useState<GodsEyeLayerState | null>(null);
  const layerStateRef = useRef(layerState);
  layerStateRef.current = layerState;
  const [selection, setSelection] = useState<GodsEyeSelectionRef | null>(null);
  const [surfaceError, setSurfaceError] = useState<string | null>(null);
  const [projectWorldview, setProjectWorldview] = useState<ProjectWorldviewState | null>(null);
  const [projectWorldviewLoading, setProjectWorldviewLoading] = useState(false);
  const [projectWorldviewError, setProjectWorldviewError] = useState<string | null>(null);
  const [layerApplyErrors, setLayerApplyErrors] = useState<Record<string, string>>({});
  const [layerPersistenceErrors, setLayerPersistenceErrors] = useState<Record<string, string>>({});
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('data');
  const [observationSource, setObservationSource] = useState(observationSources[0][0]);
  const [observations, setObservations] = useState<ObservationRead | null>(null);
  const [reading, setReading] = useState(false);
  const [readError, setReadError] = useState('');
  const observationRequest = useRef<AbortController | null>(null);
  const activeRead = observations?.projectId === projectId ? observations : null;
  const [pendingLayers, setPendingLayers] = useState<Record<string, {
    requestId: string;
    enabled: boolean;
    phase: 'saving' | 'applying';
  }>>({});

  currentProjectRef.current = projectId;

  useEffect(() => {
    setObservations(null);
    setReadError('');
    setReading(false);
    return () => observationRequest.current?.abort();
  }, [projectId, cardId]);

  function displayRead(body: ObservationRead | null) {
    const count = bridgeRef.current?.displayObservations?.(body?.features ?? []) ?? 0;
    if (body && count !== body.features.length) throw new Error('worldview_features_unavailable');
    setObservations(body);
    setReadError('');
    return count;
  }

  async function readObservations() {
    if (!projectId || reading) return;
    const pending = new AbortController();
    observationRequest.current = pending;
    setReading(true);
    setReadError('');
    try {
      const result = await applicationFetch(
        `/api/worldview/projects/${encodeURIComponent(projectId)}/observations?source=${encodeURIComponent(observationSource)}`,
        { credentials: 'include', signal: pending.signal },
      );
      if (!result.ok) throw new Error();
      const body: ObservationRead = await result.json();
      if (body.projectId !== projectId || body.source !== observationSource ||
          !Array.isArray(body.features) || !Array.isArray(body.rows)) throw new Error();
      if (!pending.signal.aborted) displayRead(body);
    } catch {
      if (!pending.signal.aborted) setReadError('This source is unavailable. No new observations were added.');
    } finally {
      if (observationRequest.current === pending) {
        observationRequest.current = null;
        setReading(false);
      }
    }
  }

  useEffect(() => {
    bridgeRef.current?.selectInspectorTab(inspectorTab);
  }, [inspectorTab]);

  useLayoutEffect(() => {
    const pane = globePaneRef.current;
    const controls = pane?.querySelector<HTMLElement>('[data-testid="graph-navigation-controls"]');
    if (!pane || !controls) return;
    const clip = pane.closest<HTMLElement>('[data-companion-visible-viewport="true"]');
    const drawer = inspectorContainer?.closest<HTMLElement>('[data-testid="workspace-inspector-drawer"]');
    const update = () => {
      const placement = navigationPlacement(
        pane.getBoundingClientRect(),
        clip?.getBoundingClientRect() ?? pane.getBoundingClientRect(),
        drawer?.dataset.open === 'true' ? drawer.getBoundingClientRect() : null,
        controls.getBoundingClientRect(),
      );
      setNavigationPosition((current) => current?.right === placement?.right
        && current?.bottom === placement?.bottom ? current : placement);
    };
    update();
    const resize = typeof ResizeObserver === 'function' ? new ResizeObserver(update) : null;
    for (const element of [pane, clip, drawer, controls]) if (element) resize?.observe(element);
    const mutation = drawer && typeof MutationObserver === 'function'
      ? new MutationObserver(update) : null;
    if (drawer) mutation?.observe(drawer, { attributes: true, attributeFilter: ['data-open', 'style'] });
    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    return () => {
      resize?.disconnect();
      mutation?.disconnect();
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
    };
  }, [inspectorContainer, sourceVersion]);

  useEffect(() => {
    inspectorAttachmentRef.current?.detach();
    inspectorAttachmentRef.current = null;
    if (!inspectorContainer || !sourceVersion) return;
    try {
      inspectorAttachmentRef.current = inspectorControlsRef.current
        ? bridgeRef.current?.attachInspectorControls(inspectorControlsRef.current) ?? null
        : null;
      bridgeRef.current?.selectInspectorTab(inspectorTab);
    } catch (error) {
      setSurfaceError(error instanceof Error ? error.message : 'WorldView controls unavailable');
    }
    return () => {
      inspectorAttachmentRef.current?.detach();
      inspectorAttachmentRef.current = null;
    };
  }, [inspectorContainer, sourceVersion]);

  const navigate = (name: string, args: Record<string, unknown> = {}) => {
    const bridge = bridgeRef.current;
    if (!bridge) return;
    void bridge.executeAction(name, args).then((result) => {
      if (result && typeof result === 'object' && 'ok' in result && result.ok === false) {
        setSurfaceError('error' in result && typeof result.error === 'string'
          ? result.error : 'WorldView navigation failed');
        return;
      }
      setSurfaceError(null);
    }).catch((error) => {
      setSurfaceError(error instanceof Error ? error.message : 'WorldView navigation failed');
    });
  };

  useEffect(() => {
    if (!projectId) return;
    let active = true;
    satelliteViewRequestRef.current = null;
    confirmedProjectRef.current = null;
    ownedLayerWritesRef.current.clear();
    setProjectWorldview(null);
    setProjectWorldviewLoading(true);
    setProjectWorldviewError(null);
    setLayerApplyErrors({});
    setLayerPersistenceErrors({});
    setPendingLayers({});
    void loadProjectWorldview(projectId).then((state) => {
      if (!active || currentProjectRef.current !== projectId) return;
      if (confirmedProjectRef.current?.projectId === projectId) {
        setProjectWorldviewLoading(false);
        return;
      }
      confirmedProjectRef.current = state;
      setProjectWorldview(state);
      setProjectWorldviewLoading(false);
    }).catch((error) => {
      if (!active || currentProjectRef.current !== projectId) return;
      setProjectWorldviewLoading(false);
      setProjectWorldviewError(error instanceof Error ? error.message : 'project_worldview_load_failed');
    });
    return () => { active = false; };
  }, [projectId]);

  const sourceReady = Boolean(sourceVersion && layerState?.sourceStateReady);
  // Explicit, one-shot map-source override: ?mapStack=osm|photoreal calls the same
  // bridge action as the MAP SOURCE chips once the globe is ready, then drops the
  // parameter so a later chip choice is not re-asserted by a stale query.
  useEffect(() => {
    if (!sourceReady) return;
    const params = new URLSearchParams(window.location.search);
    const requested = params.get('mapStack');
    if (requested !== 'osm' && requested !== 'photoreal') return;
    navigate('set_map_stack', { stack: requested });
    params.delete('mapStack');
    const query = params.toString();
    window.history.replaceState(window.history.state, '',
      `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
  }, [sourceReady]);

  const projectReady = projectWorldview?.projectId === projectId;
  useEffect(() => {
    const bridge = bridgeRef.current;
    if (!bridge || !sourceReady || !projectReady || !projectId || !cardId) {
      onBridgeChange?.(null);
      return;
    }
    const guarded: GodsEyeBridge = { ...bridge,
      executeAction: (name, args, options) => {
        const confirmed = confirmedProjectRef.current;
        if (currentProjectRef.current !== projectId || confirmed?.projectId !== projectId
          || bridgeRef.current !== bridge || options?.signal?.aborted)
          return Promise.reject(new Error('worldview_view_changed'));
        if (name === 'show_observations') {
          const data = args?.observations as ObservationRead | undefined;
          if (!data || data.projectId !== projectId || !observationSources.some(([key]) => key === data.source)
              || !Array.isArray(data.features) || data.features.length > 50 || !Array.isArray(data.rows))
            return Promise.reject(new Error('worldview_observations_invalid'));
          if (!(confirmed.capabilities.find(item => item.capabilityId === data.source)?.enabled ?? confirmed.defaultEnabled))
            return Promise.reject(new Error('worldview_source_disabled'));
          if (observationRequest.current) return Promise.reject(new Error('worldview_view_busy'));
          const count = displayRead(data);
          setObservationSource(data.source);
          return Promise.resolve({ ok: true, source: data.source, displayed: count,
            references: data.features.map(feature => feature.id), retrievedAt: data.retrievedAt });
        }
        const disabledLayerIds = (layerStateRef.current?.sources || []).filter(source =>
          !(confirmed.capabilities.find(entry => entry.capabilityId === source.id)?.enabled
            ?? confirmed.defaultEnabled)).map(source => source.id);
        return bridge.executeAction(name, name === 'fly_to_location' ? { ...args, waitForArrival: true } : args,
          { ...options, disabledLayerIds });
      },
    };
    onBridgeChange?.(guarded);
    return () => { onBridgeChange?.(null); };
  }, [projectId, cardId, sourceReady, projectReady, onBridgeChange]);
  const acceptCapability = (savedProjectId: string, capability: ProjectWorldviewState['capabilities'][number]) => {
    const current = confirmedProjectRef.current;
    if (!current || current.projectId !== savedProjectId
      || currentProjectRef.current !== savedProjectId) return;
    const next = {
      ...current,
      capabilities: [
        ...current.capabilities.filter((entry) => entry.capabilityId !== capability.capabilityId),
        capability,
      ],
    };
    confirmedProjectRef.current = next;
    setProjectWorldview(next);
    setLayerPersistenceErrors((current) => {
      const nextErrors = { ...current };
      delete nextErrors[capability.capabilityId];
      return nextErrors;
    });
  };
  const restoreConfirmedLayer = async (
    savedProjectId: string, layerId: string, previousEnabled: boolean,
  ) => {
    let confirmed = confirmedProjectRef.current;
    try {
      const refreshed = await loadProjectWorldview(savedProjectId);
      if (currentProjectRef.current !== savedProjectId) return;
      confirmed = refreshed;
      confirmedProjectRef.current = refreshed;
      setProjectWorldview(refreshed);
    } catch { /* Use the last confirmed read, never an optimistic local value. */ }
    if (currentProjectRef.current !== savedProjectId) return;
    const enabled = confirmed?.projectId === savedProjectId
      ? confirmed.capabilities.find((entry) => entry.capabilityId === layerId)?.enabled
        ?? confirmed.defaultEnabled
      : previousEnabled;
    const requestId = bridgeRef.current?.setLayerVisibility(layerId, enabled, {
      origin: 'restore',
    });
    if (requestId) {
      setPendingLayers((current) => ({
        ...current, [layerId]: { requestId, enabled, phase: 'applying' },
      }));
    } else {
      setLayerApplyErrors((current) => ({
        ...current, [layerId]: 'Project choice could not be restored to the globe.',
      }));
    }
  };
  const handleResult = (result: GodsEyeCommandResult) => {
    if (result.schemaVersion === 'gev.direct.layer-visibility.result.v1' && result.layerId) {
      if (result.requestId === satelliteViewRequestRef.current) {
        if (result.ok) {
          const requestId = bridgeRef.current?.setSatelliteParams({
            catalog: 'core', showPoints: true, showOrbits: true,
          });
          satelliteViewRequestRef.current = requestId ?? null;
          if (!requestId) setSurfaceError('Satellite view is unavailable');
        } else {
          satelliteViewRequestRef.current = null;
          setSurfaceError(result.error || 'Satellite view could not be enabled');
        }
      }
      setPendingLayers((current) => {
        if (current[result.layerId!]?.requestId !== result.requestId) return current;
        const next = { ...current };
        delete next[result.layerId!];
        return next;
      });
      setLayerApplyErrors((current) => {
        const next = { ...current };
        if (result.ok) delete next[result.layerId!];
        else next[result.layerId!] = result.error || 'Layer update failed';
        return next;
      });
      return;
    }
    if (result.schemaVersion === 'gev.direct.satellite-params.result.v1'
      && result.requestId === satelliteViewRequestRef.current) {
      satelliteViewRequestRef.current = null;
      if (result.ok) navigate('satellite_overview');
      else setSurfaceError(result.error || 'Satellite view could not be prepared');
      return;
    }
    if (!result.ok) setSurfaceError(result.error || 'WorldView command failed');
    else setSurfaceError(null);
  };

  useEffect(() => {
    if (!projectId || !sourceReady || !projectWorldview
      || projectWorldview.projectId !== projectId || !layerState) return;
    const sourcesById = new Map(layerState.sources.map((source) => [source.id, source]));
    const requests: Record<string, {
      requestId: string;
      enabled: boolean;
      phase: 'applying';
    }> = {};
    const resolvedErrors: string[] = [];
    for (const capability of projectWorldview.capabilities) {
      const source = sourcesById.get(capability.capabilityId);
      if (!source) continue;
      if (source.enabled === capability.enabled) {
        if (layerApplyErrors[source.id]) resolvedErrors.push(source.id);
        continue;
      }
      if (pendingLayers[source.id] || layerApplyErrors[source.id]) continue;
      const requestId = bridgeRef.current?.setLayerVisibility(source.id, capability.enabled, {
        origin: 'restore',
      });
      if (requestId) {
        requests[source.id] = { requestId, enabled: capability.enabled, phase: 'applying' };
      } else {
        setLayerApplyErrors((current) => ({
          ...current,
          [source.id]: 'Project setting is saved, but the map layer is not ready.',
        }));
      }
    }
    if (Object.keys(requests).length > 0) {
      setPendingLayers((current) => ({ ...current, ...requests }));
    }
    if (resolvedErrors.length > 0) {
      setLayerApplyErrors((current) => {
        const next = { ...current };
        for (const sourceId of resolvedErrors) delete next[sourceId];
        return next;
      });
    }
  }, [layerApplyErrors, layerState, pendingLayers, projectId, projectWorldview, sourceReady]);

  const handleNativeVisibility = (change: { layerId: string; enabled: boolean }) => {
    if (!projectId || !sourceVersion) return;
    const existing = ownedLayerWritesRef.current.get(change.layerId);
    if (existing?.projectId === projectId) {
      existing.queued = change.enabled;
      return;
    }
    const job = { projectId, queued: null as boolean | null };
    ownedLayerWritesRef.current.set(change.layerId, job);
    const saveRequestId = `project-worldview-native-${++nextProjectWriteRef.current}`;
    setPendingLayers((current) => ({
      ...current,
      [change.layerId]: {
        requestId: saveRequestId, enabled: change.enabled, phase: 'saving',
      },
    }));
    void (async () => {
      let enabled = change.enabled;
      while (currentProjectRef.current === projectId) {
        try {
          if (confirmedProjectRef.current?.projectId !== projectId) {
            const state = await loadProjectWorldview(projectId);
            if (currentProjectRef.current !== projectId) break;
            confirmedProjectRef.current = state;
            setProjectWorldview(state);
            setProjectWorldviewLoading(false);
          }
          const capability = await setProjectWorldviewCapability(projectId, change.layerId, enabled);
          acceptCapability(projectId, capability);
          setLayerApplyErrors((current) => {
            const next = { ...current };
            delete next[change.layerId];
            return next;
          });
        } catch {
          if (job.queued === null) {
            await restoreConfirmedLayer(projectId, change.layerId, !enabled);
            setLayerPersistenceErrors((current) => ({
              ...current,
              [change.layerId]: 'Could not save the layer choice. Project setting restored.',
            }));
          }
        }
        const queued = job.queued;
        if (queued === null) break;
        enabled = queued;
        job.queued = null;
      }
      if (ownedLayerWritesRef.current.get(change.layerId) === job) {
        ownedLayerWritesRef.current.delete(change.layerId);
      }
      if (currentProjectRef.current === projectId) {
        setPendingLayers((current) => {
          if (current[change.layerId]?.requestId !== saveRequestId) return current;
          const next = { ...current };
          delete next[change.layerId];
          return next;
        });
      }
    })();
  };

  if (!projectId || !cardId) {
    return <section style={styles.unavailable}>
      <strong>WorldView Card is not connected</strong>
      <span>The globe opens only from a saved Card presentation attachment.</span>
    </section>;
  }

  return <section style={styles.root} aria-label="WorldView workspace">
    <div ref={globePaneRef} style={styles.globePane}>
      <GodsEyeSurface
        ref={bridgeRef}
        projectId={projectId}
        cardId={cardId}
        onReady={(version) => {
          setSourceVersion(version);
          setSurfaceError(null);
        }}
        onBridgeUnavailable={() => {
          observationRequest.current?.abort();
          setObservations(null);
          satelliteViewRequestRef.current = null;
          inspectorAttachmentRef.current?.detach();
          inspectorAttachmentRef.current = null;
          setSourceVersion(null);
          setLayerState(null);
          setSelection(null);
          setPendingLayers({});
          onBridgeChange?.(null);
        }}
        onSelectionChange={setSelection}
        onLayerStateChange={setLayerState}
        onLayerVisibilityChange={handleNativeVisibility}
        onCommandResult={handleResult}
        onError={(error) => setSurfaceError(`${error.code}: ${error.message}`)}
      />
      <div aria-hidden="true" style={{ position: 'absolute', inset: 0, zIndex: 2, pointerEvents: 'none', opacity: 0.55 }}>
        <GraphPaperBackground background="transparent" intensity={65} />
      </div>
      {sourceVersion ? <GraphNavigationControls
        style={{ right: navigationPosition?.right, bottom: navigationPosition?.bottom,
          visibility: navigationPosition ? 'visible' : 'hidden' }}
        onZoomIn={() => navigate('adjust_camera_zoom', { direction: 'in', amount: 'little' })}
        onZoomOut={() => navigate('adjust_camera_zoom', { direction: 'out', amount: 'little' })}
        onFit={() => navigate('zoom_to_globe')}
      /> : null}
      {inspectorContainer ? createPortal(<>
        <style data-worldview-inspector-styles>{inspectorStyles}</style>
        <div style={styles.drawerBody}>
          <div role="tablist" aria-label="WorldView inspector" style={styles.tabs}>
            {INSPECTOR_TABS.map((tab) => <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={inspectorTab === tab.id}
              onClick={() => setInspectorTab(tab.id)}
              style={{ ...styles.tab, ...(inspectorTab === tab.id ? styles.tabSelected : {}) }}
            >{tab.label}</button>)}
          </div>
          {inspectorTab === 'data' && <details>
            <summary style={{ cursor: 'pointer', paddingBlock: 5 }}>WorldSignals{activeRead ? ' · ' + activeRead.provider : ''}</summary>
            <div style={{ display: 'grid', gap: 7, paddingBlock: 6 }}>
              <select aria-label="Observation source" value={observationSource} disabled={reading}
                style={{ width: '100%', minWidth: 0 }}
                onChange={event => { setObservationSource(event.target.value); setReadError(''); }}>
                {observationSources.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
              <div style={{ display: 'flex', gap: 8 }}>
                <button type="button" style={styles.action} onClick={readObservations} disabled={!sourceVersion || reading}>
                  {reading ? 'Reading…' : activeRead?.source === observationSource ? 'Refresh' : 'Load observations'}
                </button>
                {activeRead && <button type="button" style={styles.action} disabled={reading}
                  onClick={() => displayRead(null)}>Clear</button>}
              </div>
              {readError && <span role="alert" style={styles.error}>{readError}</span>}
              {activeRead && <section style={{ display: 'grid', gap: 5 }}>
                <strong>{observationSources.find(([key]) => key === activeRead.source)?.[1]}</strong>
                <span>{activeRead.provider} · {new Date(activeRead.retrievedAt).toLocaleString()}</span>
                <span>{activeRead.scope}</span>
                {activeRead.features.length > 0 && <label>Locate
                  <select value="" style={{ width: '100%' }} onChange={event => {
                    const item = activeRead.features.find(feature => feature.id === event.target.value);
                    if (!item || !event.target.value) return;
                    if (item.point) {
                      bridgeRef.current?.focusSelection({ type: 'site', id: item.id,
                        label: item.label, position: { longitude: item.point[0], latitude: item.point[1] } });
                    } else if (item.bounds) {
                      const [west, south, east, north] = item.bounds;
                      void bridgeRef.current?.executeAction('fly_to_location', {
                        longitude: (west + east) / 2, latitude: (south + north) / 2, rangeM: 400000,
                      }).catch(() => setReadError('Unable to focus this region.'));
                    }
                  }}>
                    <option disabled value="">{activeRead.features.length} on globe</option>
                    {activeRead.features.map(feature => <option key={feature.id} value={feature.id}>{feature.label}</option>)}
                  </select>
                </label>}
                {!!activeRead.rows.length && <div style={{ maxHeight: 140, overflowY: 'auto' }}>
                  {activeRead.rows.map((row, i) => <div key={i} style={{ paddingBlock: 3 }}>{row}</div>)}
                </div>}
              </section>}
            </div>
          </details>}
          {inspectorTab === 'view' ? <button
              type="button"
              style={styles.action}
              disabled={!sourceVersion}
              onClick={() => {
                const requestId = bridgeRef.current?.setLayerVisibility('satellites', true, { origin: 'user' });
                if (requestId) satelliteViewRequestRef.current = requestId;
                else setSurfaceError('Satellite view is unavailable');
              }}
            >Satellite view</button> : null}
          <div ref={inspectorControlsRef} id="worldview-inspector-controls" />
          {projectWorldviewLoading ? <div>Loading Project sources…</div> : null}
          {surfaceError ? <div role="alert" style={styles.error}>{surfaceError}</div> : null}
          {projectWorldviewError
            ? <div role="alert" style={styles.error}>Project WorldView: {projectWorldviewError}</div>
            : null}
          {Object.entries(layerApplyErrors).map(([layerId, error]) => (
            <small key={layerId} role="alert" style={styles.error}>{layerId}: {error}</small>
          ))}
          {Object.entries(layerPersistenceErrors).map(([layerId, error]) => (
            <small key={layerId} role="alert" style={styles.error}>{layerId}: {error}</small>
          ))}
          {inspectorTab === 'selection' ? <>
            <WorldViewSiteEvidence key={projectId} projectId={projectId} globeReady={!!sourceVersion} onLocate={target => {
              if (!bridgeRef.current?.focusSelection(target)) setSurfaceError('WorldView focus is unavailable');
            }} />
            <div style={styles.selection}>
              <strong>Selected entity</strong>
              {selection ? <>
                <span>{selection.label || selection.id} · {selection.type}</span>
                <button
                  type="button"
                  disabled={!selection.position || !sourceVersion}
                  onClick={() => {
                    const requestId = bridgeRef.current?.focusSelection(selection);
                    if (!requestId) setSurfaceError('WorldView focus is unavailable');
                  }}
                  style={styles.action}
                >Focus</button>
              </> : <span>No selection.</span>}
            </div>
          </> : null}
        </div>
      </>, inspectorContainer) : null}
    </div>
  </section>;
}

const styles: Record<string, React.CSSProperties> = {
  root: { display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', height: '100%', minHeight: 0, background: 'var(--paper-base, #050b10)', color: '#d9f7f2' },
  globePane: { position: 'relative', minWidth: 0, minHeight: 0 },
  action: { border: '1px solid rgba(114,215,199,.45)', borderRadius: 7, padding: '4px 9px', color: '#d9f7f2', background: 'rgba(5,11,16,.82)', cursor: 'pointer' },
  error: { color: '#f39b73' },
  drawerBody: { display: 'grid', gap: 12, fontSize: 12 },
  tabs: { display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 5 },
  tab: { border: '1px solid rgba(126,232,226,.16)', borderRadius: 8, padding: '7px 4px', color: '#9db9bd', background: 'rgba(8,20,26,.45)', cursor: 'pointer', fontSize: 11 },
  tabSelected: { border: '1px solid rgba(126,232,226,.55)', color: '#e4fbf7', background: 'rgba(35,111,119,.28)' },
  selection: { display: 'grid', gap: 8, paddingTop: 12, borderTop: '1px solid rgba(114,215,199,.2)' },
  unavailable: { display: 'grid', placeContent: 'center', gap: 6, height: '100%', padding: 24, textAlign: 'center', color: '#78929c', background: '#050b10' },
};
