/**
 * Entity: Project Knowledge Graph
 * Relationship: This file keeps the 3D renderer mounted and binds its camera and shared graph presentation to the Inspector.
 */

import { useEffect, useRef, useState, type RefObject } from 'react';
import { GraphNavigationControls } from '../graph/GraphCanvasChrome';
import { createKnowledgeGraphWebGL } from './knowledgeGraphWebGL';
import type { GraphDepthScene } from './knowledgeGraphSpatialLayout';
import type { KnowledgePresentation } from './knowledgeRange';
import type { GraphActivityPositions } from './MagneticGraphActivity';

export default function KnowledgeGraphDepthView({ scene, active, coordinating = false, selectedId, selectedEdgeId, labels,
  font, labelDensity, presentation, activityPositions, onNode, onEdge, onClear }: {
  scene: GraphDepthScene;
  active: boolean;
  coordinating?: boolean;
  selectedId: string | null;
  selectedEdgeId: string | null;
  labels: boolean;
  font?: number;
  labelDensity?: number;
  presentation: KnowledgePresentation;
  activityPositions?: RefObject<GraphActivityPositions | null>;
  onNode: (id: string) => void;
  onEdge: (id: string) => void;
  onClear: () => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const labelCanvas = useRef<HTMLCanvasElement>(null);
  const view = useRef<ReturnType<typeof createKnowledgeGraphWebGL> | null>(null);
  const callbacks = useRef({ onNode, onEdge, onClear });
  callbacks.current = { onNode, onEdge, onClear };
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const surface = canvas.current, overlay = labelCanvas.current;
    if (!surface || !overlay) return undefined;
    let renderer: ReturnType<typeof createKnowledgeGraphWebGL>;
    try {
      renderer = createKnowledgeGraphWebGL(surface, overlay, {
        node: id => callbacks.current.onNode(id), edge: id => callbacks.current.onEdge(id), clear: () => callbacks.current.onClear(),
      });
    } catch {
      setError('3D needs WebGL in this browser. Use 2D to continue.');
      return undefined;
    }
    view.current = renderer;
    const lost = () => { renderer.setActive(false); setError('The 3D graphics context was lost. Use 2D to continue.'); };
    surface.addEventListener('webglcontextlost', lost);
    return () => { surface.removeEventListener('webglcontextlost', lost); renderer.destroy(); view.current = null; };
  }, []);

  useEffect(() => { view.current?.setScene(scene); }, [scene]);
  useEffect(() => { view.current?.setKnowledgePresentation(presentation); }, [presentation]);
  useEffect(() => { view.current?.setCoordinationActive?.(coordinating); }, [coordinating]);
  useEffect(() => { view.current?.setActive(active && !error); }, [active, error]);
  useEffect(() => {
    if (!activityPositions || !active || error) return;
    activityPositions.current = view.current?.projectActivityNodes || null;
    return () => { activityPositions.current = null; };
  }, [active, activityPositions, error]);
  useEffect(() => {
    view.current?.updateFocus({ node: selectedId, edge: selectedEdgeId, labels, font, labelDensity });
  }, [selectedId, selectedEdgeId, labels, font, labelDensity]);

  return <div className="knowledge-depth-view" style={{ visibility: active ? 'visible' : 'hidden' }} aria-hidden={!active || undefined}>
    <canvas ref={canvas} aria-label="3D project graph" tabIndex={active ? 0 : -1} />
    <canvas ref={labelCanvas} className="knowledge-depth-labels" aria-hidden="true" />
    {error ? <p className="knowledge-authority-empty" role="alert">{error}</p> :
      <GraphNavigationControls onZoomIn={() => view.current?.zoom(1 / 1.18)}
        onZoomOut={() => view.current?.zoom(1.18)} onFit={() => view.current?.fit()} />}
  </div>;
}
