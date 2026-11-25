/**
 * Entity: Project Knowledge Graph
 * Relationship: This file keeps the 3D renderer mounted and binds its camera and shared graph presentation to the Inspector.
 */

import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { GraphFitIcon } from '../graph/GraphCanvasChrome';
import { createKnowledgeGraphWebGL, type GalaxyCameraState, type GalaxyPerspective } from './knowledgeGraphWebGL';
import type { GraphDepthScene } from './knowledgeGraphSpatialLayout';
import type { KnowledgePresentation } from './knowledgeRange';
import type { GraphActivityPositions } from './MagneticGraphActivity';

export default function KnowledgeGraphDepthView({ scene, coordinating = false, selectedId, selectedEdgeId, labels,
  font, labelDensity, presentation, activityPositions, controller, restoreViewport, navigationDepth, onPaper, initialViewport, onSaveViewport, range, onSelectNode, onNode, onEdge, onClear }: {
  scene: GraphDepthScene;
  coordinating?: boolean;
  selectedId: string | null;
  selectedEdgeId: string | null;
  labels: boolean;
  font?: number;
  labelDensity?: number;
  presentation: KnowledgePresentation;
  activityPositions?: RefObject<GraphActivityPositions | null>;
  controller?: RefObject<ReturnType<typeof createKnowledgeGraphWebGL> | null>;
  restoreViewport?: RefObject<GalaxyCameraState | undefined>;
  navigationDepth?: number;
  onPaper?: (viewport: { x: number; y: number; zoom: number }) => void;
  initialViewport?: GalaxyCameraState;
  onSaveViewport?: (viewport: GalaxyCameraState) => void;
  range?: ReactNode;
  onSelectNode: (id: string) => void;
  onNode: (id: string) => void;
  onEdge: (id: string) => void;
  onClear: () => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const labelCanvas = useRef<HTMLCanvasElement>(null);
  const view = useRef<ReturnType<typeof createKnowledgeGraphWebGL> | null>(null);
  const callbacks = useRef({ onSelectNode, onNode, onEdge, onClear, onPaper, initialViewport, onSaveViewport });
  callbacks.current = { onSelectNode, onNode, onEdge, onClear, onPaper, initialViewport, onSaveViewport };
  const [error, setError] = useState<string | null>(null);
  const [perspective, setPerspective] = useState<GalaxyPerspective | null>('top');

  useEffect(() => {
    const surface = canvas.current, overlay = labelCanvas.current;
    if (!surface || !overlay) return undefined;
    let renderer: ReturnType<typeof createKnowledgeGraphWebGL>;
    try {
      renderer = createKnowledgeGraphWebGL(surface, overlay, {
        selectNode: id => callbacks.current.onSelectNode(id),
        node: id => callbacks.current.onNode(id), edge: id => callbacks.current.onEdge(id), clear: () => callbacks.current.onClear(),
        camera(paper, angle) { callbacks.current.onPaper?.(paper); setPerspective(angle); },
      });
    } catch {
      setError('The knowledge galaxy needs WebGL in this browser.');
      return undefined;
    }
    view.current = renderer;
    if (callbacks.current.initialViewport) renderer.restoreView(callbacks.current.initialViewport);
    if (controller) controller.current = renderer;
    const lost = () => { renderer.setActive(false); setError('The graphics context was lost. Reload the view to reconnect.'); };
    surface.addEventListener('webglcontextlost', lost);
    return () => {
      if (callbacks.current.onSaveViewport) callbacks.current.onSaveViewport(renderer.captureView());
      surface.removeEventListener('webglcontextlost', lost);
      renderer.destroy(); view.current = null;
      if (controller) controller.current = null;
    };
  }, [controller]);

  useEffect(() => { view.current?.setScene(scene); }, [scene]);
  useEffect(() => {
    if (restoreViewport?.current && view.current) {
      view.current.restoreView(restoreViewport.current);
      restoreViewport.current = undefined;
    }
  }, [scene, navigationDepth, restoreViewport]);
  useEffect(() => { view.current?.setKnowledgePresentation(presentation); }, [presentation]);
  useEffect(() => { view.current?.setCoordinationActive?.(coordinating); }, [coordinating]);
  useEffect(() => {
    if (!activityPositions || error) return;
    activityPositions.current = view.current?.projectActivityNodes || null;
    return () => { activityPositions.current = null; };
  }, [activityPositions, error]);
  useEffect(() => {
    view.current?.updateFocus({ node: selectedId, edge: selectedEdgeId, labels, font, labelDensity });
  }, [selectedId, selectedEdgeId, labels, font, labelDensity]);

  return <div className="knowledge-depth-view">
    <canvas ref={canvas} aria-label="3D project graph" tabIndex={0} aria-keyshortcuts="ArrowUp ArrowDown ArrowLeft ArrowRight Plus Minus Home" />
    <canvas ref={labelCanvas} className="knowledge-depth-labels" aria-hidden="true" />
    <div className="knowledge-viewport-tools">
      {range}
      {!error ? <div className="knowledge-navigation-compass" role="group" aria-label="Graph navigation controls">
        <button type="button" data-position="north" aria-label="Zoom in" onClick={() => view.current?.zoom(1 / 1.18)}>+</button>
        <button type="button" data-position="west" aria-label="Top"
          aria-pressed={perspective === 'top'} onClick={() => view.current?.orient('top')}>T</button>
        <button type="button" data-position="center" aria-label="Fit view" onClick={() => view.current?.fit()}><GraphFitIcon /></button>
        <button type="button" data-position="east" aria-label="Side"
          aria-pressed={perspective === 'side'} onClick={() => view.current?.orient('side')}>S</button>
        <button type="button" data-position="south" aria-label="Zoom out" onClick={() => view.current?.zoom(1.18)}>−</button>
      </div> : null}
    </div>
    {error ? <p className="knowledge-authority-empty" role="alert">{error}</p> : null}
  </div>;
}
