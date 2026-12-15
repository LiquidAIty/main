/**
 * Entity: Project Knowledge Graph
 * Relationship: This file keeps the 3D renderer mounted and binds its camera and shared graph presentation to the Inspector.
 */

import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { createKnowledgeGraphWebGL, type GalaxyPerspective } from './knowledgeGraphWebGL';
import type { GraphDepthScene } from './knowledgeGraphSpatialLayout';
import type { KnowledgePresentation } from './knowledgeRange';
import type { GraphActivityHome, GraphActivityPositions } from './MagneticGraphActivity';

export type DepthCamera = Pick<ReturnType<typeof createKnowledgeGraphWebGL>, 'captureCamera' | 'restoreCamera'>;

export default function KnowledgeGraphDepthView({ scene, cameraRef, activityHomes, active, selectedId, selectedEdgeId, subjects, labels,
  font, labelDensity, presentation, activityPositions, range, onNode, onEdge, onClear }: {
  scene: GraphDepthScene;
  cameraRef?: RefObject<DepthCamera | null>;
  activityHomes?: readonly GraphActivityHome[];
  active: boolean;
  selectedId: string | null;
  selectedEdgeId: string | null;
  subjects?: ReadonlySet<string> | null;
  labels: boolean;
  font?: number;
  labelDensity?: number;
  presentation: KnowledgePresentation;
  activityPositions?: RefObject<GraphActivityPositions | null>;
  range?: ReactNode;
  onNode: (id: string, details: boolean) => void;
  onEdge: (id: string, memberIds?: string[]) => void;
  onClear: () => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const labelCanvas = useRef<HTMLCanvasElement>(null);
  const view = useRef<ReturnType<typeof createKnowledgeGraphWebGL> | null>(null);
  const callbacks = useRef({ onNode, onEdge, onClear });
  callbacks.current = { onNode, onEdge, onClear };
  const [error, setError] = useState<string | null>(null);
  const [perspective, setPerspective] = useState<GalaxyPerspective | null>('top');

  useEffect(() => {
    const surface = canvas.current, overlay = labelCanvas.current;
    if (!surface || !overlay) return undefined;
    let renderer: ReturnType<typeof createKnowledgeGraphWebGL>;
    try {
      renderer = createKnowledgeGraphWebGL(surface, overlay, {
        node: (id, details) => callbacks.current.onNode(id, details),
        edge: (id, members) => callbacks.current.onEdge(id, members), clear: () => callbacks.current.onClear(),
        camera: setPerspective,
      });
    } catch {
      setError('3D needs WebGL in this browser. Use 2D to continue.');
      return undefined;
    }
    view.current = renderer;
    if (cameraRef) cameraRef.current = renderer;
    const lost = () => { renderer.setActive(false); setError('The 3D graphics context was lost. Use 2D to continue.'); };
    surface.addEventListener('webglcontextlost', lost);
    return () => {
      if (cameraRef) cameraRef.current = null;
      surface.removeEventListener('webglcontextlost', lost);
      renderer.destroy();
      view.current = null;
    };
  }, [cameraRef]);

  useEffect(() => { view.current?.setScene(scene); }, [scene]);
  useEffect(() => { view.current?.setActivityHomes(activityHomes ?? []); }, [activityHomes]);
  useEffect(() => { view.current?.setKnowledgePresentation(presentation); }, [presentation]);
  useEffect(() => { view.current?.setActive(active && !error); }, [active, error]);
  useEffect(() => {
    if (!activityPositions || !active || error) return;
    activityPositions.current = view.current?.projectActivityNodes || null;
    return () => { activityPositions.current = null; };
  }, [active, activityPositions, error]);
  useEffect(() => {
    view.current?.updateFocus({ node: selectedId, edge: selectedEdgeId, subjects, labels, font, labelDensity });
  }, [selectedId, selectedEdgeId, subjects, labels, font, labelDensity]);

  return <div className="knowledge-depth-view" style={{ visibility: active ? 'visible' : 'hidden' }} aria-hidden={!active || undefined}>
    <canvas ref={canvas} aria-label="3D project graph" tabIndex={active ? 0 : -1}
      aria-description="Drag to pan. Shift-drag or right-drag to rotate. Scroll to zoom."
      aria-keyshortcuts="ArrowUp ArrowDown ArrowLeft ArrowRight Plus Minus Home" />
    <canvas ref={labelCanvas} className="knowledge-depth-labels" aria-hidden="true" />
    <div className="knowledge-viewport-tools">
      {range}
      {!error ? <div className="knowledge-navigation-compass" role="group" aria-label="Graph navigation controls">
        <button type="button" data-position="north" aria-label="Zoom in" onClick={() => view.current?.zoom(1 / 1.18)}>+</button>
        <button type="button" data-position="west" aria-label="Top"
          aria-pressed={perspective === 'top'} onClick={() => view.current?.orient('top')}>T</button>
        <button type="button" data-position="center" aria-label="Fit view" onClick={() => view.current?.fit()}>
          <span className="knowledge-compass-fit" aria-hidden="true" />
        </button>
        <button type="button" data-position="east" aria-label="Side" title="Side"
          aria-pressed={perspective === 'side'} onClick={() => view.current?.orient('side')}>S</button>
        <button type="button" data-position="south" aria-label="Zoom out" onClick={() => view.current?.zoom(1.18)}>−</button>
      </div> : null}
    </div>
    {error ? <p className="knowledge-authority-empty" role="alert">{error}</p> : null}
  </div>;
}
