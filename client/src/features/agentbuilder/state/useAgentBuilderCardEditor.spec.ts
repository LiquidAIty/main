// @vitest-environment jsdom
/**
 * Entity: Saved Cards
 * Relationship: Verifies Card editor saves derive the saved icon identifier and enabled flag consistently through the canonical deck writer.
 */

import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { DeckDocument } from '../../../types/agentgraph';
import { resolveProfessionalIconSelection } from '../rail/railVisibility';
import useAgentBuilderCardEditor from './useAgentBuilderCardEditor';

function deck(): DeckDocument {
  return {
    id: 'deck_builder',
    name: 'Builder',
    promptTemplates: [],
    nodes: [{
      id: 'designer-id',
      templateId: 'template_assist',
      title: 'Designer',
      runtime: { kind: 'hermes', mode: 'delegate', profile: 'agent-gjt2ed' },
      position: { x: 0, y: 0 },
    }],
    edges: [],
    version: 1,
  };
}

describe('Card editor icon persistence', () => {
  it('persists one resolved icon selection through the deck writer', async () => {
    const document = deck();
    const persistDeck = vi.fn(async (_document: DeckDocument) => undefined);
    const setDeck = vi.fn();
    const { result } = renderHook(() => useAgentBuilderCardEditor({
      deck: document,
      recordDeckWriteReason: vi.fn(),
      selectedCardId: 'designer-id',
      setDeck,
      persistDeck,
    }));
    await act(async () => {
      await result.current.handleSaveSelectedCardConfig({
        ...result.current.selectedCardConfig!,
        professionalIcon: 'presenter',
        professionalIconEnabled: true,
      });
    });
    const savedNode = persistDeck.mock.calls[0][0].nodes[0];
    expect(savedNode.professionalIcon).toBe('presenter');
    expect(savedNode.professionalIconEnabled).toBe(true);
    expect(resolveProfessionalIconSelection(savedNode)).toBe('presenter');
  });

  it('persists No Icon as an explicit disabled selection that reloads as No Icon', async () => {
    const document = deck();
    const persistDeck = vi.fn(async (_document: DeckDocument) => undefined);
    const setDeck = vi.fn();
    const { result } = renderHook(() => useAgentBuilderCardEditor({
      deck: document,
      recordDeckWriteReason: vi.fn(),
      selectedCardId: 'designer-id',
      setDeck,
      persistDeck,
    }));
    await act(async () => {
      await result.current.handleSaveSelectedCardConfig({
        ...result.current.selectedCardConfig!,
        professionalIcon: undefined,
        professionalIconEnabled: false,
      });
    });
    const savedNode = persistDeck.mock.calls[0][0].nodes[0];
    expect(savedNode.professionalIcon).toBeUndefined();
    expect(savedNode.professionalIconEnabled).toBe(false);
    expect(resolveProfessionalIconSelection(savedNode)).toBeNull();
  });
});
