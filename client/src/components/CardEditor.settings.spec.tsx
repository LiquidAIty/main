// @vitest-environment jsdom
// Entity: Card Profiles
// Relationship: Checks Card autosave, provider-specific catalogs and the distinction between personal and key-based OpenAI access.
import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
const hermes = vi.hoisted(() => ({
  configureProfile: vi.fn(),
  createProfile: vi.fn(),
  createSkill: vi.fn(),
  loadProfile: vi.fn(),
  loadSkill: vi.fn(),
  saveSkill: vi.fn(),
  modelOptions: vi.fn(),
  imageModels: vi.fn(),
}));
vi.mock('../features/agentbuilder/CardScriptEditor', () => ({ CardScriptEditor: ({ cardId }: any) => <div data-testid="python-ide">{cardId}</div> }));
vi.mock('../features/hermes/hermesProfileClient', () => ({
  configureHermesProfile: hermes.configureProfile,
  createHermesProfile: hermes.createProfile,
  createHermesSkill: hermes.createSkill,
  loadHermesProfile: hermes.loadProfile,
  loadHermesSkill: hermes.loadSkill,
  saveHermesSkill: hermes.saveSkill,
}));
vi.mock('../features/hermes/hermesHost', () => ({
  hermesRequest: hermes.modelOptions, hermesWebappHost: () => ({ fetchJSON: hermes.imageModels }),
}));
import { CardEditor, compileCardSoul } from './CardEditor';
const config = { runtime: { kind: 'hermes' as const, mode: 'delegate' as const, profile: 'trading' },
  provider: 'openai' as const, access_mode: 'chatgpt-account' as const, model_key: 'gpt-5.6-sol',
  prompt_template: '# CARD_PROMPT_V1\n[ROLE]\nResearch carefully.\n\n[GOAL]\nReturn evidence.',
  tools: ['engraphis_get_memory'], toolsets: ['web'], skills: ['trading', 'research'] };

const cardSkill = `---
name: trading
description: Procedures Trader follows for every run.
---

# Trader

Verify market evidence.
`;

function profileView(overrides: Record<string, unknown> = {}) {
  return {
    name: 'trading',
    description: 'Category: specialist. Trading.',
    soul: config.prompt_template,
    model: { provider: 'openai-codex', default: 'gpt-5.6-sol' },
    skills: [
      { name: 'research', enabled: true },
      { name: 'hermes-agent', enabled: false },
      { name: 'trading', enabled: true },
    ],
    autoLoadSkills: ['trading', 'research'],
    toolsets: [{ name: 'web', label: 'Web', enabled: true, toolCount: 2 }],
    enabledMcpServers: ['liquidaity'],
    botModeRoster: [],
    applicationTools: ['engraphis_get_memory'],
    cardScript: null,
    webSearchBackend: '',
    taskMode: '',
    pluginTaskMode: '',
    ...overrides,
  };
}

beforeEach(() => {
  hermes.modelOptions.mockResolvedValue({ providers: [{ slug: 'openai-codex', authenticated: true,
    models: ['saved-model', 'next-model'] }] });
  hermes.imageModels.mockResolvedValue({ models: [], current: null });
  hermes.loadProfile.mockResolvedValue(profileView());
  hermes.loadSkill.mockResolvedValue({ name: 'trading', content: cardSkill });
  hermes.createSkill.mockResolvedValue(undefined);
  hermes.saveSkill.mockResolvedValue(undefined);
  hermes.configureProfile.mockImplementation(async (input: Record<string, any>) => profileView({
    soul: input.soul ?? config.prompt_template,
    autoLoadSkills: input.autoLoadSkills ?? ['trading', 'research'],
    cardScript: input.cardScript ?? null,
    toolsets: [{
      name: 'web', label: 'Web', toolCount: 2,
      enabled: (input.enabledToolsets ?? ['web']).includes('web'),
    }],
  }));
  hermes.createProfile.mockResolvedValue(profileView());
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({
    ok: true, fields: [], catalogs: {},
    references: [
      { canonicalId: 'engraphis_get_memory', displayName: 'Get memory', available: true, grantEligible: true, grantProfiles: [] },
      { canonicalId: 'canvas.inspect', displayName: 'Inspect canvas', available: true, grantEligible: true, grantProfiles: [] },
    ],
    selectedKnownReferences: [
      { canonicalId: 'engraphis_get_memory', displayName: 'Get memory', available: true, grantEligible: true, grantProfiles: [] },
    ], unresolvedSelectedIds: [], namespaces: ['canvas', 'engraphis'],
  }) })));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

