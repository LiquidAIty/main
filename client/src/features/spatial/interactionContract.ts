/**
 * Entity: Application Shell
 * Relationship: Sketches the versioned display-profile and interaction-command vocabulary for the future Spatial XR adapters; nothing imports or dispatches it yet.
 */
// Explicitly unwired scaffold. No arbitrary code execution or arbitrary MCP calls belong in this contract.

export type InputSource = 'mouse' | 'keyboard' | 'touch' | 'voice' | 'gesture' | 'phone-controller' | 'simulated-xr';
export type DisplayProfile = 'desktop' | 'phone' | 'tablet' | 'spatial-xr';

export type Envelope<Action extends string, Payload> = {
  version: 1;
  action: Action;
  source: InputSource;
  timestamp: number;
  requestId: string;
  projectId?: string;
  workspaceId?: string;
  targetId?: string;
  payload: Payload;
};

export type InteractionCommand =
  | Envelope<'navigation.show' | 'navigation.hide' | 'navigation.back', Record<string, never>>
  | Envelope<'workspace.open' | 'workspace.next' | 'workspace.previous', { workspaceId?: string }>
  | Envelope<'chat.show' | 'chat.hide' | 'chat.toggle', Record<string, never>>
  | Envelope<'chat.scroll', { direction: 'up' | 'down'; amount?: number }>
  | Envelope<'chat.submit', { text: string }>
  | Envelope<'chat.voice.start' | 'chat.voice.stop', Record<string, never>>
  | Envelope<'canvas.select' | 'canvas.focus', { targetId: string }>
  | Envelope<'canvas.pan', { dx: number; dy: number }>
  | Envelope<'canvas.zoom', { factor: number }>
  | Envelope<'canvas.reset' | 'canvas.rotate', { degrees?: number }>
  | Envelope<'inspector.show' | 'inspector.hide' | 'inspector.toggle', { targetId?: string }>
  | Envelope<'inspector.move' | 'inspector.resize', { x?: number; y?: number; width?: number; height?: number }>
  | Envelope<'agent.select' | 'agent.inspect' | 'agent.cancel', { agentId: string }>
  | Envelope<'agent.run.prepare' | 'agent.run.confirm', { agentId: string; confirmationId?: string }>
  | Envelope<'tool.select' | 'tool.inspect' | 'tool.cancel', { toolId: string; agentId?: string }>
  | Envelope<'tool.run.prepare' | 'tool.run.confirm', { toolId: string; agentId?: string; confirmationId?: string }>
  | Envelope<'trade.buy.prepare' | 'trade.sell.prepare' | 'trade.preview', { securityId: string; quantity?: number }>
  | Envelope<'trade.confirm' | 'trade.cancel', { draftId: string; confirmationId?: string }>
  | Envelope<'display.profile.set', { profile: DisplayProfile }>
  | Envelope<'display.optical.set', { enabled: boolean; brightness?: number }>
  | Envelope<'display.reset', Record<string, never>>;

export type InteractionResult = {
  requestId: string;
  status: 'accepted' | 'completed' | 'confirmation-required' | 'rejected' | 'unsupported';
  targetId?: string;
  confirmationRequired?: boolean;
  error?: { code: string; message: string };
};

/** The real dispatcher must translate these to existing authorities; this is only its shape. */
export type InteractionDispatcher = (command: InteractionCommand) => Promise<InteractionResult>;
