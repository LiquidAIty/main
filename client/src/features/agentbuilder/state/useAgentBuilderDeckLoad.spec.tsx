// @vitest-environment jsdom
// Entity: Projects
// Relationship: Exercises delayed and mismatched Project responses against the actual deck loader and its separate runtime binding.
// Entity: Authentication
// Relationship: Requires an explicit server confirmation before a Project can request Hermes profile connections.
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { DeckDocument } from '../../../types/agentgraph';
import useAgentBuilderDeckLoad from './useAgentBuilderDeckLoad';

const deck: DeckDocument = { id:'deck_builder', name:'Test', version:1, nodes:[], edges:[], promptTemplates:[] };

function options(project: string) {
  return {
    canvasProjectId: project, projectsApi: '/api/projects', builderDeckId: deck.id,
    resolveProjectDeckLoadResult: (saved: DeckDocument | null) => ({ deck: saved! }),
    formatBuilderStatusMessage: (_reason: unknown, fallback: string) => fallback,
    recordDeckWriteReason: vi.fn(), snapshotDeckBoard: vi.fn(),
    lastPersistedBoardFingerprintRef: {current:null}, lastPersistedBoardSnapshotRef: {current:null},
    setDeck: vi.fn(), setDeckRevision: vi.fn(), setHermesBound: vi.fn(),
    setDeckLoadBusy: vi.fn(), setDeckLoadError: vi.fn(), setStateLoaded: vi.fn(), setDeckStatusMessage: vi.fn(),
  };
}

function respond(projectId: string, hermesBound: unknown, deckId = deck.id) {
  return Response.json({
    ok:true, projectId, deck:{...deck, id:deckId, hermesBound:true},
    meta:{deckRevision:'current', hermesBound},
  });
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it.each([true, false, undefined, 'true', 1])('uses verified metadata only and keeps the saved deck readable (%s)', async value => {
  vi.stubGlobal('fetch', vi.fn(async () => respond('owned', value)));
  const props = options('owned');
  renderHook(() => useAgentBuilderDeckLoad(props));
  await waitFor(() => expect(props.setStateLoaded).toHaveBeenLastCalledWith(true));
  expect(props.setHermesBound).toHaveBeenLastCalledWith(value === true);
  expect(props.setDeck).toHaveBeenCalledOnce();
});

it.each([['other', 'deck_builder'], ['owned', 'other-deck']])('rejects a positive result with the wrong identity (%s)', async (project, deckId) => {
  vi.stubGlobal('fetch', vi.fn(async () => respond(project, true, deckId)));
  const props = options('owned');
  renderHook(() => useAgentBuilderDeckLoad(props));
  await waitFor(() => expect(props.setDeckLoadBusy).toHaveBeenLastCalledWith(false));
  expect(props.setHermesBound).not.toHaveBeenCalledWith(true);
  expect(props.setDeck).not.toHaveBeenCalled();
});

it('does not activate an earlier Project when its read finishes last', async () => {
  let finish!: (res: Response) => void;
  vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve; }))
    .mockResolvedValueOnce(respond('other',false)));
  const original = options('owned');
  const next = options('other');
  const view = renderHook(useAgentBuilderDeckLoad, {initialProps: original});
  view.rerender(next);
  await waitFor(() => expect(next.setStateLoaded).toHaveBeenLastCalledWith(true));
  await act(async () => finish(respond('owned',true)));
  expect(original.setHermesBound).not.toHaveBeenCalledWith(true);
  expect(next.setHermesBound).toHaveBeenLastCalledWith(false);
});
