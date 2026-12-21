/**
 * Entity: Magnetic Membership
 * Relationship: Renders Magnetic's bus, queue entry and active outline for confirmed native execution.
 * Entity: Card Topology
 * Relationship: This file exposes the distinct connection handles used to author Magnetic's orange addressability and blue worker membership on the saved Card canvas.
 */

import { Handle, Position } from '@xyflow/react';
import QueueLeaf, { type QueueLeafData } from './QueueLeaf';

const leftHandles = [
  { id: 'bus-in-1', top: 48 },
  { id: 'bus-in-2', top: 120 },
  { id: 'bus-in-3', top: 192 },
  { id: 'bus-in-4', top: 264 },
  { id: 'bus-in-5', top: 336 },
  { id: 'bus-in-6', top: 408 },
];

const rightHandles = [
  { id: 'bus-out-1', top: 48 },
  { id: 'bus-out-2', top: 120 },
  { id: 'bus-out-3', top: 192 },
  { id: 'bus-out-4', top: 264 },
  { id: 'bus-out-5', top: 336 },
  { id: 'bus-out-6', top: 408 },
];

const handleBaseStyle = {
  width: 6,
  height: 16,
  borderRadius: 4,
  pointerEvents: 'all' as const,
  zIndex: 100,
};

const leftHandleStyle = {
  ...handleBaseStyle,
  opacity: 0.35,
  background: 'rgba(156, 145, 111, 0.6)',
  border: '1px solid rgba(214, 204, 162, 0.4)',
};

const rightHandleStyle = {
  ...handleBaseStyle,
  opacity: 0.65,
  background: 'rgba(84, 221, 214, 0.8)',
  border: '1px solid rgba(191, 255, 250, 0.5)',
};

export default function MagenticBusNode({ data }: { data?: { isRuntimeActive?: boolean; queueLeaf?: QueueLeafData } } = {}) {
  const running = data?.isRuntimeActive === true;
  return (
    <div
      style={{
        position: 'relative',
        width: 26,
        height: 456,
        borderRadius: 8,
        border: running ? '1px solid #22B8C7' : '1px solid rgba(84, 221, 214, 0.15)',
        boxShadow: running ? '0 0 10px #22b8c765, inset 0 0 8px #22b8c730' : undefined,
        transition: 'border-color 180ms, box-shadow 180ms',
        background: 'rgba(5, 7, 10, 0.85)',
        backdropFilter: 'blur(10px)',
      }}
    >
      <QueueLeaf item={data?.queueLeaf} bus />
      <div
        aria-hidden="true"
        style={{
          position: 'absolute',
          top: 8,
          bottom: 8,
          left: '50%',
          width: 1,
          transform: 'translateX(-50%)',
          background: 'rgba(84, 221, 214, 0.1)',
          pointerEvents: 'none',
        }}
      />
      <Handle
        id="card-control"
        type="target"
        position={Position.Top}
        aria-label="Magnetic direct Card connection"
        style={{
          ...handleBaseStyle,
          width: 12,
          height: 12,
          top: -6,
          left: '50%',
          transform: 'translateX(-50%)',
          borderRadius: '999px',
          opacity: 0.9,
          background: '#E7A18B',
          border: '1px solid rgba(255, 220, 205, 0.72)',
        }}
      />
      {leftHandles.map((handle) => (
        <Handle
          key={handle.id}
          id={handle.id}
          type="target"
          position={Position.Left}
          aria-label={handle.id}
          title="Magnetic worker availability port"
          style={{
            ...leftHandleStyle,
            left: -3,
            top: handle.top,
          }}
        />
      ))}
      {rightHandles.map((handle) => (
        <Handle
          key={handle.id}
          id={handle.id}
          type="source"
          position={Position.Right}
          aria-label={handle.id}
          title="Magnetic worker availability port"
          style={{
            ...rightHandleStyle,
            right: -3,
            top: handle.top,
          }}
        />
      ))}
    </div>
  );
}
