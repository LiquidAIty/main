// Entity: Card Profiles
// Relationship: Verifies DeepSeek provider identities remain selectable from the live catalog and are the source defaults for new Cards.

import { describe, expect, it } from 'vitest';
import { createDefaultProjectDeck } from '../decks/defaultProjectDeck';
import { projectCatalog } from './modelCatalog';

describe('Card model identities', () => {
  it('keeps exact DeepSeek identities returned by the provider', () => {
    const ids = ['deepseek/deepseek-v4-flash-0731', 'deepseek/deepseek-v4-pro-0813',
      'deepseek/deepseek-v4.1-flash-1017'];
    const options = projectCatalog('openrouter', { data: ids.map(id => ({
      id, name: id, architecture: { output_modalities: ['text'] }, supported_parameters: ['tools'],
    })) });
    for (const id of ids) {
      expect(options.find(option => option.key === id)).toMatchObject({ provider: 'openrouter', providerModelId: id });
    }
  });

  it('defaults new Project Cards and their subagents to DeepSeek', () => {
    for (const card of createDefaultProjectDeck().nodes) {
      expect(card.runtimeOptions).toMatchObject({ provider: 'openrouter', accessMode: 'openrouter-api',
        modelKey: 'deepseek/deepseek-v4.1-flash-1017' });
      if (card.runtimeOptions?.subagentModel) expect(card.runtimeOptions.subagentModel).toMatchObject({
        provider: 'openrouter', accessMode: 'openrouter-api', modelKey: 'deepseek/deepseek-v4.1-flash-1017',
      });
    }
  });
});
