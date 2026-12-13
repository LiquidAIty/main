// Entity: Saved Cards
// Relationship: This file projects the selected Card into editable configuration, normalizes each update, persists its deck revision, and applies renames or subsystem settings.
// Entity: Agent Builder
// Relationship: This file connects the construction workspace's selected Card and editor callbacks to the canonical in-memory and persisted deck state.

import { useCallback, useMemo } from 'react';
import type { Dispatch, SetStateAction } from 'react';

import type { CardEditorConfig } from '../../../components/CardEditor';
import { cardRailWorkspace } from '../rail/railVisibility';
import type {
  DeckDocument,
} from '../../../types/agentgraph';
import {
  cleanOptionalText,
  normalizeCardRuntime,
  normalizeRuntimeOptions,
} from '../deck/deckPrimitives';

type UseAgentBuilderCardEditorArgs = {
  deck: DeckDocument;
  recordDeckWriteReason: (reason: string) => void;
  selectedCardId: string | null;
  setDeck: Dispatch<SetStateAction<DeckDocument>>;
  persistDeck: (document: DeckDocument) => Promise<void>;
  prepareDeckForCardSave?: (document: DeckDocument, cardId: string) => DeckDocument;
  onCardPersisted?: (cardId: string) => void;
};

function normalizeStringList(value: unknown): string[] {
  return Array.isArray(value)
    ? value
        .filter((entry): entry is string => typeof entry === 'string')
        .map((entry) => entry.trim())
        .filter(Boolean)
    : [];
}