describe('restored Card settings surfaces', () => {
  it.each([
    ['openai', 'chatgpt-account'],
    ['openrouter', 'openrouter-api'],
    ['nous', 'nous-portal'],
  ] as const)('preserves provider-specific model choices for %s', async (provider, accessMode) => {
    const save = vi.fn();
    hermes.modelOptions.mockResolvedValue({ providers: [{
      slug: 'openai-codex', authenticated: true, models: ['saved-model', 'next-model'],
      capabilities: { 'saved-model': { reasoning_efforts: ['low'] } },
    }] });
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({
      ok: true, script: null, allowCodexAccount: true,
      fields: [
        { name: 'provider', label: 'Provider', control: 'select', options: [] },
        { name: 'accessMode', label: 'Access mode', control: 'select', options: [] },
        { name: 'modelKey', label: 'Model', control: 'catalog-select' },
        { name: 'subagentType', label: 'Subagents', control: 'select', options: [{ value: 'leaf', label: 'Leaf' }] },
        { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select',
          options: [{ value: 'low', label: 'Low' }, { value: 'high', label: 'High' }] },
      ],
      catalogs: { 'configured-models': ['openai', 'openrouter', 'nous'].flatMap(value => [
        { provider: value, key: 'saved-model', label: 'Saved model', providerModelId: `${value}/saved` },
        { provider: value, key: 'next-model', label: 'Next model', providerModelId: `${value}/next` },
      ]) },
      references: [], selectedKnownReferences: [], unresolvedSelectedIds: [],
    }) } as Response));
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={{ ...config, provider, access_mode: accessMode, model_key: 'saved-model',
        reasoning_effort: 'low', runtime_options: { subagentType: 'leaf', subagentModel: {
          provider, accessMode, modelKey: 'saved-model', providerModelId: `${provider}/saved`,
        } } }} onSaveLocalConfig={save} />);
    const model = screen.getByLabelText('Model') as HTMLSelectElement;
    await waitFor(() => expect(model.disabled).toBe(false));
    await waitFor(() => expect(model.value).toBe(JSON.stringify([provider, accessMode, 'saved-model'])));
    const child = screen.getByLabelText('Subagent model') as HTMLSelectElement;
    await waitFor(() => expect([...child.options].some(option => option.value === JSON.stringify([provider, accessMode, 'next-model']))).toBe(true));
    const reasoning = screen.getByLabelText('Reasoning effort') as HTMLSelectElement;
    await waitFor(() => expect([...reasoning.options].map(option => option.value))
      .toEqual(provider === 'openai' ? ['', 'low'] : ['', 'low', 'high']));
    expect(save).not.toHaveBeenCalled();
    expect(hermes.configureProfile).not.toHaveBeenCalled();
    fireEvent.change(model, { target: { value: JSON.stringify([provider, accessMode, 'next-model']) } });
    fireEvent.change(child, { target: { value: JSON.stringify([provider, accessMode, 'next-model']) } });
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls.at(-1)?.[0]).toMatchObject({
      provider, access_mode: accessMode, model_key: 'next-model', reasoning_effort: 'low',
      tools: config.tools, skills: config.skills, prompt_template: config.prompt_template,
      runtime_options: { subagentType: 'leaf', providerModelId: provider === 'openai' ? 'next-model' : `${provider}/next`, subagentModel: {
        provider, accessMode, modelKey: 'next-model', providerModelId: provider === 'openai' ? 'next-model' : `${provider}/next`,
      } },
    });
  });

  it('searches both models on one provider and saves the pair together while GPT is loading', async () => {
    hermes.modelOptions.mockReturnValue(new Promise(() => {}));
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({
      ok: true, allowCodexAccount: true,
      fields: [
        { name: 'modelKey', label: 'Model', control: 'catalog-select' },
        { name: 'subagentType', label: 'Subagents', control: 'select', options: [{ value: 'leaf', label: 'Leaf' }] },
        { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [{ value: 'low', label: 'Low' }] },
      ],
      catalogs: { 'configured-models': [
        { provider: 'openrouter', key: 'router-old', label: 'Router original', providerModelId: 'org/router-old' },
        { provider: 'openrouter', key: 'router-child', label: 'Router fast', providerModelId: 'org/router-child' },
        { provider: 'nous', key: 'nous-old', label: 'Nous original', providerModelId: 'org/nous-old' },
        { provider: 'nous', key: 'nous-main', label: 'Nous research', providerModelId: 'org/nous-main' },
      ] },
    }) } as Response));
    const save = vi.fn();
    const existing = {
      ...config, provider: 'openrouter' as const, access_mode: 'openrouter-api' as const, model_key: 'router-old',
      runtime_options: {
        subagentType: 'leaf' as const, providerModelId: 'org/router-old',
        subagentModel: { provider: 'openrouter', accessMode: 'openrouter-api' as const, modelKey: 'router-child', providerModelId: 'org/router-child' },
      },
    };
    const { unmount } = render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={existing} onSaveLocalConfig={save} />);
    const parentProvider = screen.getByLabelText('Provider') as HTMLSelectElement;
    await waitFor(() => expect(parentProvider.value).toBe('openrouter-api'));
    fireEvent.change(parentProvider, { target: { value: 'nous-portal' } });
    fireEvent.change(screen.getByLabelText('Search models'), { target: { value: 'research' } });
    expect(screen.queryByLabelText('Subagent provider')).toBeNull();
    fireEvent.change(screen.getByLabelText('Search subagent models'), { target: { value: 'original' } });
    const model = screen.getByLabelText('Model') as HTMLSelectElement;
    const child = screen.getByLabelText('Subagent model') as HTMLSelectElement;
    expect([...model.options].map(option => option.text)).toEqual(['Select model', 'Nous research']);
    expect([...child.options].map(option => option.text)).toEqual(['Select model', 'Nous original']);
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(model, { target: { value: JSON.stringify(['nous', 'nous-portal', 'nous-main']) } });
    expect(save).not.toHaveBeenCalled();
    expect(hermes.configureProfile).not.toHaveBeenCalled();
    fireEvent.change(child, { target: { value: JSON.stringify(['nous', 'nous-portal', 'nous-old']) } });
    await waitFor(() => expect(save.mock.calls.at(-1)?.[0]).toMatchObject({
      provider: 'nous', access_mode: 'nous-portal', model_key: 'nous-main',
      runtime_options: { subagentModel: { provider: 'nous', accessMode: 'nous-portal', modelKey: 'nous-old' } },
    }));
    const persisted = save.mock.calls.at(-1)?.[0];
    const saveCount = save.mock.calls.length;
    unmount();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={persisted} onSaveLocalConfig={save} />);
    await waitFor(() => expect((screen.getByLabelText('Provider') as HTMLSelectElement).value).toBe('nous-portal'));
    expect(screen.queryByLabelText('Subagent provider')).toBeNull();
    expect((screen.getByLabelText('Model') as HTMLSelectElement).value).toBe(JSON.stringify(['nous', 'nous-portal', 'nous-main']));
    expect((screen.getByLabelText('Subagent model') as HTMLSelectElement).value).toBe(JSON.stringify(['nous', 'nous-portal', 'nous-old']));
    expect(save).toHaveBeenCalledTimes(saveCount);
  });

  it('keeps a rejected switch out of the deck and retries with the other provider for the same model', async () => {
    const save = vi.fn();
    hermes.configureProfile.mockRejectedValueOnce(new Error('Hermes rejected OpenRouter'));
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({
      ok: true, script: null, fields: [
        { name: 'modelKey', label: 'Model', control: 'catalog-select' },
        { name: 'subagentType', label: 'Subagents', control: 'select', options: [] },
        { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [] },
      ], catalogs: { 'configured-models': ['openrouter', 'nous'].map(provider => ({
        provider, key: 'shared', label: provider, providerModelId: 'org/shared',
      })) }, references: [], selectedKnownReferences: [], unresolvedSelectedIds: [],
    }) } as Response));
    render(<CardEditor cardId="switch-test" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={config} onSaveLocalConfig={save} />);
    const model = screen.getByLabelText('Model') as HTMLSelectElement;
    const provider = screen.getByLabelText('Provider') as HTMLSelectElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    fireEvent.change(provider, { target: { value: 'openrouter-api' } });
    fireEvent.change(model, { target: { value: JSON.stringify(['openrouter', 'openrouter-api', 'shared']) } });
    await screen.findByText(/Hermes rejected OpenRouter/);
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(provider, { target: { value: 'nous-portal' } });
    fireEvent.change(model, { target: { value: JSON.stringify(['nous', 'nous-portal', 'shared']) } });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(hermes.configureProfile).toHaveBeenLastCalledWith(expect.objectContaining({ provider: 'nous', model: 'org/shared' }));
    expect(save.mock.calls[0][0]).toMatchObject({ provider: 'nous', access_mode: 'nous-portal',
      runtime_options: { providerModelId: 'org/shared' } });
  });

  it('switches provider and publishes the selected OpenRouter model to Hermes', async () => {
    const save = vi.fn();
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({
      ok: true, script: null, fields: [
        { name: 'provider', label: 'Provider', control: 'select', options: [] },
        { name: 'accessMode', label: 'Access mode', control: 'select', options: [] },
        { name: 'modelKey', label: 'Model', control: 'catalog-select' },
        { name: 'subagentType', label: 'Subagents', control: 'select', options: [{ value: 'leaf', label: 'Leaf' }] },
        { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [{ value: 'low', label: 'Low' }] },
      ], catalogs: { 'configured-models': [
        { provider: 'openai', key: 'gpt', label: 'GPT', providerModelId: 'gpt' },
        { provider: 'openrouter', key: 'glm', label: 'GLM', providerModelId: 'z-ai/glm-5.2' },
      ] }, references: [], selectedKnownReferences: [], unresolvedSelectedIds: [],
    }) } as Response));
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={config} onSaveLocalConfig={save} />);
    const provider = screen.getByLabelText('Provider') as HTMLSelectElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    fireEvent.change(provider, { target: { value: 'openrouter-api' } });
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('Model'), { target: { value: JSON.stringify(['openrouter', 'openrouter-api', 'glm']) } });
    await waitFor(() => expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({
      provider: 'openrouter', model: 'z-ai/glm-5.2',
    })));
    expect(save.mock.calls.at(-1)?.[0]).toMatchObject({ provider: 'openrouter', access_mode: 'openrouter-api',
      model_key: 'glm', runtime_options: { providerModelId: 'z-ai/glm-5.2' } });
  });

  it('orders both lists and keeps a disconnected account out of the choices', async () => {
    hermes.modelOptions.mockResolvedValue({ providers: [
      { slug: 'openai-codex', authenticated: false, models: ['private-gpt'] },
      { slug: 'nous', authenticated: false, models: [] },
    ] });
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({
      ok: true, allowCodexAccount: true, fields: [
        { name: 'modelKey', label: 'Model', control: 'catalog-select' },
        { name: 'subagentType', label: 'Subagents', control: 'select', options: [] },
        { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [] },
      ], catalogs: { 'configured-models': [
        { provider: 'openrouter', key: 'shared', label: 'First', providerModelId: 'shared' },
        { provider: 'nous', key: 'shared', label: 'Second', providerModelId: 'shared' },
      ] }, references: [], selectedKnownReferences: [], unresolvedSelectedIds: [],
    }) } as Response));
    const save = vi.fn();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={{ ...config, provider: 'openrouter', access_mode: 'openrouter-api', model_key: 'shared' }}
      onSaveLocalConfig={save} />);
    const model = screen.getByLabelText('Model') as HTMLSelectElement;
    const provider = screen.getByLabelText('Provider') as HTMLSelectElement;
    await waitFor(() => expect([...provider.options].map(option => option.text)).toEqual(['OpenRouter', 'Nous Research', 'OpenAI']));
    expect([...model.options].map(option => option.text)).toEqual(['First']);
    fireEvent.change(provider, { target: { value: [...provider.options].find(option => option.text === 'OpenAI')?.value } });
    await screen.findByText(/Sign in with ChatGPT in Hermes/);
    expect(provider.value).toBe('chatgpt-account');
    expect(screen.getByText(/Authentication · My Account/)).toBeTruthy();
    expect([...model.options].map(option => option.text)).toEqual(['Select model']);
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(provider, { target: { value: 'nous-portal' } });
    expect([...model.options].map(option => option.text)).toEqual(['Select model', 'Second']);
    fireEvent.change(model, { target: { value: JSON.stringify(['nous', 'nous-portal', 'shared']) } });
    await waitFor(() => expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({ provider: 'nous', model: 'shared' })));
    expect(save.mock.calls.at(-1)?.[0]).toMatchObject({ provider: 'nous', access_mode: 'nous-portal', model_key: 'shared' });
    expect(screen.getByText(/Connect Nous Research in Hermes/)).toBeTruthy();
  });

  it('keeps an older saved model key when the live catalog uses the provider ID', async () => {
    hermes.modelOptions.mockResolvedValue({ providers: [] });
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({
      ok: true, fields: [
        { name: 'modelKey', label: 'Model', control: 'catalog-select' },
        { name: 'subagentType', label: 'Subagents', control: 'select', options: [] },
        { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [] },
      ], catalogs: { 'configured-models': [
        { provider: 'openrouter', key: 'google/gemini-2.5-pro', label: 'Gemini', providerModelId: 'google/gemini-2.5-pro' },
      ] }, references: [], selectedKnownReferences: [], unresolvedSelectedIds: [],
    }) } as Response));
    const save = vi.fn();
    render(<CardEditor cardId="builder" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={{ ...config, provider: 'openrouter', access_mode: 'openrouter-api', model_key: 'or-google-gemini-2.5-pro',
        runtime_options: { providerModelId: 'google/gemini-2.5-pro' } }} onSaveLocalConfig={save} />);
    const model = screen.getByLabelText('Model') as HTMLSelectElement;
    await waitFor(() => expect(model.value).toBe(JSON.stringify(['openrouter', 'openrouter-api', 'or-google-gemini-2.5-pro'])));
    expect(model.selectedOptions[0].text).toContain('google/gemini-2.5-pro (saved)');
    expect(save).not.toHaveBeenCalled();
  });

  it('uses the authorized connected account for both models under the single GPT provider', async () => {
    hermes.modelOptions.mockResolvedValue({ providers: [
      { slug: 'openai-codex', authenticated: true, models: ['gpt-shared', 'gpt-child'] },
      { slug: 'openai-api', authenticated: true, models: ['gpt-shared'] },
    ] });
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({ ok: true, allowCodexAccount: true, fields: [
      { name: 'modelKey', label: 'Model', control: 'catalog-select' },
      { name: 'subagentType', label: 'Subagents', control: 'select', options: [] },
      { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [] },
    ], catalogs: { 'configured-models': [
      { provider: 'openrouter', key: 'public-gpt', label: 'Public GPT', providerModelId: 'public-gpt' },
    ] }, references: [], selectedKnownReferences: [], unresolvedSelectedIds: [] }) } as Response));
    const save = vi.fn();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={{ ...config, runtime_options: { subagentType: 'leaf' } }} onSaveLocalConfig={save} />);
    const model = screen.getByLabelText('Model') as HTMLSelectElement;
    const child = screen.getByLabelText('Subagent model') as HTMLSelectElement;
    await waitFor(() => expect([...model.options].map(option => option.text)).toContain('gpt-shared'));
    const provider = screen.getByLabelText('Provider') as HTMLSelectElement;
    expect([...provider.options].map(option => option.text)).toEqual(['OpenRouter', 'Nous Research', 'OpenAI']);
    expect(provider.value).toBe('chatgpt-account');
    expect(screen.queryByLabelText('Subagent provider')).toBeNull();
    expect(hermes.modelOptions).toHaveBeenCalledWith('trading', 'model.options', { include_unconfigured: true, refresh: true });
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(model, { target: { value: JSON.stringify(['openai', 'chatgpt-account', 'gpt-shared']) } });
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(child, { target: { value: JSON.stringify(['openai', 'chatgpt-account', 'gpt-child']) } });
    await waitFor(() => expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({
      profile: 'trading', provider: 'openai-codex', model: 'gpt-shared',
      subagentModel: expect.objectContaining({ provider: 'openai-codex', model: 'gpt-child' }),
    })));
    expect(save.mock.calls.at(-1)?.[0]).toMatchObject({ provider: 'openai', access_mode: 'chatgpt-account', model_key: 'gpt-shared' });
  });

  it.each([false, undefined])('keeps private account choices out when the owner permission is %s', async (allowCodexAccount) => {
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({ ok: true, allowCodexAccount, fields: [
      { name: 'modelKey', label: 'Model', control: 'catalog-select' },
      { name: 'subagentType', label: 'Subagents', control: 'select', options: [] },
      { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [] },
    ], catalogs: { 'configured-models': [
      { provider: 'openrouter', key: 'public-gpt', label: 'Public GPT', providerModelId: 'public-gpt' },
    ] }, references: [], selectedKnownReferences: [], unresolvedSelectedIds: [] }) } as Response));
    const save = vi.fn();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={{ ...config, runtime_options: { subagentType: 'leaf', subagentModel: {
        provider: 'openai', accessMode: 'chatgpt-account', modelKey: 'gpt-saved', providerModelId: 'gpt-saved',
      } } }} onSaveLocalConfig={save} />);
    const model = screen.getByLabelText('Model') as HTMLSelectElement;
    const child = screen.getByLabelText('Subagent model') as HTMLSelectElement;
    const provider = screen.getByLabelText('Provider') as HTMLSelectElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    expect(screen.queryByLabelText('Subagent provider')).toBeNull();
    await screen.findAllByText(/OpenAI requires an application API key/);
    expect(provider.value).toBe('openai-api');
    expect([...provider.options].map(option => option.text)).toEqual(['OpenRouter', 'Nous Research', 'OpenAI']);
    expect(save).not.toHaveBeenCalled();
    expect(hermes.configureProfile).not.toHaveBeenCalled();
    for (const select of [model, child]) {
      expect([...select.options].some(option => option.value.includes('chatgpt-account'))).toBe(false);
    }
  });

  it.each([false, true])('uses a configured application API key regardless of a connected account (owner %s)', async owner => {
    hermes.modelOptions.mockResolvedValue({ providers: [
      { slug: 'openai-codex', authenticated: true, models: ['private-gpt'] },
      { slug: 'openai-api', authenticated: true, models: ['api-gpt'] },
    ] });
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({
      ok: true, allowCodexAccount: owner, openaiAccessMode:'openai-api', models:['api-gpt'],
      fields: [
        { name: 'modelKey', label: 'Model', control: 'catalog-select' },
        { name: 'subagentType', label: 'Subagents', control: 'select', options: [] },
        { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [] },
      ], catalogs: { 'configured-models': [] },
    }) } as Response));
    const save = vi.fn();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={config} onSaveLocalConfig={save} />);
    const model = screen.getByLabelText('Model') as HTMLSelectElement;
    const provider = screen.getByLabelText('Provider') as HTMLSelectElement;
    await waitFor(() => expect(provider.value).toBe('openai-api'));
    await waitFor(() => expect([...model.options].map(option => option.text)).toEqual(['Select model', 'api-gpt']));
    expect(screen.getByText(/Authentication · API Key/)).toBeTruthy();
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(model, { target: { value: JSON.stringify(['openai', 'openai-api', 'api-gpt']) } });
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      provider: 'openai', access_mode: 'openai-api', model_key: 'api-gpt',
    })));
    expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({
      provider: 'openai-api', model: 'api-gpt',
    }));
  });

  it('reads and updates Builder media models through Hermes without changing the Card model', async () => {
    hermes.imageModels.mockImplementation(async (path: string, init?: RequestInit) => {
      const kind = path.includes('video_gen') ? 'video' : 'image';
      return init?.method === 'PUT'
        ? { ok: true, model: `${kind}/two` }
        : { models: [{ id: `${kind}/one`, display: 'One' }, { id: `${kind}/two`, display: 'Two' }], current: `${kind}/one` };
    });
    const save = vi.fn();
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({ ok: true, fields: [
      { name: 'modelKey', label: 'Model', control: 'catalog-select' },
      { name: 'subagentType', label: 'Subagents', control: 'select', options: [] },
      { name: 'reasoningEffort', label: 'Reasoning effort', control: 'select', options: [] },
    ], catalogs: { 'configured-models': [] }, references: [], selectedKnownReferences: [], unresolvedSelectedIds: [] }) } as Response));
    render(<CardEditor cardId="builder" projectId="project" deckId="deck" activeTab="Runtime"
      localConfig={{ ...config, runtime: { ...config.runtime, profile: 'builder' } }} onSaveLocalConfig={save} />);
    expect(screen.getByText('Project folder access requires an isolated Builder workspace.')).toBeTruthy();
    expect(hermes.imageModels.mock.calls.some(([path]) => String(path).startsWith('/api/fs/'))).toBe(false);
    const select = screen.getByLabelText('Image model') as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe('image/one'));
    expect(save).not.toHaveBeenCalled();
    fireEvent.change(select, { target: { value: 'image/two' } });
    await waitFor(() => expect(select.value).toBe('image/two'));
    expect(hermes.imageModels).toHaveBeenCalledWith('/api/tools/toolsets/image_gen/model?profile=builder',
      expect.objectContaining({ method: 'PUT', body: JSON.stringify({ model: 'image/two' }) }));
    const video = screen.getByLabelText('Video model') as HTMLSelectElement;
    await waitFor(() => expect(video.value).toBe('video/one'));
    fireEvent.change(video, { target: { value: 'video/two' } });
    await waitFor(() => expect(video.value).toBe('video/two'));
    expect(hermes.imageModels).toHaveBeenCalledWith('/api/tools/toolsets/video_gen/model?profile=builder',
      expect.objectContaining({ method: 'PUT', body: JSON.stringify({ model: 'video/two' }) }));
    expect(save).not.toHaveBeenCalled();
  });

  it('lets a new Card author its missing job introduction without rewriting existing prompt blocks', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="research" cardName="Research" projectId="project" deckId="deck"
      activeTab="Prompt" localConfig={config} onSaveLocalConfig={save} />);
    fireEvent.click(screen.getByText('Essential instructions and advanced contracts'));
    fireEvent.change(screen.getByLabelText('ORCHESTRATOR SKILL'), {
      target: { value: 'Research checks documentary evidence and returns exact passages.' },
    });
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls.at(-1)?.[0].prompt_template).toBe(config.prompt_template
      + '\n\n[ORCHESTRATOR SKILL]\nResearch checks documentary evidence and returns exact passages.');
    await waitFor(() => expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({
      description: 'Category: specialist. Research.\nResearch checks documentary evidence and returns exact passages.',
    })));
  });

  it('publishes Identity and professional Job through the existing Soul writer and keeps the saved specialist contract', async () => {
    const save = vi.fn();
    const contract = { type: 'object', required: ['evidence'] };
    render(<CardEditor cardId="research" cardName="Research" projectId="project" deckId="deck"
      activeTab="Prompt" localConfig={{ ...config, output_contract: contract }} onSaveLocalConfig={save} />);
    expect(screen.getByText('Essential instructions and advanced contracts').closest('details')?.open).toBe(false);
    fireEvent.change(screen.getByLabelText('Job title'), { target: { value: 'Documentary Research Analyst' } });
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      professionalJob: 'Documentary Research Analyst', output_contract: contract, prompt_template: config.prompt_template,
    })));
    const soul = '# Identity\nYour name is Research.\n\n# Job\nYour professional occupation is Documentary Research Analyst.\n\n'
      + config.prompt_template;
    await waitFor(() => expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({
      soul: expect.stringContaining(soul + '\n\n# Saved deliverable requirements\n' + JSON.stringify(contract, null, 2)
        + '\n\n# Professional Integrity'),
    })));
    expect(compileCardSoul('Research', 'Analyst', 'Required analysis.', 'Return exact evidence.'))
      .toContain('# Saved deliverable requirements\nReturn exact evidence.');
  });

  it('replaces the custom icon checkbox with one visual selector and persists icon and No Icon consistently', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="research" projectId="project" deckId="deck" activeTab="Prompt"
      localConfig={{ ...config, professionalIcon: 'quant', professionalIconEnabled: false }}
      onSaveLocalConfig={save} onWorkspaceEnabledChange={vi.fn()} />);
    expect(screen.queryByText('Show workspace')).toBeNull();
    expect(screen.queryByRole('checkbox', { name: /use custom icon/i })).toBeNull();
    expect(screen.queryByRole('combobox', { name: 'Custom icon' })).toBeNull();
    const trigger = screen.getByRole('button', { name: /Agent icon: No Icon/ });
    expect(trigger.getAttribute('data-selected-icon')).toBe('none');

    fireEvent.click(trigger);
    const listbox = screen.getByRole('listbox', { name: 'Agent icons' });
    const options = within(listbox).getAllByRole('option');
    expect(options.length).toBeGreaterThan(10);
    expect(options.every(option => option.textContent === '')).toBe(true);
    expect(within(listbox).getByRole('option', { name: 'No Icon' }).getAttribute('aria-selected')).toBe('true');
    expect(within(listbox).getByRole('option', { name: 'Graphs' }).querySelector('svg')).not.toBeNull();

    fireEvent.click(within(listbox).getByRole('option', { name: 'Sigma' }));
    expect(screen.queryByRole('listbox')).toBeNull();
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      professionalIcon: 'quant', professionalIconEnabled: true,
    })));
    const selectedTrigger = screen.getByRole('button', { name: /Agent icon: Sigma/ });
    expect(selectedTrigger.getAttribute('data-selected-icon')).toBe('quant');

    fireEvent.click(selectedTrigger);
    fireEvent.click(screen.getByRole('option', { name: 'No Icon' }));
    await waitFor(() => expect(save).toHaveBeenLastCalledWith(expect.objectContaining({
      professionalIcon: undefined, professionalIconEnabled: false,
    })));
    expect(screen.getByRole('button', { name: /Agent icon: No Icon/ }).getAttribute('data-selected-icon'))
      .toBe('none');
  });

  it('loads workspace defaults and legacy explicit icons into the visual selector and supports keyboard navigation', async () => {
    const save = vi.fn();
    const { unmount } = render(<CardEditor cardId="designer-card" projectId="project" deckId="deck" activeTab="Prompt"
      localConfig={{ ...config, runtime: { kind: 'hermes', mode: 'delegate', profile: 'agent-gjt2ed' } }}
      onSaveLocalConfig={save} />);
    expect(screen.getByRole('button', { name: /Agent icon: Sun/ })).toBeTruthy();
    unmount();

    render(<CardEditor cardId="research" projectId="project" deckId="deck" activeTab="Prompt"
      localConfig={{ ...config, professionalIcon: 'presenter' }}
      onSaveLocalConfig={save} />);
    const trigger = screen.getByRole('button', { name: /Agent icon: Presenter/ });
    trigger.focus();
    fireEvent.keyDown(trigger, { key: 'ArrowDown' });
    const listbox = screen.getByRole('listbox', { name: 'Agent icons' });
    const presenter = within(listbox).getByRole('option', { name: 'Presenter' });
    expect(presenter.getAttribute('aria-selected')).toBe('true');
    expect(document.activeElement).toBe(presenter);
    fireEvent.keyDown(presenter, { key: 'ArrowRight' });
    const person = within(listbox).getByRole('option', { name: 'Agent' });
    expect(document.activeElement).toBe(person);
    fireEvent.keyDown(person, { key: 'Escape' });
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it('turns a custom Persona off without overwriting its saved text or Specialist Prompt', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="research" projectId="project" deckId="deck" activeTab="Prompt" localConfig={{
      ...config, personaEnabled: true, personaMode: 'custom', personaText: 'Check assumptions.',
    }} onSaveLocalConfig={save} />);
    const selector = screen.getByRole('combobox', { name: 'Persona' }) as HTMLSelectElement;
    expect(selector.closest('fieldset')?.nextElementSibling).toBe(screen.getByRole('group', { name: 'Agent color' }));
    expect(Array.from(selector.options, option => option.text)).toEqual(['Default', 'ISTJ', 'ISFJ', 'INFJ', 'INTJ',
      'ISTP', 'ISFP', 'INFP', 'INTP', 'ESTP', 'ESFP', 'ENFP', 'ENTP', 'ESTJ', 'ESFJ', 'ENFJ', 'ENTJ', 'Custom', 'None']);
    fireEvent.change(selector, { target: { value: 'none' } });
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      personaEnabled: false, personaMode: 'custom', personaText: 'Check assumptions.', prompt_template: config.prompt_template,
    })));
    expect(screen.queryByLabelText('Custom Persona')).toBeNull();
    fireEvent.change(selector, { target: { value: 'ENTP' } });
    expect(screen.getByText('Read complete Persona')).toBeTruthy();
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      personaEnabled: true, personaMode: 'default', personaTemplate: 'ENTP', personaText: 'Check assumptions.',
      prompt_template: config.prompt_template,
    })));
    fireEvent.change(selector, { target: { value: 'custom' } });
    expect((screen.getByLabelText('Custom Persona') as HTMLTextAreaElement).value).toBe('Check assumptions.');
    fireEvent.change(selector, { target: { value: 'default' } });
    await waitFor(() => expect(save).toHaveBeenLastCalledWith(expect.objectContaining({
      personaEnabled: true, personaMode: 'default', personaTemplate: undefined, personaText: 'Check assumptions.',
    })));
  });
  it('forwards saved parent effort and Leaf configuration to the bound profile', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Prompt" localConfig={{
      ...config, model_key: 'gpt-6.1-terra', reasoning_effort: 'low',
      runtime_options: {
        providerModelId: 'gpt-6.1-terra', subagentType: 'leaf',
        subagentModel: { provider: 'openai', accessMode: 'chatgpt-account', modelKey: 'gpt-6.1-terra', providerModelId: 'gpt-6.1-terra' },
      },
    }} onSaveLocalConfig={save} />);
    fireEvent.change(screen.getByLabelText('Job'), { target: { value: 'Verify a bounded finding.' } });
    await waitFor(() => expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({
      profile: 'trading', model: 'gpt-6.1-terra', provider: 'openai-codex',
      reasoningEffort: 'low', subagentType: 'leaf',
      subagentModel: { provider: 'openai-codex', model: 'gpt-6.1-terra', reasoningEffort: 'low' },
    })));
    expect(save.mock.calls.at(-1)?.[0]).toMatchObject({ reasoning_effort: 'low', runtime_options: { subagentType: 'leaf' } });
  });

  it('keeps Hermes toolset switches separate and mirrors confirmed selection without changing custom grants', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Tools" localConfig={config} onSaveLocalConfig={save} />);
    const control = await screen.findByLabelText('Enable Hermes web');
    expect(screen.getByRole('region', { name: 'Hermes tools' })).toBeTruthy();
    expect(screen.getByTestId('python-ide').textContent).toBe('trader');
    fireEvent.click(control);
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls.at(-1)?.[0]).toMatchObject({ tools: ['engraphis_get_memory'], toolsets: [] });
  });

  it('adds an available application capability and publishes the saved selection', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Tools" localConfig={config} onSaveLocalConfig={save} />);
    await screen.findByLabelText('Enable Hermes web');
    fireEvent.click(screen.getByLabelText('Selected only'));
    fireEvent.click(await screen.findByLabelText('Include canvas.inspect'));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls.at(-1)?.[0]).toMatchObject({
      tools: ['engraphis_get_memory', 'canvas.inspect'],
    });
  });

  it('registers a leave guard that saves pending tool edits immediately and clears it on unmount', async () => {
    const save = vi.fn();
    const register = vi.fn();
    const { unmount } = render(<CardEditor cardId="trader" projectId="project" deckId="deck"
      activeTab="Tools" localConfig={config} onSaveLocalConfig={save}
      onRegisterLeaveGuard={register} />);
    await screen.findByLabelText('Enable Hermes web');
    fireEvent.click(screen.getByLabelText('Selected only'));
    fireEvent.click(await screen.findByLabelText('Include canvas.inspect'));
    const guard = register.mock.calls.at(-1)?.[0] as (() => Promise<boolean>) | null;
    expect(guard).toBeTypeOf('function');
    await act(async () => {
      await expect(guard!()).resolves.toBe(true);
    });
    expect(save).toHaveBeenCalledWith(expect.objectContaining({
      tools: ['engraphis_get_memory', 'canvas.inspect'],
    }));
    unmount();
    expect(register).toHaveBeenLastCalledWith(null);
  });

  it('autosaves Magnetic shared readers without replacing its native mission toolset', async () => {
    const save = vi.fn();
    const readers = [
      'project.retrieve', 'engraphis_get_memory', 'engraphis_read_entity',
      'graphiti.get_entity_knows', 'graphiti.get_know', 'graphiti.search_knows',
      'agentgraph.read', 'agentgraph.search', 'agentgraph.inspect',
    ];
    hermes.loadProfile.mockResolvedValue(profileView({
      name: 'card_magentic',
      applicationConnectionConfigured: true,
      applicationTools: [],
      enabledMcpServers: [],
      toolsets: [{ name: 'card-tools', label: 'Card tools', enabled: true, toolCount: 2 }],
      taskMode: 'magnetic',
    }));
    vi.mocked(fetch).mockImplementation(async () => ({ ok: true, json: async () => ({
      ok: true,
      script: null,
      fields: [],
      catalogs: {},
      references: readers.map(canonicalId => ({
        canonicalId, displayName: canonicalId, available: true, grantEligible: true, grantProfiles: [],
      })),
      selectedKnownReferences: [],
      unresolvedSelectedIds: [],
      namespaces: ['project', 'engraphis', 'graphiti', 'agentgraph'],
    }) } as Response));
    const magnetic = {
      ...config,
      tools: [],
      toolsets: ['card-tools'],
      mcp_connection_ids: [],
      runtime: { kind: 'hermes' as const, mode: 'magentic_one' as const, profile: 'card_magentic' },
      runtime_options: { subagentType: 'none' as const },
    };
    render(<CardEditor cardId="card_magentic" projectId="project" deckId="deck"
      activeTab="Tools" localConfig={magnetic} onSaveLocalConfig={save} />);

    fireEvent.click(await screen.findByLabelText('Selected only'));
    for (const tool of readers) fireEvent.click(await screen.findByLabelText(`Include ${tool}`));

    await waitFor(() => expect(save.mock.calls.at(-1)?.[0]).toMatchObject({
      tools: readers,
      toolsets: ['card-tools'],
      mcp_connection_ids: [],
      runtime: magnetic.runtime,
    }));
    await waitFor(() => expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({
      profile: 'card_magentic',
      applicationTools: readers,
      enabledMcpServers: ['liquidaity'],
      enabledToolsets: ['card-tools'],
      taskMode: 'magnetic',
      cardScript: null,
    })));
  });

  it('saves compiled PromptBlocks without a second profile publication path', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="trader" projectId="project" deckId="deck" activeTab="Prompt" localConfig={config} onSaveLocalConfig={save} />);
    fireEvent.change(screen.getByLabelText('Job'), { target: { value: 'Research with exact citations.' } });
    await waitFor(() => expect(save).toHaveBeenCalled());
    const compiled = String(save.mock.calls.at(-1)?.[0].prompt_template || '');
    expect(compiled).toContain('[ROLE]\nResearch with exact citations.');
    expect(compiled).toContain('[GOAL]\nReturn evidence.');
    expect(compiled.indexOf('[ROLE]')).toBeLessThan(compiled.indexOf('[GOAL]'));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('keeps Runtime configuration free of usage counters and Card Run metrics reads', async () => {
    render(<CardEditor
      cardId="trader"
      projectId="project"
      deckId="deck"
      activeTab="Runtime"
      localConfig={config}
      onSaveLocalConfig={vi.fn()}
    />);
    expect(await screen.findByRole('region', { name: 'Runtime configuration' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: 'Runtime usage' })).toBeNull();
    expect(screen.queryByText(/Avg runtime:|Tokens:/)).toBeNull();
    expect(vi.mocked(fetch).mock.calls.some(([path]) => path === '/api/cards/runs/read')).toBe(false);
  });

  it('edits the logically named custom skill and keeps optional Hermes skills separate', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="trader" cardName="Trader" projectId="project" deckId="deck" activeTab="Skills" localConfig={config} onSaveLocalConfig={save} />);
    const editor = await screen.findByLabelText('Skill content');
    fireEvent.change(editor, { target: { value: cardSkill.replace('Verify market evidence.', 'Verify exact market evidence.') } });
    expect(screen.queryByText(/SKILL\.md/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save Skill' }));
    await waitFor(() => expect(hermes.saveSkill).toHaveBeenCalledWith(
      'trading',
      'trading',
      expect.stringContaining('Verify exact market evidence.'),
    ));
    await waitFor(() => expect(hermes.configureProfile).toHaveBeenCalledWith(expect.objectContaining({
      profile: 'trading',
      description: 'Category: specialist. Trader.',
      model: 'gpt-5.6-sol',
      provider: 'openai-codex',
      taskMode: '',
      enabledSkills: ['trading', 'research'],
      autoLoadSkills: ['trading', 'research'],
    })));
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      skills: ['trading', 'research'],
    })));
    expect(screen.queryByLabelText('Skill graph')).toBeNull();
    expect(screen.queryByLabelText('Learning')).toBeNull();
    expect(screen.queryByLabelText('Custom skill grants')).toBeNull();
  });

  it('creates the profile-scoped custom skill when Hermes does not have one yet', async () => {
    hermes.loadProfile.mockResolvedValue(profileView({
      skills: [{ name: 'research', enabled: true }],
      autoLoadSkills: ['research'],
    }));
    render(<CardEditor cardId="trader" cardName="Trader" projectId="project" deckId="deck" activeTab="Skills" localConfig={config} onSaveLocalConfig={vi.fn()} />);
    const editor = await screen.findByLabelText('Skill content');
    expect((editor as HTMLTextAreaElement).value).toContain('name: trading');
    fireEvent.click(screen.getByRole('button', { name: 'Save Skill' }));
    await waitFor(() => expect(hermes.createSkill).toHaveBeenCalledWith(
      'trading',
      'trading',
      expect.stringContaining('# Trader'),
    ));
  });

  it('allows multiple optional Hermes library skills without replacing the custom skill', async () => {
    const save = vi.fn();
    render(<CardEditor cardId="trader" cardName="Trader" projectId="project" deckId="deck" activeTab="Skills" localConfig={config} onSaveLocalConfig={save} />);
    const optional = await screen.findByLabelText('hermes-agent');
    fireEvent.click(optional);
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      skills: ['trading', 'research', 'hermes-agent'],
    })));
    expect(screen.getByText('Edit trading')).toBeTruthy();
  });

  it('retries an empty OpenRouter runtime catalog without remounting the Card', async () => {
    vi.useFakeTimers();
    try {
      const optionsCalls: string[] = [];
      vi.mocked(fetch).mockImplementation(async (input) => {
        const path = String(input);
        if (path === '/api/cards/options') {
          optionsCalls.push(path);
          return {
            ok: true,
            json: async () => ({
              ok: true,
              allowCodexAccount: true,
              openaiAccessMode: 'chatgpt-account',
              fields: [],
              catalogs: {
                'configured-models': optionsCalls.length === 1 ? [] : [{
                  provider: 'openrouter',
                  key: 'deepseek/deepseek-v4.1-flash-1214',
                  label: 'DeepSeek V4.1 Flash 1214',
                  providerModelId: 'deepseek/deepseek-v4.1-flash-1214',
                }],
              },
              catalogStatus: {
                openrouter: optionsCalls.length === 1 ? 'unavailable' : 'live',
                nous: 'live',
              },
            }),
          } as Response;
        }
        return { ok: true, json: async () => ({}) } as Response;
      });
      render(<CardEditor
        cardId="trader"
        projectId="project"
        deckId="deck"
        activeTab="Runtime"
        localConfig={config}
        onSaveLocalConfig={vi.fn()}
      />);
      const flush = async () => {
        for (let index = 0; index < 6; index += 1) {
          await act(async () => { await Promise.resolve(); });
        }
      };
      await flush();
      expect(optionsCalls).toHaveLength(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
      await flush();
      expect(optionsCalls).toHaveLength(2);
    } finally {
      vi.useRealTimers();
    }
  });
});
