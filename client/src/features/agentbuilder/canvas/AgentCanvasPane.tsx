// Entity: Card Topology
// Relationship: This file embeds the shared Card-and-connection canvas in large or companion workspace shells and forwards topology selection and persistence actions.
// Entity: Saved Cards
// Relationship: This file supplies the current deck, selected identity, Hermes runtime activity, and document updater to the one canvas implementation.

import type { CSSProperties, Dispatch, SetStateAction } from 'react';

import BuilderCanvas from '../../../components/builder/BuilderCanvas';
import type { QueueLeafData } from '../../../components/builder/nodes/QueueLeaf';
import type { DeckDocument } from '../../../types/agentgraph';

type AgentCanvasPaneProps = {
  surfaceRole: 'large' | 'companion';
  shellStyle: CSSProperties;
  document: DeckDocument;
  setDocument: Dispatch<SetStateAction<DeckDocument>>;
  onPersistGraphMutation?: (
    reason: string,
    detail?: Record<string, unknown>,
  ) => void;
  activeEdgeIds: string[];
  activeCardIds?: string[];
  activeAgentCounts?: Record<string, number>;
  queues?: Record<string, QueueLeafData>;
  selectedCardId: string | null;
  selectedEdgeId: string | null;
  onSelectCard: (cardId: string | null) => void;
  onSelectEdge: (edgeId: string | null) => void;
  onDeleteSelectedEdge: () => void;
  onDeleteSelectedCard: () => void;
  inspectMode?: boolean;
  focusZone?: { zone: 'agents'; nonce: number } | null;
  presentationViewportKey?: string;
};

export default function AgentCanvasPane({
  surfaceRole,
  shellStyle,
  document,
  setDocument,
  onPersistGraphMutation,
  activeEdgeIds,
  activeCardIds,
  activeAgentCounts,
  queues,
  selectedCardId,
  selectedEdgeId,
  onSelectCard,
  onSelectEdge,
  onDeleteSelectedEdge,
  onDeleteSelectedCard,
  inspectMode = false,
  focusZone,
  presentationViewportKey,
}: AgentCanvasPaneProps) {
  return (
    <div
      data-testid={`${surfaceRole}-surface-canvas`}
      style={shellStyle}
    >
      <BuilderCanvas
        document={document}
        setDocument={setDocument}
        onPersistGraphMutation={onPersistGraphMutation}
        activeCardIds={activeCardIds}
        activeAgentCounts={activeAgentCounts}
        queues={queues}
        activeEdgeIds={activeEdgeIds}
        selectedCardId={selectedCardId}
        selectedEdgeId={selectedEdgeId}
        onSelectCard={onSelectCard}
        onSelectEdge={onSelectEdge}
        onDeleteSelectedEdge={onDeleteSelectedEdge}
        onDeleteSelectedCard={onDeleteSelectedCard}
        inspectMode={inspectMode}
        focusZone={focusZone}
        presentationViewportKey={presentationViewportKey}
      />
    </div>
  );
}
