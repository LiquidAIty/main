/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies the shared Solarpunk palette preserves its knowledge-surface and relationship-color roles.
 * Entity: Card Topology
 * Relationship: This file verifies the same palette preserves its saved Card workflow and topology accent roles.
 */

import { describe, expect, it } from 'vitest';
import { CALM_STATE_COLORS, GRAPH_THEME, SOLARPUNK_PALETTE } from './graphVisualTokens';

describe('Solarpunk graph palette contract', () => {
  it('provides the exact shared sea and sun aliases without changing their semantic roles', () => {
    expect(Object.isFrozen(SOLARPUNK_PALETTE)).toBe(true);
    expect(SOLARPUNK_PALETTE).toEqual({
      sea: '#4FA2AD',
      sun: '#DDA77D',
    });
    expect(GRAPH_THEME.accent.primary).toBe(SOLARPUNK_PALETTE.sea);
    expect(GRAPH_THEME.accent.think).toBe(SOLARPUNK_PALETTE.sea);
    expect(GRAPH_THEME.edge.selected).toBe(SOLARPUNK_PALETTE.sea);
    expect(GRAPH_THEME.accent.solar).toBe(SOLARPUNK_PALETTE.sun);
    expect(GRAPH_THEME.accent.workflow).toBe(SOLARPUNK_PALETTE.sun);
    expect(Object.isFrozen(CALM_STATE_COLORS)).toBe(true);
    expect(CALM_STATE_COLORS).toEqual({
      inactive: '#D0D0D0',
      selected: SOLARPUNK_PALETTE.sun,
      running: '#22B8C7',
    });
  });
});