export default function useAgentBuilderCardEditor({
  deck,
  recordDeckWriteReason,
  selectedCardId,
  setDeck,
  persistDeck,
  prepareDeckForCardSave,
  onCardPersisted,
}: UseAgentBuilderCardEditorArgs) {
  const selectedCard = useMemo(
    () => deck.nodes.find((node) => node.id === selectedCardId) || null,
    [deck.nodes, selectedCardId],
  );
  const selectedCardConfig = useMemo<CardEditorConfig | null>(() => {
    if (!selectedCard) return null;
    const runtimeOptions = selectedCard.runtimeOptions || {};
    const resolvedProvider = runtimeOptions.provider ?? null;
    return {
      runtime: selectedCard.runtime,
      runtime_options: runtimeOptions,
      parent_graph_id: selectedCard.parentGraphId ?? null,
      role: selectedCard.role ?? null,
      personaEnabled: selectedCard.personaEnabled,
      personaMode: selectedCard.personaMode,
      personaTemplate: selectedCard.personaTemplate,
      personaText: selectedCard.personaText,
      professionalJob: selectedCard.professionalJob,
      professionalIcon: selectedCard.professionalIcon,
      professionalIconEnabled: selectedCard.professionalIconEnabled,
      stellarColorOverride: selectedCard.stellarColorOverride,
      output_contract: selectedCard.outputContract ?? null,
      provider:
        resolvedProvider === 'openai' ||
        resolvedProvider === 'openrouter' ||
        resolvedProvider === 'nous' ||
        resolvedProvider === 'local_openai_compatible'
          ? resolvedProvider
          : '',
      access_mode:
        runtimeOptions.accessMode === 'chatgpt-account'
        || runtimeOptions.accessMode === 'openai-api'
        || runtimeOptions.accessMode === 'openrouter-api'
        || runtimeOptions.accessMode === 'nous-portal'
          ? runtimeOptions.accessMode
          : '',
      model_key: runtimeOptions.modelKey ?? null,
      reasoning_effort: runtimeOptions.reasoningEffort ?? null,
      prompt_template: selectedCard.prompt || '',
      tools: Array.isArray(runtimeOptions.tools)
        ? runtimeOptions.tools
        : [],
      skills: normalizeStringList(runtimeOptions.skills),
      toolsets: normalizeStringList(runtimeOptions.toolsets),
      mcp_connection_ids: normalizeStringList(runtimeOptions.mcpConnectionIds),
    };
  }, [selectedCard]);

  const handleSaveSelectedCardConfig = useCallback(
    async (nextConfig: CardEditorConfig) => {
      if (!selectedCard) throw new Error("No Card is selected.");

      const update = (currentDeck: DeckDocument): DeckDocument => {
        const nextRuntime = normalizeCardRuntime(nextConfig.runtime);
        if (!nextRuntime) throw new Error('card_runtime_invalid');
        const nextParentGraphId = cleanOptionalText(
          nextConfig.parent_graph_id,
        );
        const nextProvider =
          nextConfig.provider === 'openai' ||
          nextConfig.provider === 'openrouter' ||
          nextConfig.provider === 'nous' ||
          nextConfig.provider === 'local_openai_compatible'
            ? nextConfig.provider
            : null;
        const nextModel = String(nextConfig.model_key || '').trim() || null;
        const nextAccessMode =
          nextConfig.access_mode === 'chatgpt-account'
          || nextConfig.access_mode === 'openai-api'
          || nextConfig.access_mode === 'openrouter-api'
          || nextConfig.access_mode === 'nous-portal'
            ? nextConfig.access_mode
            : null;
        const nextReasoningEffort =
          nextConfig.reasoning_effort === 'low' ||
          nextConfig.reasoning_effort === 'medium' ||
          nextConfig.reasoning_effort === 'high' ||
          nextConfig.reasoning_effort === 'xhigh' ||
          nextConfig.reasoning_effort === 'max' ||
          nextConfig.reasoning_effort === 'ultra'
            ? nextConfig.reasoning_effort
            : null;
        const nextTools = normalizeStringList(nextConfig.tools);
        const nextRuntimeOptions = normalizeRuntimeOptions({
          ...(nextConfig.runtime_options || {}),
          provider: nextProvider,
          accessMode: nextAccessMode,
          modelKey: nextModel,
          reasoningEffort: nextReasoningEffort,
          tools: nextTools,
          skills: normalizeStringList(nextConfig.skills),
          toolsets: normalizeStringList(nextConfig.toolsets),
          mcpConnectionIds: normalizeStringList(nextConfig.mcp_connection_ids),
        });

        return {
          ...currentDeck,
          version: currentDeck.version + 1,
          nodes: currentDeck.nodes.map((node) =>
            node.id === selectedCard.id
              ? {
                  ...node,
                  prompt: String(nextConfig.prompt_template || ''),
                  role: nextConfig.role ?? node.role,
                  personaEnabled: nextConfig.personaEnabled,
                  personaMode: nextConfig.personaMode,
                  personaTemplate: nextConfig.personaTemplate,
                  personaText: nextConfig.personaText,
                  professionalJob: nextConfig.professionalJob,
                  professionalIcon: nextConfig.professionalIcon,
                  professionalIconEnabled: nextConfig.professionalIconEnabled,
                  stellarColorOverride: nextConfig.stellarColorOverride,
                  outputContract: nextConfig.output_contract ?? undefined,
                  runtime: nextRuntime,
                  runtimeOptions: nextRuntimeOptions,
                  parentGraphId: nextParentGraphId,
                }
              : node,
          ),
        };
      };
      const updatedDeck = update(deck);
      await persistDeck(
        prepareDeckForCardSave
          ? prepareDeckForCardSave(updatedDeck, selectedCard.id)
          : updatedDeck,
      );
      recordDeckWriteReason('card-editor');
      setDeck(update);
      onCardPersisted?.(selectedCard.id);
    },
    [
      deck,
      onCardPersisted,
      persistDeck,
      prepareDeckForCardSave,
      recordDeckWriteReason,
      selectedCard,
      setDeck,
    ],
  );

  const handleRenameSelectedCard = useCallback(
    (nextName: string) => {
      if (!selectedCard) return;
      recordDeckWriteReason('card-rename');
      setDeck((currentDeck) => ({
        ...currentDeck,
        version: currentDeck.version + 1,
        nodes: currentDeck.nodes.map((node) =>
          node.id === selectedCard.id
            ? { ...node, title: nextName }
            : node,
        ),
      }));
    },
    [
      recordDeckWriteReason,
      selectedCard,
      setDeck,
    ],
  );

  const handleSaveCardConfiguration = useCallback(
    async (cardId: string, configuration: Record<string, unknown>, commit = false) => {
      recordDeckWriteReason('card-subsystem-configuration');
      const update = (currentDeck: DeckDocument): DeckDocument => ({
        ...currentDeck,
        version: currentDeck.version + 1,
        nodes: currentDeck.nodes.map((node) => node.id === cardId
          ? {
              ...node,
              runtimeOptions: normalizeRuntimeOptions({
                ...(node.runtimeOptions || {}),
                configuration,
              }),
            }
          : node),
      });
      if (commit) {
        const updated = update(deck);
        await persistDeck(prepareDeckForCardSave ? prepareDeckForCardSave(updated, cardId) : updated);
      }
      setDeck(update);
    },
    [deck, persistDeck, prepareDeckForCardSave, recordDeckWriteReason, setDeck],
  );

  const handleWorkspaceEnabledChange = useCallback((enabled: boolean) => {
    if (!selectedCard || !cardRailWorkspace(selectedCard)) return;
    recordDeckWriteReason('card-workspace-visibility');
    setDeck(current => ({
      ...current,
      version: current.version + 1,
      nodes: current.nodes.map(card => card.id === selectedCard.id
        ? { ...card, workspaceEnabled: enabled ? undefined : false }
        : card),
    }));
  }, [recordDeckWriteReason, selectedCard, setDeck]);

  return {
    handleRenameSelectedCard,
    handleSaveCardConfiguration,
    handleSaveSelectedCardConfig,
    handleWorkspaceEnabledChange,
    selectedCard,
    selectedCardConfig,
  };
}
