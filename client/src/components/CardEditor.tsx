// Entity: Saved Cards
// Relationship: Edits the Card and subagent models under one provider and displays the selected authentication method with Hermes model, token and latency data.
// Entity: Agent Builder
// Relationship: Owns the human-facing Prompt, Runtime, Skills and Tools surfaces, including the embedded Script editor, and registers the pending-draft save guard before Card selection or drawer departure.
// Entity: IDD
// Relationship: This file loads the current Card-editor field and choice projection instead of maintaining a second runtime configuration dictionary.
// Entity: Card Profiles
// Relationship: Publishes Card profile settings and skills and presents Builder's native Hermes media model selectors.
// Entity: Builder Card
// Relationship: Shows the Builder workspace availability alongside the native media controls.
// Entity: Tool Catalog
// Relationship: Displays selected application capabilities from IDD, preserves unavailable saved selections, and edits the Card's explicit grants through checkboxes.
// Entity: Card Scripts
// Relationship: This file mounts the saved Python Script editor and persists only the visible Script configuration returned by that bounded editor.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';

import type {
  AgentCardRuntimeOptions,
  CardRuntime,
} from '../types/agentgraph';
import { CardScriptEditor } from '../features/agentbuilder/CardScriptEditor';
import { HermesMediaModel } from './HermesMediaModel';
import {
  PROFESSIONAL_JOBS,
  resolveProfessionalIconSelection,
  type ProfessionalIcon,
} from '../features/agentbuilder/rail/railVisibility';
import ProfessionalIconSelector from './ProfessionalIconSelector';
import personalityTemplates from '../../../apps/python-models/app/personality_templates.json';
import { applicationFetch } from '../lib/applicationApi';
import { buildBasicHermesCardSkill } from '../features/hermes/hermesCardSkill';
import type { HermesRuntimeSnapshot } from '../features/hermes/hermesRuntimeClient';
import { hermesRequest } from '../features/hermes/hermesHost';
import {
  configureHermesProfile,
  createHermesProfile,
  createHermesSkill,
  loadHermesProfile,
  loadHermesSkill,
  saveHermesSkill,
  type HermesProfileView,
} from '../features/hermes/hermesProfileClient';

type ModelOption = { key: string; label: string; providerModelId: string };
type ModelChoice = ModelOption & {
  provider: 'openrouter' | 'nous' | 'openai';
  accessMode: 'openrouter-api' | 'nous-portal' | 'chatgpt-account' | 'openai-api';
};
type ModelProvider = Pick<ModelChoice, 'provider' | 'accessMode'> & {
  label: string;
  models: ModelOption[];
};
type ModelSelection = {
  provider: string;
  accessMode: string;
  key: string;
  providerModelId?: string | null;
};
type ModelSelectionDraft = {
  scope: string;
  provider: ModelChoice['provider'];
  accessMode: ModelChoice['accessMode'];
  cardModel?: ModelChoice;
  subagentModel?: ModelChoice;
};
const modelChoiceValue = (provider: string, accessMode: string, key: string) => JSON.stringify([provider, accessMode, key]);

function matchesProvider(model: ModelSelection, provider: ModelProvider | undefined): boolean {
  return Boolean(provider && provider.provider === model.provider && provider.accessMode === model.accessMode);
}

function ProviderModelPicker({
  providers, activeProvider, saved, ready, subagent = false, providerStatus, onBrowse, onSelect,
}: {
  providers?: ModelProvider[];
  activeProvider: ModelProvider | undefined;
  saved: ModelSelection;
  ready: boolean;
  subagent?: boolean;
  providerStatus: (provider: ModelProvider) => string | null;
  onBrowse?: (provider: ModelProvider) => void;
  onSelect: (choice: ModelChoice) => void;
}) {
  const [search, setSearch] = useState('');
  const modelLabel = subagent ? 'Subagent model' : 'Model';
  const searchLabel = subagent ? 'Search subagent models' : 'Search models';
  const active = activeProvider;
  useEffect(() => setSearch(''), [active?.accessMode]);
  const searchText = search.trim().toLowerCase();
  const visible = active?.models.filter(model =>
    `${model.label} ${model.key} ${model.providerModelId}`.toLowerCase().includes(searchText),
  ) ?? [];
  const showingSavedProvider = !active || matchesProvider(saved, active);
  const modelValue = active && showingSavedProvider && saved.key
    ? modelChoiceValue(active.provider, active.accessMode, saved.key) : '';
  const showingSavedModel = visible.some(model => model.key === saved.key) && Boolean(modelValue);
  const status = active && providerStatus(active);
  return (
    <div style={{ display: 'grid', gap: 8, minWidth: 0 }}>
      {onBrowse && providers && <label style={{ display: 'grid', gap: 6, color: '#E0DED5', fontSize: 12 }}>
        Provider
        <select aria-label="Provider" disabled={!ready} value={active?.accessMode ?? ''}
          onChange={event => {
            const next = providers.find(option => option.accessMode === event.target.value);
            if (!next) return;
            onBrowse(next);
            setSearch('');
          }}>
          {!active && <option value="" disabled>{saved.key ? 'Saved provider unavailable' : 'Select provider'}</option>}
          {providers.map(option => <option key={option.accessMode} value={option.accessMode}>{option.label}</option>)}
        </select>
      </label>}
      {onBrowse && active?.provider==='openai' && <span style={{fontSize:11,color:'#b5c8c7'}}>
        Authentication · {active.accessMode==='chatgpt-account'?'My Account':'API Key'}
      </span>}
      <input aria-label={searchLabel} placeholder={searchLabel} value={search}
        disabled={!ready || !active}
        onChange={event => setSearch(event.target.value)}
        style={{ width: '100%', minWidth: 0, padding: '6px 8px',
          background: 'rgba(20,24,28,.52)', color: '#fff', border: '1px solid #3A3A3A', borderRadius: 6 }} />
      <label style={{ display: 'grid', gap: 6, color: '#E0DED5', fontSize: 12, minWidth: 0 }}>
        {modelLabel}
        <select aria-label={modelLabel} disabled={!ready || !active} value={modelValue}
          onChange={event => {
            if (!active || !ready) return;
            const selected = visible.find(model =>
              modelChoiceValue(active.provider, active.accessMode, model.key) === event.target.value);
            if (selected) onSelect({ ...selected, provider: active.provider, accessMode: active.accessMode });
          }}>
          {showingSavedProvider && saved.key && !showingSavedModel
            ? <option disabled value={modelValue}>{saved.providerModelId || saved.key} (saved)</option>
            : !modelValue && <option value="" disabled>{searchText && !visible.length ? 'No matching models' : 'Select model'}</option>}
          {active && visible.map(model => {
            const value = modelChoiceValue(active.provider, active.accessMode, model.key);
            return <option key={value} value={value}>{model.label}</option>;
          })}
        </select>
      </label>
      {status ? <div role="status" style={{ color: '#80969F', fontSize: 11 }}>{status}</div> : null}
    </div>
  );
}
type SavedSubagentModel = NonNullable<AgentCardRuntimeOptions['subagentModel']>;
type SavedSubagentType = NonNullable<AgentCardRuntimeOptions['subagentType']>;
type SavedCardScript = NonNullable<AgentCardRuntimeOptions['script']>;
const DEFAULT_SUBAGENT_MODEL: SavedSubagentModel = {
  provider: 'openrouter',
  accessMode: 'openrouter-api',
  modelKey: 'deepseek/deepseek-v4.1-flash-1017',
  providerModelId: 'deepseek/deepseek-v4.1-flash-1017',
};

function blankCardScript(): SavedCardScript {
  return {
    enabled: false,
    source: '',
    version: 1,
    author: {},
    sourceHash: '',
    compiledHash: '',
    paletteFingerprint: '',
    compiled: {},
    lastValidation: {
      status: 'blank', executionTested: false, errors: [], toolHandles: [],
    },
  };
}

function hermesProfileProvider(
  provider: CardEditorConfig['provider'],
  accessMode: CardEditorConfig['access_mode'],
): string {
  if (provider === 'openai' && accessMode === 'chatgpt-account') return 'openai-codex';
  if (provider === 'openai' && accessMode === 'openai-api') return 'openai-api';
  return String(provider || '').trim();
}

function hermesProfileDescription(
  runtime: CardRuntime,
  cardName: string,
  prompt: string,
): string {
  const category = runtime.mode === 'main'
    ? 'Category: system. User-facing Project orchestrator.'
    : runtime.mode === 'magentic_one'
      ? 'Category: team. Fixed saved blue-wire specialist roster.'
      : runtime.profile === 'team'
        ? 'Category: agent development.'
        : runtime.profile === 'builder'
          ? 'Category: builder. Prompts, saved Cards, UI, and supporting code.'
          : runtime.profile === 'thinkgraph'
            ? 'Category: memory. Engraphis reasoning and operational knowledge.'
            : runtime.profile === 'knowgraph'
              ? 'Category: research. Firecrawl evidence and Graphiti sourced knowledge.'
              : `Category: specialist. ${String(cardName || runtime.profile).trim()}.`;
  const callGuidance = parsePromptTemplate(prompt).orchestratorSkill.trim();
  return callGuidance ? `${category}\n${callGuidance}` : category;
}
type InputDictionaryEditorField = {
  name: string;
  label: string;
  control: 'select' | 'catalog-select' | 'catalog-multiselect' | 'number' | 'integer' | 'text' | 'checkbox';
  options?: Array<{ value: string; label: string }>;
};

function parseCardEditorOptions(payload: unknown): {
  fields: InputDictionaryEditorField[];
  modelsByProvider: Record<string, ModelOption[]>;
} {
  if (!payload || typeof payload !== 'object') {
    throw new Error('runtime_options_invalid');
  }
  const document = payload as Record<string, unknown>;
  if (!Array.isArray(document.fields)) {
    throw new Error('runtime_options_invalid');
  }
  const fields = document.fields.filter((field): field is InputDictionaryEditorField => (
    Boolean(field)
    && typeof field === 'object'
    && typeof (field as InputDictionaryEditorField).name === 'string'
    && typeof (field as InputDictionaryEditorField).label === 'string'
    && typeof (field as InputDictionaryEditorField).control === 'string'
  ));
  const catalogs = document.catalogs && typeof document.catalogs === 'object'
    ? document.catalogs as Record<string, unknown>
    : {};
  const models = Array.isArray(catalogs['configured-models'])
    ? catalogs['configured-models']
    : [];
  const modelsByProvider: Record<string, ModelOption[]> = {};
  for (const rawModel of models) {
    if (!rawModel || typeof rawModel !== 'object') continue;
    const model = rawModel as Record<string, unknown>;
    const provider = String(model.provider || '').trim();
    const key = String(model.key || '').trim();
    const label = String(model.label || '').trim();
    const providerModelId = String(model.providerModelId || '').trim();
    if (!provider || !key || !label || !providerModelId) continue;
    (modelsByProvider[provider] ||= []).push({ key, label, providerModelId });
  }
  return { fields, modelsByProvider };
}
type DisplayedToolRow = {
  name: string;
  title?: string;
  description?: string;
  availability: 'available' | 'disabled' | 'stale';
};

type InputDictionaryToolReference = {
  canonicalId: string;
  displayName?: string;
  shortDescription?: string;
  available: boolean;
  grantEligible: boolean;
  grantProfiles: string[];
};

type InputDictionaryToolPage = {
  references: InputDictionaryToolReference[];
  selectedKnownReferences: InputDictionaryToolReference[];
  unresolvedSelectedIds: string[];
  namespaces: string[];
  total: number;
  offset: number;
  limit: number;
  hasMore: boolean;
};

function buildInputDictionarySelectedRows(
  selectedReferences: InputDictionaryToolReference[],
  unresolvedSelectedIds: string[],
): DisplayedToolRow[] {
  const known = selectedReferences.map((reference) => ({
      name: reference.canonicalId,
      title: reference.displayName || reference.canonicalId,
      description: reference.shortDescription,
      availability: reference.available ? 'available' as const : 'disabled' as const,
    }));
  const knownNames = new Set(known.map((reference) => reference.name));
  return [
    ...known,
    ...unresolvedSelectedIds
      .filter((canonicalId) => !knownNames.has(canonicalId))
      .map((canonicalId) => ({ name: canonicalId, availability: 'stale' as const })),
  ];
}

interface CardEditorProps {
  cardId?: string;
  projectId?: string;
  deckId?: string;
  activeTab: string;
  cardName?: string;
  onChangeCardName?: (value: string) => void;
  localConfig?: CardEditorConfig | null;
  onSaveLocalConfig?: (config: CardEditorConfig) => void | Promise<void>;
  onRegisterLeaveGuard?: (guard: (() => Promise<boolean>) | null) => void;
  workspaceEnabled?: boolean;
  onWorkspaceEnabledChange?: (enabled: boolean) => void;
  wiredConnections?: Array<{
    cardId: string;
    cardRevisionId: string;
    title: string;
    profile: string;
    direction: 'incoming' | 'outgoing';
    edgeType: 'flow' | 'magentic_option';
    prompt?: string;
  }>;
  runtimeSnapshot?: HermesRuntimeSnapshot;
}

export type CardEditorConfig = {
  runtime: CardRuntime;
  runtime_options?: AgentCardRuntimeOptions | null;
  parent_graph_id?: string | null;
  role?: string | null;
  personaEnabled?: boolean;
  personaMode?: 'default' | 'custom';
  personaTemplate?: string;
  personaText?: string;
  professionalJob?: string;
  professionalIcon?: string;
  professionalIconEnabled?: boolean;
  stellarColorOverride?: string;
  output_contract?: unknown;
  provider?: 'openai' | 'openrouter' | 'nous' | 'local_openai_compatible' | '' | null;
  access_mode?: 'chatgpt-account' | 'openai-api' | 'openrouter-api' | 'nous-portal' | '' | null;
  model_key?: string | null;
  reasoning_effort?: 'low' | 'medium' | 'high' | 'xhigh' | 'max' | 'ultra' | null;
  prompt_template?: string | null;
  tools?: unknown[];
  skills?: unknown[];
  toolsets?: unknown[];
  mcp_connection_ids?: unknown[];
};

function formatDuration(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return 'unavailable';
  const totalSeconds = Math.max(0, Math.floor(value / 1_000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

export function compileCardSoul(name: string, job: string | undefined, prompt: string, outputContract?: unknown, persona?: string): string {
  const identity = name.trim().replace(/\s+/g, ' ');
  const occupation = job?.trim().replace(/\s+/g, ' ');
  const headings = [identity && `# Identity\nYour name is ${identity}.`,
    occupation && `# Job\nYour professional occupation is ${occupation}.`].filter(Boolean);
  const legacyOutput = typeof outputContract === 'string' ? outputContract.trim() : outputContract == null ? '' : JSON.stringify(outputContract, null, 2);
  const integrity = '# Professional Integrity\nPerform meaningful work within your assigned Job. Produce genuine results. '
    + 'Distinguish completed work from intended work. Report evidence, qualifications, sources, uncertainty, limitations, and failures honestly. '
    + 'Preserve useful discoveries through the established memory architecture. Respect authorized tools and professional boundaries. '
    + 'Work efficiently and accept completion, release, and cancellation. Your retained contributions and Skills remain available after active work ends.';
  return [...headings, ...(prompt ? [prompt] : []),
    ...(legacyOutput && !prompt.includes(legacyOutput) ? [`# Saved deliverable requirements\n${legacyOutput}`] : []),
    ...(persona?.trim() ? [`# Working style\n${persona.trim()}`] : []), integrity].join('\n\n');
}

function formatTokens(value: number | null): string {
  return value === null || !Number.isFinite(value)
    ? 'unavailable'
    : Math.round(value).toLocaleString('en-US');
}

type PromptFields = {
  role: string;
  goal: string;
  constraints: string;
  ioSchema: string;
  memoryPolicy: string;
  outputExpectations: string;
  orchestratorSkill: string;
};

const PROMPT_HEADINGS: Record<string, keyof PromptFields> = {
  ROLE: 'role', GOAL: 'goal', CONSTRAINTS: 'constraints',
  IO_SCHEMA: 'ioSchema', INPUT_SCHEMA: 'ioSchema', MEMORY_POLICY: 'memoryPolicy',
  OUTPUT_EXPECTATIONS: 'outputExpectations', OUTPUT_CONTRACT: 'outputExpectations',
  OUTPUT_REQUIREMENTS: 'outputExpectations',
  ORCHESTRATOR_SKILL: 'orchestratorSkill',
};

function promptHeadingKey(label: string): string {
  return label.trim().toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_+|_+$/g, '');
}

const CANONICAL_PROMPT_HEADING: Record<keyof PromptFields, string> = {
  role: 'ROLE',
  goal: 'GOAL',
  constraints: 'CONSTRAINTS',
  ioSchema: 'IO_SCHEMA',
  memoryPolicy: 'MEMORY_POLICY',
  outputExpectations: 'OUTPUT_EXPECTATIONS',
  orchestratorSkill: 'ORCHESTRATOR SKILL',
};

function stripRetiredConnectedAgentSections(template: string): string {
  const retired = new Set(['ALL_CONNECTED_AGENTS', 'ALL_AGENTS_CONNECTED']);
  const headings = promptHeadings(template);
  let result = template;
  for (let index = headings.length - 1; index >= 0; index -= 1) {
    const heading = headings[index];
    if (!retired.has(promptHeadingKey(heading.label))) continue;
    const end = headings[index + 1]?.index ?? template.length;
    result = result.slice(0, heading.index) + result.slice(end);
  }
  return result.trim();
}

function promptHeadings(template: string) {
  const headings: Array<{ label: string; index: number; end: number }> = [];
  let fence: string | null = null;
  for (const line of template.matchAll(/^.*(?:\r?\n|$)/gm)) {
    const marker = line[0].match(/^\s*(`{3,}|~{3,})/);
    if (marker) {
      if (!fence) fence = marker[1];
      else if (marker[1][0] === fence[0] && marker[1].length >= fence.length) fence = null;
      continue;
    }
    if (fence) continue;
    const heading = line[0].match(/^(?:\[([^\]\r\n]+)\][ \t]*|#{1,6}[ \t]+([^\r\n]+))(?:\r?\n|$)/);
    if (heading) headings.push({ label: heading[1] ?? heading[2], index: line.index!, end: line.index! + line[0].length });
  }
  return headings;
}

function assertUniqueCanonicalPromptSections(template: string): void {
  const seen = new Set<keyof PromptFields>();
  for (const heading of promptHeadings(template)) {
    const field = PROMPT_HEADINGS[promptHeadingKey(heading.label)];
    if (!field) continue;
    if (seen.has(field)) {
      const canonical = CANONICAL_PROMPT_HEADING[field];
      throw new Error(`card_prompt_duplicate_section:${canonical}. Keep exactly one [${canonical}] block before saving.`);
    }
    seen.add(field);
  }
}

function promptFieldRanges(template: string) {
  // Headings delimit editable blocks; they do not classify the text inside them.
  const headings = promptHeadings(template);
  const ranges: Array<{ key: string; label: string; start: number; end: number }> = [];
  const seen = new Set<keyof PromptFields>();
  headings.forEach((heading, index) => {
    const field = PROMPT_HEADINGS[promptHeadingKey(heading.label)];
    const key = field && !seen.has(field) ? field : `section:${heading.index}`;
    if (field) seen.add(field);
    const start = heading.end;
    const end = headings[index + 1]?.index ?? template.length;
    const body = template.slice(start, end);
    const leading = body.match(/^\s*/)?.[0].length || 0;
    const trailing = body.match(/\s*$/)?.[0].length || 0;
    ranges.push({ key, label: heading.label, start: start + leading, end: Math.max(start + leading, end - trailing) });
  });
  const preambleEnd = headings[0]?.index ?? template.length;
  if (template.slice(0, preambleEnd).trim()) {
    ranges.unshift({ key: 'instructions', label: 'Instructions', start: 0, end: preambleEnd });
  }
  return ranges;
}

function parsePromptTemplate(template: string): PromptFields & Record<string, string> {
  template = stripRetiredConnectedAgentSections(template);
  const fields: PromptFields & Record<string, string> = {
    role: '', goal: '', constraints: '', ioSchema: '', memoryPolicy: '', outputExpectations: '',
    orchestratorSkill: '',
  };
  for (const range of promptFieldRanges(template)) fields[range.key] = template.slice(range.start, range.end);
  return fields;
}

function serializePromptFields(fields: PromptFields & Record<string, string>, original: string, edited: Record<string, boolean>): string {
  original = stripRetiredConnectedAgentSections(original);
  const ranges = promptFieldRanges(original);
  const previous = parsePromptTemplate(original);
  let result = original;
  for (const range of [...ranges].reverse()) {
    if (edited[range.key] && fields[range.key] !== previous[range.key]) {
      result = result.slice(0, range.start) + fields[range.key] + result.slice(range.end);
    }
  }
  const newline = original.includes('\r\n') ? '\r\n' : '\n';
  for (const [key, heading] of Object.entries(CANONICAL_PROMPT_HEADING) as Array<[keyof PromptFields, string]>) {
    if (!edited[key] || ranges.some((range) => range.key === key) || !fields[key]) continue;
    result += `${result ? newline + newline : ''}[${heading}]${newline}${fields[key]}`;
  }
  return result;
}

function parseListText(value: string): string[] {
  const text = String(value || '').trim();
  if (!text) return [];
  return text
    .split(/[\r\n,]+/)
    .map((entry) => entry.replace(/^[-*]\s*/, '').trim())
    .filter(Boolean);
}

async function loadCardScriptRuntime(
  projectId: string,
  deckId: string,
  cardId: string,
): Promise<Record<string, unknown> | null> {
  const params = new URLSearchParams({ projectId, deckId, cardId });
  const response = await applicationFetch(`/api/idd/card-script-runtime?${params}`, {
    credentials: 'include',
  });
  const payload = await response.json().catch(() => null) as Record<string, unknown> | null;
  if (!response.ok || payload?.ok !== true) {
    throw new Error(String(payload?.error || 'card_script_runtime_unavailable'));
  }
  const script = payload.script;
  if (script === null || script === undefined) return null;
  if (!script || typeof script !== 'object' || Array.isArray(script)) {
    throw new Error('card_script_runtime_invalid');
  }
  return script as Record<string, unknown>;
}

export function CardEditor({
  cardId = '',
  projectId = '',
  deckId = '',
  activeTab,
  cardName = '',
  onChangeCardName,
  localConfig,
  onSaveLocalConfig,
  onRegisterLeaveGuard,
  workspaceEnabled,
  onWorkspaceEnabledChange,
  wiredConnections = [],
  runtimeSnapshot,
}: CardEditorProps) {
  const isLocalConfigMode = Boolean(localConfig && onSaveLocalConfig);
  const outboundWiredConnections = wiredConnections.filter(
    (connection) => connection.direction === 'outgoing',
  );
  const [saveCardErrorMessage, setSaveCardErrorMessage] = useState<string | null>(null);
  const [selectedConnectedCardId, setSelectedConnectedCardId] = useState<string | null>(null);
  const cardSaveInFlightRef = useRef<Promise<boolean> | null>(null);
  const [draftRevision, setDraftRevision] = useState(0);
  const cardDraftRevisionRef = useRef(0);
  const runtimeKind = localConfig?.runtime.kind;
  const runtimeMode = localConfig?.runtime.mode;
  const selectedConnectedCard = outboundWiredConnections.find(
    (connection) => connection.cardId === selectedConnectedCardId,
  ) || null;
  const selectedConnectedIntroduction = selectedConnectedCard
    ? parsePromptTemplate(String(selectedConnectedCard.prompt || '')).orchestratorSkill.trim()
    : '';
  const [cardNameDraft, setCardNameDraft] = useState(cardName);

  useEffect(() => {
    setSelectedConnectedCardId(null);
  }, [cardId]);
  const [provider, setProvider] = useState<NonNullable<CardEditorConfig['provider']>>('');
  const [accessMode, setAccessMode] = useState<
    'chatgpt-account' | 'openai-api' | 'openrouter-api' | 'nous-portal' | ''
  >('');
  const [{ key: modelKey, providerModelId }, setModel] = useState<{
    key: string; providerModelId?: string | null;
  }>({ key: '' });
  const [orchestratorEnabled, setOrchestratorEnabled] = useState(false);
  const [orchestratorTouched, setOrchestratorTouched] = useState(false);
  const [subagentModel, setSubagentModel] = useState<SavedSubagentModel>(DEFAULT_SUBAGENT_MODEL);
  const [subagentType, setSubagentType] = useState<SavedSubagentType>('none');
  const [subagentTouched, setSubagentTouched] = useState(false);
  const [subagentTypeTouched, setSubagentTypeTouched] = useState(false);
  const [scriptDraft, setScriptDraft] = useState<SavedCardScript>(blankCardScript);
  const scriptDraftCacheRef = useRef<Map<string, SavedCardScript>>(new Map());
  const dirtyScriptCardsRef = useRef<Set<string>>(new Set());
  const [reasoningEffort, setReasoningEffort] = useState<
    'low' | 'medium' | 'high' | 'xhigh' | 'max' | 'ultra' | ''
  >('');
  const [modelsByProvider, setModelsByProvider] = useState<Record<string, ModelOption[]>>({});
  const optionsScope = JSON.stringify([projectId, deckId, cardId]);
  const [modelSelectionDraft, setModelSelectionDraft] = useState<ModelSelectionDraft | null>(null);
  const [codexAccountScope, setCodexAccountScope] = useState<string | null>(null);
  const allowCodexAccount = codexAccountScope === optionsScope;
  const [openaiMode,setOpenaiMode] = useState<'chatgpt-account'|'openai-api'|'unavailable'>('unavailable');
  const gptAccessMode = openaiMode === 'chatgpt-account' && allowCodexAccount ? 'chatgpt-account' : 'openai-api';
  const accountProfile = localConfig?.runtime.profile;
  const inventoryScope = JSON.stringify([optionsScope, accountProfile, allowCodexAccount, openaiMode]);
  const [accountInventory, setAccountInventory] = useState<{
    scope: string;
    models: ModelChoice[];
    connectedProviders: Record<string, boolean>;
    capabilities: Record<string, Record<string, { reasoning_efforts?: string[] | null }>>;
    status: 'ready' | 'failed';
    keyError?: string;
  } | null>(null);
  const currentInventory = accountInventory?.scope === inventoryScope ? accountInventory : null;
  const [catalogStatus, setCatalogStatus] = useState<Record<string, string>>({});
  const [cardEditorFields, setCardEditorFields] = useState<InputDictionaryEditorField[]>([]);
  const [runtimeOptionsStatus, setRuntimeOptionsStatus] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [toolDictionaryPage, setToolDictionaryPage] = useState<InputDictionaryToolPage>({
    references: [],
    selectedKnownReferences: [],
    unresolvedSelectedIds: [],
    namespaces: [],
    total: 0,
    offset: 0,
    limit: 100,
    hasMore: false,
  });
  const [toolDictionaryQuery, setToolDictionaryQuery] = useState('');
  const [showSelectedToolsOnly, setShowSelectedToolsOnly] = useState(true);
  const [toolDictionaryBusy, setToolDictionaryBusy] = useState(true);
  const [toolOptionsError, setToolOptionsError] = useState(false);
  const [promptText, setPromptText] = useState('');
  const [personaSelection, setPersonaSelection] = useState('none');
  const [personaText, setPersonaText] = useState('');
  const selectedType = personaSelection;
  const selectedPersona = Object.hasOwn(personalityTemplates, selectedType)
    ? personalityTemplates[selectedType as keyof typeof personalityTemplates] : undefined;
  const [professionalJob, setProfessionalJob] = useState('');
  const [professionalIconSelection, setProfessionalIconSelection] = useState<ProfessionalIcon | null>(null);
  const [stellarColorOverride, setStellarColorOverride] = useState('');
  const [promptParts, setPromptParts] = useState<PromptFields & Record<string, string>>({
    role: '',
    goal: '',
    constraints: '',
    ioSchema: '',
    memoryPolicy: '',
    outputExpectations: '',
    orchestratorSkill: '',
  });
  const [promptPartsTouched, setPromptPartsTouched] = useState<Record<string, boolean>>({});
  const [toolsText, setToolsText] = useState('');
  const [skillsText, setSkillsText] = useState('');
  const [toolsetsText, setToolsetsText] = useState('');
  const [mcpConnectionIdsText, setMcpConnectionIdsText] = useState('');
  const [hermesProfile, setHermesProfile] = useState<HermesProfileView | null>(null);
  const [hermesProfileStatus, setHermesProfileStatus] = useState<'idle' | 'loading' | 'ready' | 'failed'>('idle');
  const [hermesProfileError, setHermesProfileError] = useState<string | null>(null);
  const [hermesProfileBusy, setHermesProfileBusy] = useState(false);
  const [skillEditor, setSkillEditor] = useState<{
    name: string;
    content: string;
    savedContent: string;
    exists: boolean;
    status: 'loading' | 'ready' | 'saving' | 'failed';
    error?: string;
  } | null>(null);
  const draftDirtyRef = useRef(false);
  useEffect(() => {
    setCardNameDraft(cardName);
  }, [cardId, cardName]);

  useEffect(() => {
    let active = true;
    setRuntimeOptionsStatus('loading');
    setCardEditorFields([]);
    setModelsByProvider({});
    setModelSelectionDraft(null);
    setCodexAccountScope(null);
    setOpenaiMode('unavailable');
    void applicationFetch('/api/cards/options')
      .then(async (response) => {
        const payload = await response.json();
        if (!response.ok || payload?.ok !== true) {
          throw new Error('runtime_options_unavailable');
        }
        const parsed = parseCardEditorOptions(payload);
        if (active) {
          setCardEditorFields(parsed.fields);
          setModelsByProvider(parsed.modelsByProvider);
          setCodexAccountScope(payload.allowCodexAccount === true ? optionsScope : null);
          setOpenaiMode(payload.openaiAccessMode === 'openai-api' ? 'openai-api'
            : payload.allowCodexAccount === true && payload.openaiAccessMode !== 'unavailable' ? 'chatgpt-account' : 'unavailable');
          setCatalogStatus(payload.catalogStatus && typeof payload.catalogStatus === 'object' ? payload.catalogStatus : {});
          setRuntimeOptionsStatus('ready');
        }
      })
      .catch(() => {
        if (active) {
          setCardEditorFields([]);
          setModelsByProvider({});
          setRuntimeOptionsStatus('failed');
        }
      });
    return () => {
      active = false;
    };
  }, [optionsScope]);

  useEffect(() => {
    if (activeTab !== 'Runtime' || runtimeOptionsStatus !== 'ready' || !accountProfile) return;
    let active = true;
    // The first non-blocking picker response can omit live account models.
    void hermesRequest(accountProfile, 'model.options', { include_unconfigured: true, refresh: true })
      .then(async (result) => {
        if (!active) return;
        if (!Array.isArray(result.providers)) throw new Error('model_options_invalid');
        let keyError: string|undefined;
        let apiModels: Set<string>|undefined;
        if (openaiMode === 'openai-api') {
          try {
            const response = await applicationFetch('/api/cards/openai-models');
            const data = await response.json();
            if (response.ok && Array.isArray(data.models)) apiModels = new Set(data.models);
            else keyError = response.status === 401 ? 'OpenAI rejected the configured API key.' : 'OpenAI API model catalog unavailable.';
          } catch { keyError = 'OpenAI API model catalog unavailable.'; }
          if (!active) return;
        }
        const rows = result.providers.filter(row => row.slug !== 'openai-codex' || allowCodexAccount);
        const models = rows.flatMap((row): ModelChoice[] => {
          if (row.authenticated !== true || (row.slug !== 'openai-codex' && row.slug !== 'openai-api')) return [];
          const mode = row.slug === 'openai-codex' ? 'chatgpt-account' : 'openai-api';
          if (mode !== openaiMode || keyError) return [];
          return (row.models || []).filter(id => !apiModels || apiModels.has(id)).map((id) => ({
            provider: 'openai', accessMode: mode, key: id,
            label: id, providerModelId: id,
          }));
        });
        setAccountInventory({
          scope: inventoryScope,
          models, keyError,
          connectedProviders: Object.fromEntries(rows.map(row => [row.slug, row.authenticated === true])),
          capabilities: Object.fromEntries(rows.map(row => [row.slug, row.capabilities ?? {}])),
          status: 'ready',
        });
      })
      .catch(() => {
        if (active) setAccountInventory({
          scope: inventoryScope, models: [], connectedProviders: {}, capabilities: {}, status: 'failed',
        });
      });
    return () => { active = false; };
  }, [activeTab, allowCodexAccount, accountProfile, inventoryScope, openaiMode, runtimeOptionsStatus]);

  useEffect(() => {
    if (!isLocalConfigMode || !localConfig) return;
    // A response to an earlier save must not replace edits made while it was pending.
    if (draftDirtyRef.current || cardSaveInFlightRef.current) return;
    draftDirtyRef.current = false;
    setSubagentTouched(false);
    setSubagentTypeTouched(false);
    setOrchestratorTouched(false);
    setProvider(localConfig.provider || '');
    setAccessMode(
      localConfig.access_mode === 'chatgpt-account'
      || localConfig.access_mode === 'openai-api'
      || localConfig.access_mode === 'openrouter-api'
      || localConfig.access_mode === 'nous-portal'
        ? localConfig.access_mode
        : '',
    );
    setModel({ key: localConfig.model_key || '',
      providerModelId: localConfig.runtime_options?.providerModelId });
    setOrchestratorEnabled(
      localConfig.runtime.mode === 'main'
      || localConfig.runtime_options?.orchestrator === true,
    );
    const savedSubagentModel = localConfig.runtime_options?.subagentModel;
    const savedSubagentType = localConfig.runtime_options?.subagentType;
    setSubagentType(
      savedSubagentType === 'leaf' || savedSubagentType === 'recursive'
        ? savedSubagentType
        : 'none',
    );
    setSubagentModel(
      localConfig.runtime.kind === 'hermes' && savedSubagentModel
        ? savedSubagentModel
        : DEFAULT_SUBAGENT_MODEL,
    );
    const savedScript = localConfig.runtime_options?.script
      ? structuredClone(localConfig.runtime_options.script)
      : blankCardScript();
    const cachedScript = scriptDraftCacheRef.current.get(cardId);
    const preserveUnsavedScript = Boolean(
      cachedScript
      && dirtyScriptCardsRef.current.has(cardId)
      && (
        cachedScript.source !== savedScript.source
        || cachedScript.enabled !== savedScript.enabled
      ),
    );
    if (preserveUnsavedScript && cachedScript) {
      setScriptDraft(structuredClone(cachedScript));
    } else {
      scriptDraftCacheRef.current.set(cardId, structuredClone(savedScript));
      dirtyScriptCardsRef.current.delete(cardId);
      setScriptDraft(savedScript);
    }
    setReasoningEffort(localConfig.reasoning_effort || '');
    setPromptText(localConfig.prompt_template || '');
    const savedPersona = localConfig.personaTemplate;
    setPersonaSelection(localConfig.personaEnabled === false ? 'none' : localConfig.personaMode === 'custom'
      ? 'custom' : savedPersona && Object.hasOwn(personalityTemplates, savedPersona)
        ? savedPersona : 'default');
    setPersonaText(localConfig.personaText ?? '');
    setProfessionalJob(localConfig.professionalJob ?? '');
    setProfessionalIconSelection(resolveProfessionalIconSelection({
      id: cardId,
      runtime: localConfig.runtime,
      runtimeOptions: localConfig.runtime_options,
      professionalIcon: localConfig.professionalIcon,
      professionalIconEnabled: localConfig.professionalIconEnabled,
    }));
    setStellarColorOverride(localConfig.stellarColorOverride ?? '');
    setPromptParts(parsePromptTemplate(localConfig.prompt_template || ''));
    setPromptPartsTouched({});
    setToolsText(
      Array.isArray(localConfig.tools)
        ? localConfig.tools
            .filter((entry): entry is string => typeof entry === 'string')
            .join('\n')
        : '',
    );
    setSkillsText(
      Array.isArray(localConfig.skills)
        ? localConfig.skills.filter((entry): entry is string => typeof entry === 'string').join('\n')
        : '',
    );
    setToolsetsText(
      Array.isArray(localConfig.toolsets)
        ? localConfig.toolsets.filter((entry): entry is string => typeof entry === 'string').join('\n')
        : '',
    );
    setMcpConnectionIdsText(
      Array.isArray(localConfig.mcp_connection_ids)
        ? localConfig.mcp_connection_ids
            .filter((entry): entry is string => typeof entry === 'string')
            .join('\n')
        : '',
    );
  }, [isLocalConfigMode, localConfig]);

  useEffect(() => {
    const profile = localConfig?.runtime.kind === 'hermes'
      ? localConfig.runtime.profile.trim()
      : '';
    setHermesProfile(null);
    setHermesProfileError(null);
    setSkillEditor(null);
    if (!isLocalConfigMode || !profile) {
      setHermesProfileStatus('idle');
      return;
    }
    let active = true;
    setHermesProfileStatus('loading');
    void loadHermesProfile(profile).then((state) => {
      if (!active) return;
      setHermesProfile(state);
      setHermesProfileStatus('ready');
    }).catch((error) => {
      if (!active) return;
      setHermesProfileStatus('failed');
      setHermesProfileError(error instanceof Error ? error.message : 'Hermes profile unavailable.');
    });
    return () => { active = false; };
  }, [cardId, isLocalConfigMode, localConfig?.runtime]);

  const cardSkillName = localConfig?.runtime.kind === 'hermes'
    ? localConfig.runtime.profile.trim().toLowerCase()
    : '';
  const cardSkillInstalled = Boolean(
    cardSkillName
    && hermesProfile?.skills.some((skill) => skill.name === cardSkillName),
  );

  useEffect(() => {
    const profile = localConfig?.runtime.kind === 'hermes'
      ? localConfig.runtime.profile.trim()
      : '';
    if (activeTab !== 'Skills' || !profile || hermesProfileStatus !== 'ready') return;
    if (!cardSkillInstalled) {
      setSkillEditor({
        name: cardSkillName,
        content: buildBasicHermesCardSkill({
          profile,
          title: cardName,
          mode: localConfig?.runtime.mode || '',
        }),
        savedContent: '',
        exists: false,
        status: 'ready',
      });
      return;
    }
    let active = true;
    setSkillEditor({
      name: cardSkillName,
      content: '',
      savedContent: '',
      exists: true,
      status: 'loading',
    });
    void loadHermesSkill(profile, cardSkillName).then((result) => {
      if (!active) return;
      setSkillEditor({
        name: result.name,
        content: result.content,
        savedContent: result.content,
        exists: true,
        status: 'ready',
      });
    }).catch((error) => {
      if (!active) return;
      setSkillEditor({
        name: cardSkillName,
        content: '',
        savedContent: '',
        exists: true,
        status: 'failed',
        error: error instanceof Error ? error.message : 'Custom skill unavailable.',
      });
    });
    return () => { active = false; };
  }, [
    activeTab,
    cardId,
    cardName,
    cardSkillName,
    cardSkillInstalled,
    hermesProfileStatus,
    localConfig?.runtime,
  ]);

  const markDraftDirty = () => {
    draftDirtyRef.current = true;
    cardDraftRevisionRef.current += 1;
    setDraftRevision((revision) => revision + 1);
  };

  const updateScriptDraft = (next: SavedCardScript) => {
    const saved = localConfig?.runtime_options?.script || null;
    const changed = !saved
      ? Boolean(next.source.trim() || next.enabled)
      : next.source !== saved.source || next.enabled !== saved.enabled;
    const nextDraft = {
      ...next,
      version: changed ? Number(saved?.version || 0) + 1 : Number(saved?.version || next.version || 1),
      author: changed ? { kind: 'user', id: 'card-editor' } : (next.author || {}),
    };
    scriptDraftCacheRef.current.set(cardId, structuredClone(nextDraft));
    if (changed) dirtyScriptCardsRef.current.add(cardId);
    else dirtyScriptCardsRef.current.delete(cardId);
    setScriptDraft(nextDraft);
    markDraftDirty();
  };

  const buildCurrentLocalPayload = useCallback((): CardEditorConfig => {
    if (!localConfig) throw new Error('card_config_missing');
    const serializedPrompt = serializePromptFields(promptParts, promptText, promptPartsTouched);
    assertUniqueCanonicalPromptSections(serializedPrompt);
    const magneticCoordinator = localConfig.runtime.kind === 'hermes' && localConfig.runtime.mode === 'magentic_one';
    const editedConfig: CardEditorConfig = {
      runtime: localConfig.runtime,
      provider,
      access_mode: accessMode,
      model_key: modelKey || null,
      reasoning_effort: reasoningEffort || null,
      prompt_template: serializedPrompt,
      personaEnabled: personaSelection !== 'none',
      personaMode: personaSelection === 'custom' || (personaSelection === 'none' && localConfig.personaMode === 'custom')
        ? 'custom' : 'default',
      personaTemplate: Object.hasOwn(personalityTemplates, personaSelection) ? personaSelection : undefined,
      personaText,
      professionalJob: professionalJob.trim(),
      professionalIcon: professionalIconSelection ?? undefined,
      professionalIconEnabled: professionalIconSelection !== null,
      stellarColorOverride: stellarColorOverride || undefined,
      tools: parseListText(toolsText),
      skills: parseListText(skillsText),
      toolsets: magneticCoordinator ? ['card-tools'] : parseListText(toolsetsText),
      mcp_connection_ids: magneticCoordinator ? [] : parseListText(mcpConnectionIdsText),
    };
    const runtimeOptions: AgentCardRuntimeOptions = {
      ...(localConfig.runtime_options || {}),
      ...(
        runtimeKind === 'hermes' && runtimeMode === 'magentic_one'
          ? { subagentType: 'none' as const }
          : subagentTypeTouched
            ? { subagentType }
            : {}
      ),
      ...(providerModelId !== undefined ? { providerModelId } : {}),
      ...(
        runtimeKind === 'hermes'
        && runtimeMode === 'delegate'
        && (orchestratorTouched || localConfig.runtime_options?.orchestrator !== undefined)
          ? { orchestrator: orchestratorEnabled }
          : {}
      ),
      ...(subagentTouched ? { subagentModel } : {}),
      ...(
        localConfig.runtime_options?.script || scriptDraft.source.trim() || scriptDraft.enabled
          ? { script: scriptDraft }
          : {}
      ),
    };
    return {
      ...localConfig,
      ...editedConfig,
      runtime_options: Object.keys(runtimeOptions).length
        ? runtimeOptions
        : localConfig.runtime_options,
      // Card role is presentation metadata. Stable model instructions live only
      // in prompt_template, including the editable [ROLE] block.
      role: localConfig.role,
      output_contract: localConfig.output_contract,
    };
  }, [
    localConfig,
    runtimeKind,
    runtimeMode,
    provider,
    accessMode,
    modelKey,
    providerModelId,
    orchestratorEnabled,
    orchestratorTouched,
    subagentModel,
    subagentTouched,
    subagentType,
    subagentTypeTouched,
    scriptDraft,
    reasoningEffort,
    promptParts,
    promptPartsTouched,
    promptText,
    personaSelection,
    personaText,
    professionalJob,
    professionalIconSelection,
    stellarColorOverride,
    toolsText,
    skillsText,
    toolsetsText,
    mcpConnectionIdsText,
  ]);

  const runSaveConfig = useCallback(async () => {
    if (!draftDirtyRef.current) return;
    if (!isLocalConfigMode || !localConfig || !onSaveLocalConfig) throw new Error('card_config_missing');
    const revision = cardDraftRevisionRef.current;
    const payload = buildCurrentLocalPayload();
    const soul = compileCardSoul(cardNameDraft, payload.professionalJob, String(payload.prompt_template || ''), payload.output_contract,
      personaSelection === 'custom' ? personaText : personaSelection === 'none' ? undefined : selectedPersona?.text);
    // Keep a rejected model selection in the draft until Hermes accepts and reads it back.
    const switchingModel = payload.runtime.kind === 'hermes' && (
      payload.provider !== localConfig.provider || payload.access_mode !== localConfig.access_mode
      || payload.model_key !== localConfig.model_key
      || payload.runtime_options?.providerModelId !== localConfig.runtime_options?.providerModelId
      || payload.runtime_options?.subagentModel?.provider !== localConfig.runtime_options?.subagentModel?.provider
      || payload.runtime_options?.subagentModel?.accessMode !== localConfig.runtime_options?.subagentModel?.accessMode
      || payload.runtime_options?.subagentModel?.modelKey !== localConfig.runtime_options?.subagentModel?.modelKey
      || payload.runtime_options?.subagentModel?.providerModelId !== localConfig.runtime_options?.subagentModel?.providerModelId
    );
    if (switchingModel && !allowCodexAccount && (payload.access_mode === 'chatgpt-account'
      || payload.runtime_options?.subagentModel?.accessMode === 'chatgpt-account')) {
      throw new Error('This GPT connection is reserved for the authorized developer.');
    }
    if (switchingModel && payload.provider === 'openai') {
      const catalog = currentInventory?.models || [];
      if (payload.access_mode !== openaiMode || !catalog.some(m=>m.key===payload.model_key&&m.accessMode===openaiMode)) {
        throw new Error('OpenAI selection unavailable. Check the selected credential and choose a compatible model.');
      }
    }
    const childModel = payload.runtime_options?.subagentModel;
    const changesDelegation = payload.runtime_options?.subagentType !== localConfig.runtime_options?.subagentType;
    if ((switchingModel || changesDelegation) && childModel && (
      childModel.provider !== payload.provider || childModel.accessMode !== payload.access_mode
    )) {
      throw new Error('Select a subagent model from the Card provider.');
    }
    if (!switchingModel) await onSaveLocalConfig(payload);
    if (payload.runtime.kind === 'hermes') {
      const profileDescription = hermesProfileDescription(
        payload.runtime,
        cardName,
        String(payload.prompt_template || ''),
      );
      const profileModel = String(payload.runtime_options?.providerModelId || payload.model_key || '').trim() || undefined;
      const profileProvider = hermesProfileProvider(
        payload.provider,
        payload.access_mode,
      ) || undefined;
      const activeProfile = hermesProfile || await loadHermesProfile(
        payload.runtime.profile,
      ).catch(() => createHermesProfile({
        profile: payload.runtime.profile,
        description: profileDescription,
        soul,
        model: profileModel,
        provider: profileProvider,
      }));
      setHermesProfile(activeProfile);
      setHermesProfileStatus('ready');
      const selectedTools = parseListText(String((payload.tools || []).join('\n')));
      const savedSkills = parseListText(String((payload.skills || []).join('\n')));
      const selectedSkills = [
        ...savedSkills.filter((name) => name === payload.runtime.profile),
        ...savedSkills.filter((name) => name !== payload.runtime.profile),
      ];
      const cardScript = payload.runtime.mode === 'magentic_one' ? null : await loadCardScriptRuntime(projectId, deckId, cardId);
      const enabledMcpServers = new Set(parseListText(String(
        (payload.mcp_connection_ids || []).join('\n'),
      )));
      if (selectedTools.length || cardScript) enabledMcpServers.add('liquidaity');
      const orchestrator = payload.runtime.mode === 'main'
        || payload.runtime_options?.orchestrator === true;
      const taskMode = payload.runtime.mode === 'magentic_one'
        ? 'magnetic' as const
        : payload.runtime.profile === 'team'
          ? 'team' as const
          : '' as const;
      const savedSubagentModel = payload.runtime_options?.subagentModel;
      const profileSubagentModel = savedSubagentModel
        ? {
            provider: hermesProfileProvider(
              savedSubagentModel.provider as AgentCardRuntimeOptions['provider'],
              savedSubagentModel.accessMode,
            ),
            model: savedSubagentModel.providerModelId || savedSubagentModel.modelKey,
            // The Card exposes one effort control; its leaf inherits that choice.
            reasoningEffort: payload.reasoning_effort || '',
          }
        : null;
      const botModeRoster = payload.runtime.mode === 'magentic_one'
        ? outboundWiredConnections
          .filter((connection) => connection.edgeType === 'magentic_option')
          .map((connection) => connection.profile)
        : orchestrator
          ? outboundWiredConnections.map((connection) => connection.profile)
          : [];
      const enabledToolsets = new Set(
        parseListText(String((payload.toolsets || []).join('\n'))),
      );
      if (cardScript || taskMode) enabledToolsets.add('card-tools');
      else enabledToolsets.delete('card-tools');
      const state = await configureHermesProfile({
        profile: payload.runtime.profile,
        soul,
        description: profileDescription,
        model: profileModel,
        provider: profileProvider,
        reasoningEffort: payload.reasoning_effort || '',
        subagentType: payload.runtime.mode === 'magentic_one'
          ? undefined : payload.runtime_options?.subagentType,
        enabledSkills: selectedSkills,
        autoLoadSkills: selectedSkills,
        enabledToolsets: [...enabledToolsets],
        enabledMcpServers: [...enabledMcpServers],
        botModeRoster,
        applicationTools: selectedTools,
        cardScript,
        taskMode,
        subagentModel: profileSubagentModel,
      });
      setHermesProfile(state);
      setHermesProfileStatus('ready');
      setHermesProfileError(null);
      if (switchingModel) {
        try {
          await onSaveLocalConfig(payload);
        } catch (error) {
          throw new Error(`Hermes switched to ${profileProvider} / ${profileModel}, but the Card save failed. ${error instanceof Error ? error.message : ''}`);
        }
      }
    }
    if (cardDraftRevisionRef.current === revision) {
      draftDirtyRef.current = false;
    }
  }, [
    isLocalConfigMode,
    localConfig,
    onSaveLocalConfig,
    allowCodexAccount, openaiMode, currentInventory,
    buildCurrentLocalPayload,
    hermesProfile,
    outboundWiredConnections,
    cardName,
    cardNameDraft,
    personaSelection, personaText, selectedPersona,
    projectId,
    deckId,
    cardId,
  ]);

  const changeSavedToolset = async (name: string, enabled: boolean) => {
    if (!localConfig || localConfig.runtime.kind !== 'hermes' || hermesProfileBusy) return;
    const magneticCoordinator = localConfig.runtime.mode === 'magentic_one';
    const current = parseListText(toolsetsText);
    const next = magneticCoordinator ? ['card-tools'] : enabled
      ? [...new Set([...current, name])]
      : current.filter((entry) => entry !== name);
    setHermesProfileBusy(true);
    setHermesProfileError(null);
    try {
      const state = await configureHermesProfile({
        profile: localConfig.runtime.profile,
        enabledToolsets: next,
        ...(magneticCoordinator ? { cardScript: null } : {}),
      });
      setHermesProfile(state);
      setToolsetsText(next.join('\n'));
      markDraftDirty();
    } catch (error) {
      setHermesProfileError(error instanceof Error ? error.message : 'Hermes profile update failed.');
    } finally {
      setHermesProfileBusy(false);
    }
  };

  const saveCardSkill = async () => {
    if (
      !localConfig
      || localConfig.runtime.kind !== 'hermes'
      || !skillEditor
      || skillEditor.status === 'saving'
      || hermesProfileBusy
    ) return;
    const profile = localConfig.runtime.profile;
    const { content, exists: existed } = skillEditor;
    let writeCompleted = false;
    setHermesProfileBusy(true);
    setHermesProfileError(null);
    setSkillEditor((current) => current
      ? { ...current, status: 'saving', error: undefined }
      : current);
    try {
      if (existed) await saveHermesSkill(profile, cardSkillName, content);
      else await createHermesSkill(profile, cardSkillName, content);
      writeCompleted = true;
      setSkillEditor((current) => current
        ? { ...current, exists: true, savedContent: content }
        : current);
      const savedSkills = parseListText(skillsText);
      const selectedSkills = [
        ...savedSkills.filter((name) => name === cardSkillName),
        ...savedSkills.filter((name) => name !== cardSkillName),
      ];
      const state = await configureHermesProfile({
        profile,
        enabledSkills: selectedSkills,
        autoLoadSkills: selectedSkills,
      });
      setHermesProfile(state);
      setSkillEditor((current) => current
        ? { ...current, exists: true, savedContent: content, status: 'ready', error: undefined }
        : current);
      markDraftDirty();
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Custom skill save failed.';
      setHermesProfileError(message);
      setSkillEditor((current) => current
        ? {
            ...current,
            exists: current.exists || writeCompleted,
            savedContent: writeCompleted ? content : current.savedContent,
            status: 'ready',
            error: message,
          }
        : current);
    } finally {
      setHermesProfileBusy(false);
    }
  };

  const saveCurrentDraft = useCallback(async (): Promise<void> => {
    await runSaveConfig();
  }, [runSaveConfig]);

  const saveLatestDraftRef = useRef(saveCurrentDraft);
  useLayoutEffect(() => {
    saveLatestDraftRef.current = saveCurrentDraft;
  }, [saveCurrentDraft]);

  const saveOnCardLeave = useCallback((): Promise<boolean> => {
    // The canvas clears one selection and sets the other in the same click.
    // Both callers must await the same save, including any newer edits.
    if (cardSaveInFlightRef.current) return cardSaveInFlightRef.current;
    if (!draftDirtyRef.current) return Promise.resolve(true);
    const save = Promise.resolve().then(async () => {
      setSaveCardErrorMessage(null);
      try {
        while (draftDirtyRef.current) {
          await saveLatestDraftRef.current();
        }
        return true;
      } catch (error) {
        setSaveCardErrorMessage(error instanceof Error ? error.message : 'Could not save Card.');
        return false;
      } finally {
        cardSaveInFlightRef.current = null;
      }
    });
    cardSaveInFlightRef.current = save;
    return save;
  }, []);

  useEffect(() => {
    if (!draftDirtyRef.current) return;
    const timer = window.setTimeout(() => { void saveOnCardLeave(); }, 350);
    return () => window.clearTimeout(timer);
  }, [draftRevision, saveOnCardLeave]);

  useEffect(() => {
    if (!onRegisterLeaveGuard) return;
    onRegisterLeaveGuard(saveOnCardLeave);
    return () => onRegisterLeaveGuard(null);
  }, [onRegisterLeaveGuard, saveOnCardLeave]);

  const modelProviders: ModelProvider[] = [
    { label: 'OpenRouter', provider: 'openrouter', accessMode: 'openrouter-api', models: modelsByProvider.openrouter ?? [] },
    { label: 'Nous Research', provider: 'nous', accessMode: 'nous-portal', models: modelsByProvider.nous ?? [] },
    { label: 'OpenAI', provider: 'openai', accessMode: gptAccessMode,
      models: (currentInventory?.models ?? []).filter(model => model.accessMode === gptAccessMode) },
  ];
  const cardModelSelection = { provider, accessMode, key: modelKey, providerModelId };
  const subagentModelSelection = { ...subagentModel, key: subagentModel.modelKey };
  const editingSubagent = runtimeKind === 'hermes' && runtimeMode !== 'magentic_one'
    && (subagentType !== 'none' || Boolean(localConfig?.runtime_options?.subagentModel) || subagentTouched);
  const browsingDraft = modelSelectionDraft?.scope === optionsScope ? modelSelectionDraft : null;
  const activeProvider = modelProviders.find(option => option.provider === browsingDraft?.provider)
    ?? modelProviders.find(option => option.provider === cardModelSelection.provider);
  const scopedDraft = browsingDraft?.accessMode === activeProvider?.accessMode ? browsingDraft : null;
  const describeDraft = (model: ModelChoice | undefined, saved: ModelSelection): ModelSelection => model ?? saved;
  const chooseScopedModel = (which: 'cardModel' | 'subagentModel', choice: ModelChoice) => {
    const next: ModelSelectionDraft = {
      ...scopedDraft,
      scope: optionsScope,
      provider: choice.provider,
      accessMode: choice.accessMode,
      [which]: choice,
    };
    const cardNeedsChoice = !modelKey || !matchesProvider(cardModelSelection, activeProvider);
    const subagentNeedsChoice = editingSubagent && !matchesProvider(subagentModelSelection, activeProvider);
    if ((cardNeedsChoice && !next.cardModel) || (subagentNeedsChoice && !next.subagentModel)) {
      setModelSelectionDraft(next);
      return;
    }
    if (next.cardModel) {
      setProvider(next.cardModel.provider);
      setAccessMode(next.cardModel.accessMode);
      setModel({ key: next.cardModel.key, providerModelId: next.cardModel.providerModelId });
    }
    if (next.subagentModel) {
      setSubagentTouched(true);
      setSubagentModel({
        ...subagentModel,
        provider: next.subagentModel.provider,
        accessMode: next.subagentModel.accessMode,
        modelKey: next.subagentModel.key,
        providerModelId: next.subagentModel.providerModelId,
      });
    }
    setModelSelectionDraft(null);
    markDraftDirty();
  };
  const modelProviderStatus = (option: ModelProvider) => {
    const slug = hermesProfileProvider(option.provider, option.accessMode);
    if (option.provider === 'openai') {
      if (openaiMode === 'unavailable') return 'OpenAI requires an application API key on this installation.';
      if (!accountProfile || currentInventory?.status === 'failed') return 'OpenAI model inventory unavailable.';
      if (!currentInventory) return 'Loading OpenAI models…';
      if (currentInventory.keyError) return currentInventory.keyError;
      if (!currentInventory.connectedProviders[slug]) return openaiMode === 'chatgpt-account'
        ? 'Sign in with ChatGPT in Hermes to use My Account.' : 'The configured API key is unavailable to Hermes. Restart the local Webapp.';
      if (!option.models.length) return 'Hermes returned no compatible OpenAI models.';
      if (cardModelSelection.provider==='openai' && cardModelSelection.accessMode!==openaiMode)
        return 'Authentication changed. Confirm a compatible model to update this Card.';
      if (cardModelSelection.provider==='openai' && modelKey && !option.models.some(m=>m.key===modelKey))
        return 'Saved model unavailable. Choose a compatible OpenAI model.';
    }
    if (currentInventory?.connectedProviders[slug] === false) {
      return `Connect ${option.label} in Hermes before using its models.`;
    }
    if (!option.models.length) return `${option.label} models unavailable.`;
    if (catalogStatus[slug] && catalogStatus[slug] !== 'live') {
      return `${option.label} is showing its last available catalog.`;
    }
    return null;
  };

  const editorField = (name: string) => cardEditorFields.find((field) => field.name === name);
  const subagentTypeField = editorField('subagentType');
  const modelKeyField = editorField('modelKey');
  const reasoningEffortField = editorField('reasoningEffort');
  const reasoningLevels = currentInventory?.capabilities[hermesProfileProvider(provider, accessMode)]
    ?.[providerModelId || modelKey]?.reasoning_efforts;
  const reasoningOptions = (reasoningEffortField?.options || []).filter(option =>
    !reasoningLevels?.length || reasoningLevels.includes(option.value),
  );
  const runtimeDictionaryReady = Boolean(
    runtimeOptionsStatus === 'ready'
    && subagentTypeField?.control === 'select'
    && modelKeyField
    && reasoningEffortField,
  );
  const savedToolNames = parseListText(toolsText);
  const selectedToolRows = buildInputDictionarySelectedRows(
    toolDictionaryPage.selectedKnownReferences,
    toolDictionaryPage.unresolvedSelectedIds,
  );
  const availableToolRows = showSelectedToolsOnly
    ? []
    : toolDictionaryPage.references.filter(
        (reference) => !savedToolNames.includes(reference.canonicalId),
      );
  const toggleTool = (name: string, checked: boolean) => {
    const next = checked
      ? savedToolNames.includes(name) ? savedToolNames : [...savedToolNames, name]
      : savedToolNames.filter((savedName) => savedName !== name);
    setToolsText(next.join('\n'));
    markDraftDirty();
  };

  useEffect(() => {
    if (!isLocalConfigMode || !localConfig) return;
    const controller = new AbortController();
    setToolDictionaryBusy(true);
    setToolOptionsError(false);
    const timer = window.setTimeout(() => {
      void (async () => {
        setToolDictionaryBusy(true);
        try {
          const params = new URLSearchParams({
            projectId,
            deckId,
            cardId,
            query: toolDictionaryQuery,
            offset: '0',
            limit: '200',
          });
          if (savedToolNames.length) params.set('selectedIds', savedToolNames.join(','));
          const response = await applicationFetch(`/api/idd/tools?${params}`, {
            signal: controller.signal,
          });
          const payload = await response.json();
          if (!response.ok || !payload?.ok || !Array.isArray(payload.references)) {
            throw new Error('Tool options unavailable');
          }
          setToolDictionaryPage({
            references: payload.references,
            selectedKnownReferences: Array.isArray(payload.selectedKnownReferences) ? payload.selectedKnownReferences : [],
            unresolvedSelectedIds: Array.isArray(payload.unresolvedSelectedIds) ? payload.unresolvedSelectedIds : [],
            namespaces: Array.isArray(payload.namespaces) ? payload.namespaces : [],
            total: Number.isFinite(payload.total) ? payload.total : 0,
            offset: 0,
            limit: Number.isFinite(payload.limit) ? payload.limit : 100,
            hasMore: payload.hasMore === true,
          });
        } catch (error) {
          if (!controller.signal.aborted) {
            setToolOptionsError(true);
            setToolDictionaryPage((current) => ({
              ...current,
              references: [],
              selectedKnownReferences: [],
              unresolvedSelectedIds: savedToolNames,
              total: 0,
              offset: 0,
              hasMore: false,
            }));
          }
        } finally {
          if (!controller.signal.aborted) setToolDictionaryBusy(false);
        }
      })();
    }, 150);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [
    isLocalConfigMode,
    localConfig,
    projectId,
    deckId,
    cardId,
    savedToolNames.join('\u0000'),
    toolDictionaryQuery,
  ]);

  const renderSectionBody = (sectionTab: string) => {
    if (sectionTab === 'Prompt') {
      const additionalPromptFields = promptFieldRanges(stripRetiredConnectedAgentSections(promptText)).filter((block) => (
        !['role', 'goal', 'constraints', 'ioSchema', 'outputExpectations'].includes(block.key)
        && (block.start !== block.end || promptPartsTouched[block.key] || block.key === 'orchestratorSkill')
      ));
      if (!additionalPromptFields.some(block => block.key === 'orchestratorSkill')) {
        additionalPromptFields.push({ key: 'orchestratorSkill', label: 'ORCHESTRATOR SKILL', start: 0, end: 0 });
      }
      const orchestratorOn = runtimeKind === 'hermes'
        && runtimeMode !== 'magentic_one'
        && (runtimeMode === 'main' || orchestratorEnabled);
      return (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {onWorkspaceEnabledChange && workspaceEnabled !== undefined && (
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#E0DED5', fontSize: 12 }}>
              <input type="checkbox" checked={workspaceEnabled}
                onChange={event => onWorkspaceEnabledChange(event.target.checked)} />
              Show workspace
            </label>
          )}
          {runtimeKind === 'hermes' && runtimeMode !== 'magentic_one' ? (
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#E0DED5', fontSize: 12 }}>
              <input
                type="checkbox"
                aria-label="Orchestrator"
                checked={orchestratorOn}
                disabled={runtimeMode === 'main'}
                onChange={(event) => {
                  setOrchestratorEnabled(event.target.checked);
                  setOrchestratorTouched(true);
                  markDraftDirty();
                }}
              />
              Orchestrator
            </label>
          ) : null}

          {orchestratorOn && outboundWiredConnections.length > 0 ? (
            <div style={{ display: 'grid', gap: 7, color: '#E0DED5', fontSize: 12 }}>
              <span style={{ fontWeight: 700 }}>All connected agents</span>
              <span style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {outboundWiredConnections.map((connection) => (
                  <button
                    type="button"
                    key={`${connection.direction}:${connection.cardId}`}
                    onClick={() => setSelectedConnectedCardId(connection.cardId)}
                    style={{
                      padding: '3px 7px',
                      borderRadius: 999,
                      border: connection.cardId === selectedConnectedCardId
                        ? '1px solid rgba(111,224,214,.62)'
                        : '1px solid rgba(242,166,74,.28)',
                      background: connection.cardId === selectedConnectedCardId
                        ? 'rgba(111,224,214,.14)'
                        : 'rgba(242,166,74,.08)',
                      color: '#F0D2A9',
                      fontSize: 10,
                      cursor: 'pointer',
                    }}
                  >
                    {connection.title}
                  </button>
                ))}
              </span>
              {selectedConnectedCard ? (
                <section
                  aria-label={`${selectedConnectedCard.title} introduction`}
                  style={{
                    display: 'grid',
                    gap: 8,
                    padding: 12,
                    borderRadius: 10,
                    border: '1px solid rgba(111,224,214,.28)',
                    background: 'rgba(20,24,28,.52)',
                  }}
                >
                  <strong style={{ color: '#6FE0D6' }}>@{selectedConnectedCard.title}</strong>
                  <div style={{ color: '#D6DFE2', whiteSpace: 'pre-wrap', lineHeight: 1.5 }}>
                    {selectedConnectedIntroduction || 'This Card does not yet have a saved orchestrator introduction.'}
                  </div>
                </section>
              ) : null}
            </div>
          ) : null}

          {onChangeCardName ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div>
                <label style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>
                  Name
                </label>
                <input
                  type="text"
                  value={cardNameDraft}
                  onChange={(event) => {
                    const nextValue = event.target.value;
                    setCardNameDraft(nextValue);
                    onChangeCardName(nextValue);
                    markDraftDirty();
                  }}
                  placeholder="Enter agent name"
                  style={{
                    width: '100%',
                    padding: 8,
                    background: 'rgba(20,24,28,0.52)',
                    color: '#FFF',
                    border: '1px solid #3A3A3A',
                    borderRadius: 8,
                  }}
                />
              </div>
            </div>
          ) : null}
          <label style={{ display: 'grid', gap: 6, color: '#E0DED5', fontSize: 12 }}>
            Job title (Card tagline)
            <input aria-label="Job title" value={professionalJob} maxLength={120} onChange={event => {
              setProfessionalJob(event.target.value); markDraftDirty();
            }} style={{ width: '100%', padding: 8, background: 'rgba(20,24,28,.52)', color: '#fff', border: '1px solid #3A3A3A', borderRadius: 8 }} />
          </label>
          <label>Job preset
            <select aria-label="Job preset" value={PROFESSIONAL_JOBS.some(job => job.title === professionalJob) ? professionalJob : ''}
              onChange={event => {
                const preset = PROFESSIONAL_JOBS.find(job => job.title === event.target.value);
                if (!preset) return;
                setProfessionalJob(preset.title);
                if (!(promptParts.role || localConfig?.role || '').trim()) {
                  setPromptParts(current => ({ ...current, role: preset.brief }));
                  setPromptPartsTouched(current => ({ ...current, role: true }));
                }
                markDraftDirty();
              }}>
              <option value="">Choose a preset</option>
              {PROFESSIONAL_JOBS.map(job => <option key={job.title}>{job.title}</option>)}
            </select>
          </label>
          <div role="group" aria-label="Agent icon" style={{ display: 'grid', gap: 6, color: '#E0DED5', fontSize: 12 }}>
            <span>Agent icon</span>
            <ProfessionalIconSelector
              value={professionalIconSelection}
              onChange={(next) => {
                setProfessionalIconSelection(next);
                markDraftDirty();
              }}
            />
          </div>
          <div>
            <label style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>
              Job
            </label>
            <textarea
              aria-label="Job"
              value={promptPartsTouched.role ? promptParts.role : promptParts.role || localConfig?.role || ''}
              onChange={(event) => {
                setPromptParts((current) => ({ ...current, role: event.target.value }));
                setPromptPartsTouched((current) => ({ ...current, role: true }));
                markDraftDirty();
              }}
              rows={5}
              style={{
                width: '100%',
                padding: 10,
                background: 'rgba(20,24,28,0.52)',
                color: '#FFF',
                border: '1px solid #3A3A3A',
                borderRadius: 8,
                fontFamily: 'monospace',
                fontSize: 13,
                resize: 'vertical',
              }}
            />
          </div>

          <fieldset>
            <legend>Persona</legend>
            <select aria-label="Persona" value={personaSelection} onChange={event => {
              setPersonaSelection(event.target.value); markDraftDirty();
            }}>
              <option value="default">Default</option>
              {Object.keys(personalityTemplates).map(type => <option key={type} value={type}>{type}</option>)}
              <option value="custom">Custom</option>
              <option value="none">None</option>
            </select>
            {personaSelection === 'custom' && <label>Custom Persona <textarea value={personaText} maxLength={8000} rows={3}
              onChange={event => { setPersonaText(event.target.value); markDraftDirty(); }} /></label>}
            {selectedPersona && <details><summary>Read complete Persona</summary>
              <div style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{selectedPersona.text}</div>
            </details>}
          </fieldset>
          <fieldset>
            <legend>Agent color</legend>
            <label><input type="checkbox" checked={Boolean(stellarColorOverride)} onChange={event => {
              setStellarColorOverride(event.target.checked ? '#9dbfff' : ''); markDraftDirty();
            }} /> Override agent color</label>
            {stellarColorOverride && <input type="color" aria-label="Agent color" value={stellarColorOverride}
              onChange={event => { setStellarColorOverride(event.target.value); markDraftDirty(); }} />}
          </fieldset>

          <details>
          <summary>Essential instructions and advanced contracts</summary>
          <div style={{ display: 'grid', gap: 12, marginTop: 10 }}>
          {localConfig?.output_contract != null && <section aria-label="Saved output contract">
            <strong>Saved output contract</strong>
            <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{typeof localConfig.output_contract === 'string'
              ? localConfig.output_contract : JSON.stringify(localConfig.output_contract, null, 2)}</pre>
          </section>}
          <div>
            <label style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>
              Goal
            </label>
            <textarea
              aria-label="Goal"
              value={promptParts.goal}
              onChange={(event) => {
                setPromptParts((current) => ({ ...current, goal: event.target.value }));
                setPromptPartsTouched((current) => ({ ...current, goal: true }));
                markDraftDirty();
              }}
              rows={5}
              style={{
                width: '100%',
                padding: 10,
                background: 'rgba(20,24,28,0.52)',
                color: '#FFF',
                border: '1px solid #3A3A3A',
                borderRadius: 8,
                fontFamily: 'monospace',
                fontSize: 13,
                resize: 'vertical',
              }}
            />
          </div>

          <div>
            <label style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>
              Constraints
            </label>
            <textarea
              aria-label="Constraints"
              value={promptParts.constraints}
              onChange={(event) => {
                setPromptParts((current) => ({ ...current, constraints: event.target.value }));
                setPromptPartsTouched((current) => ({ ...current, constraints: true }));
                markDraftDirty();
              }}
              rows={5}
              style={{
                width: '100%',
                padding: 10,
                background: 'rgba(20,24,28,0.52)',
                color: '#FFF',
                border: '1px solid #3A3A3A',
                borderRadius: 8,
                fontFamily: 'monospace',
                fontSize: 13,
                resize: 'vertical',
              }}
            />
          </div>

          <div>
            <label style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>
              Input schema
            </label>
            <textarea
              aria-label="Input schema"
              value={promptParts.ioSchema}
              onChange={(event) => {
                setPromptParts((current) => ({ ...current, ioSchema: event.target.value }));
                setPromptPartsTouched((current) => ({ ...current, ioSchema: true }));
                markDraftDirty();
              }}
              rows={5}
              style={{
                width: '100%',
                padding: 10,
                background: 'rgba(20,24,28,0.52)',
                color: '#FFF',
                border: '1px solid #3A3A3A',
                borderRadius: 8,
                fontFamily: 'monospace',
                fontSize: 13,
                resize: 'vertical',
              }}
            />
          </div>

          <div>
            <label style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>
              Output expectations
            </label>
            <textarea
              aria-label="Output expectations"
              value={promptParts.outputExpectations}
              onChange={(event) => {
                setPromptParts((current) => ({ ...current, outputExpectations: event.target.value }));
                setPromptPartsTouched((current) => ({ ...current, outputExpectations: true }));
                markDraftDirty();
              }}
              rows={5}
              style={{
                width: '100%',
                padding: 10,
                background: 'rgba(20,24,28,0.52)',
                color: '#FFF',
                border: '1px solid #3A3A3A',
                borderRadius: 8,
                fontFamily: 'monospace',
                fontSize: 13,
                resize: 'vertical',
              }}
            />
          </div>

          {additionalPromptFields.map((block) => (
            <label key={block.key} style={{ display: 'grid', gap: 6, color: '#E0DED5', fontSize: 12 }}>
              {block.key === 'memoryPolicy' ? 'Memory policy' : block.label}
              <textarea
                aria-label={block.key === 'memoryPolicy' ? 'Memory policy' : block.label}
                value={promptParts[block.key] ?? ''}
                onChange={(event) => {
                  const value = event.target.value;
                  setPromptParts((current) => ({ ...current, [block.key]: value }));
                  setPromptPartsTouched((current) => ({ ...current, [block.key]: true }));
                  markDraftDirty();
                }}
                rows={5}
                style={{ width: '100%', padding: 10, background: 'rgba(20,24,28,0.52)', color: '#FFF',
                  border: '1px solid #3A3A3A', borderRadius: 8, fontFamily: 'monospace',
                  fontSize: 13, resize: 'vertical' }}
              />
            </label>
          ))}
          </div>
          </details>
        </div>
      );
    }
    if (sectionTab === 'Script' && localConfig) {
      return (
        <CardScriptEditor
          cardId={cardId}
          projectId={projectId}
          deckId={deckId}
          runtimeKind={localConfig.runtime.kind}
          script={scriptDraft}
          selectedTools={savedToolNames}
          onChange={updateScriptDraft}
        />
      );
    }
    if (sectionTab === 'Skills') {
      const selectedSkills = new Set(parseListText(skillsText));
      const selectSkill = (name: string, checked: boolean) => {
        const next = new Set(selectedSkills);
        if (checked) next.add(name);
        else next.delete(name);
        setSkillsText([...next].join('\n'));
        markDraftDirty();
      };
      const librarySkills = (hermesProfile?.skills || [])
        .filter((skill) => skill.name !== cardSkillName)
        .sort((left, right) => left.name.localeCompare(right.name));
      return (
        <section data-testid="agent-manager-skills" style={{ display: 'grid', gap: 12 }}>
          <strong>Skills</strong>
          <div style={{ color: '#91A9B8', fontSize: 11 }}>
            Edit this Card&apos;s own skill and optionally include any discovered Hermes library skills.
            PromptBlocks remain in SOUL.md; storage paths are managed by Hermes.
          </div>
          {hermesProfileStatus === 'loading' ? <div role="status">Loading skills…</div> : null}
          {hermesProfileStatus === 'failed' ? <div role="alert">{hermesProfileError}</div> : null}
          {hermesProfileError && hermesProfileStatus !== 'failed' ? <div role="alert">{hermesProfileError}</div> : null}
          {skillEditor ? (
            <section style={{ display: 'grid', gap: 8 }} aria-label="Skill editor">
              <strong>{skillEditor.exists ? 'Edit' : 'Create'} {skillEditor.name}</strong>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <input type="checkbox" aria-label="Use custom skill"
                  checked={selectedSkills.has(cardSkillName)}
                  onChange={(event) => selectSkill(cardSkillName, event.target.checked)} />
                <span>Use custom skill</span>
              </label>
              {skillEditor.status === 'loading' ? <div role="status">Loading skill…</div> : null}
              {skillEditor.error ? <div role="alert">{skillEditor.error}</div> : null}
              {skillEditor.status === 'ready' || skillEditor.status === 'saving' ? <>
                <textarea aria-label="Skill content" rows={16} value={skillEditor.content}
                  disabled={skillEditor.status === 'saving'}
                  onChange={(event) => setSkillEditor((current) => current
                    ? { ...current, content: event.target.value }
                    : current)} />
                <div style={{ display: 'flex', gap: 8 }}>
                  <button type="button"
                    disabled={skillEditor.status === 'saving'
                      || (skillEditor.exists && skillEditor.content === skillEditor.savedContent)}
                    onClick={() => void saveCardSkill()}>Save Skill</button>
                </div>
              </> : null}
            </section>
          ) : null}
          {hermesProfileStatus === 'ready' ? (
            <fieldset aria-label="Hermes skill library" style={{ display: 'grid', gap: 6 }}>
              <legend style={{ color: '#E0DED5', fontSize: 12 }}>Optional Hermes library skills</legend>
              {librarySkills.map((skill) => (
                <label key={skill.name} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input type="checkbox" checked={selectedSkills.has(skill.name)}
                    onChange={(event) => selectSkill(skill.name, event.target.checked)} />
                  <span>{skill.name}</span>
                </label>
              ))}
              {!librarySkills.length ? (
                <span style={{ color: '#91A9B8', fontSize: 11 }}>No optional Hermes skills are available.</span>
              ) : null}
            </fieldset>
          ) : null}
        </section>
      );
    }

    if (sectionTab === 'Runtime') {
      return (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {!runtimeDictionaryReady ? (
            <div role={runtimeOptionsStatus === 'loading' ? 'status' : 'alert'} style={{ color: '#E0DED5', fontSize: 12 }}>
              {runtimeOptionsStatus === 'loading'
                ? 'Loading runtime options… Saved values are unchanged.'
                : 'Runtime options unavailable. Saved values are unchanged.'}
            </div>
          ) : null}
          <ProviderModelPicker
            key={optionsScope}
            providers={modelProviders}
            activeProvider={activeProvider}
            saved={describeDraft(scopedDraft?.cardModel, cardModelSelection)}
            ready={runtimeDictionaryReady}
            providerStatus={modelProviderStatus}
            onBrowse={option => setModelSelectionDraft({
              scope: optionsScope, provider: option.provider, accessMode: option.accessMode,
            })}
            onSelect={selected => chooseScopedModel('cardModel', selected)}
          />
          {scopedDraft && editingSubagent && !matchesProvider(subagentModelSelection, activeProvider) && (
            <div role="status" style={{ color: '#80969F', fontSize: 11 }}>
              Choose the Card and subagent models to save this provider change.
            </div>
          )}
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 12 }}>
                {localConfig?.runtime.profile === 'builder' ? <>
                  <div style={{ fontSize: 12 }}>Project folder access requires an isolated Builder workspace.</div>
                  <HermesMediaModel toolset="image_gen" profile="builder" enabled={parseListText(toolsetsText).includes('image_gen')} />
                  <HermesMediaModel toolset="video_gen" profile="builder" enabled={parseListText(toolsetsText).includes('video_gen')} />
                </> : null}
                {runtimeKind === 'hermes'
                && runtimeMode !== 'magentic_one'
                && subagentTypeField?.control === 'select' ? (
                  <div>
                    <label style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>
                      {subagentTypeField.label}
                    </label>
                    <select
                      aria-label={subagentTypeField.label}
                      disabled={!runtimeDictionaryReady}
                      value={subagentType}
                      onChange={(event) => {
                        const value = event.target.value;
                        if (value !== 'none' && value !== 'leaf' && value !== 'recursive') return;
                        setSubagentType(value);
                        setSubagentTypeTouched(true);
                        markDraftDirty();
                      }}
                    >
                      {(subagentTypeField.options || [])
                        .filter((option) => (
                          option.value === 'none'
                          || option.value === 'leaf'
                          || option.value === 'recursive'
                        ))
                        .map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.value === 'none'
                              ? 'None'
                              : option.value === 'leaf'
                                ? 'Leaf'
                                : 'Recursive'}
                          </option>
                        ))}
                    </select>
                  </div>
                ) : null}

            <div>
              <label style={{ display: 'block', marginBottom: 6, color: '#E0DED5', fontSize: 12 }}>
                Reasoning effort
              </label>
              <select
                aria-label="Reasoning effort"
                disabled={!runtimeDictionaryReady || !matchesProvider(cardModelSelection, activeProvider)}
                value={reasoningEffort}
                onChange={(event) => {
                  setReasoningEffort(
                    event.target.value as 'low' | 'medium' | 'high' | 'xhigh' | 'max' | 'ultra' | '',
                  );
                  markDraftDirty();
                }}
                style={{
                  width: '100%',
                  padding: 8,
                  background: 'rgba(20,24,28,0.52)',
                  color: '#FFF',
                  border: '1px solid #3A3A3A',
                  borderRadius: 8,
                }}
              >
                <option value="">Model default</option>
                {reasoningEffort && !reasoningOptions.some(option => option.value === reasoningEffort) ? (
                  <option value={reasoningEffort}>{reasoningEffort} (saved)</option>
                ) : null}
                {reasoningOptions.map(option => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
            </div>
          </div>
        </div>
      );
    }

    if (sectionTab === 'Tools') {
      const savedToolsets = parseListText(toolsetsText);
      const visibleToolsets = hermesProfile?.toolsets || savedToolsets.map((name) => ({
        name, enabled: true,
      }));
      return (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <section aria-label="Hermes tools" style={{ display: 'grid', gap: 8 }}>
            <strong>Hermes toolsets</strong>
            {hermesProfileStatus === 'loading' ? <div role="status">Loading Hermes toolsets…</div> : null}
            {visibleToolsets.length ? visibleToolsets.map((toolset) => (
              <label key={toolset.name} title={toolset.description}>
                <input type="checkbox" checked={toolset.enabled} disabled={hermesProfileBusy}
                  aria-label={`Enable Hermes ${toolset.name}`}
                  onChange={(event) => void changeSavedToolset(toolset.name, event.target.checked)} />
                {' '}{toolset.label || toolset.name}
                {toolset.toolCount ? ` · ${toolset.toolCount}` : ''}
              </label>
            )) : hermesProfileStatus === 'ready' ? <div>No Hermes toolsets.</div> : null}
            {hermesProfileError ? <div role="alert">{hermesProfileError}</div> : null}
          </section>
          <div style={{ color: '#E0DED5', fontSize: 12, fontWeight: 600 }}>
            Application capabilities
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: 8 }}>
            <input
              value={toolDictionaryQuery}
              onChange={(event) => setToolDictionaryQuery(event.target.value)}
              placeholder="Search ID, name, namespace, or description"
              aria-label="Search tools"
            />
            <label style={{ display: 'flex', alignItems: 'center', gap: 5, color: '#91A9B8', fontSize: 11 }}>
              <input
                type="checkbox"
                checked={showSelectedToolsOnly}
                onChange={(event) => setShowSelectedToolsOnly(event.target.checked)}
              />
              Selected only
            </label>
          </div>
          {toolDictionaryBusy ? (
            <div style={{ color: '#80969F', fontSize: 11 }}>Loading selected tools…</div>
          ) : null}
          {toolOptionsError ? (
            <div role="alert" style={{ color: '#FFA2A2', fontSize: 11 }}>
              Tool options unavailable. Saved selections are unchanged.
            </div>
          ) : null}
          {selectedToolRows.length ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <div style={{ color: '#E0DED5', fontSize: 12, fontWeight: 600 }}>
                Selected · {selectedToolRows.length}
              </div>
              {selectedToolRows.map((tool) => (
                <label
                  key={tool.name}
                  style={{
                    display: 'grid',
                    gridTemplateColumns: '18px 1fr',
                    gap: 8,
                    alignItems: 'start',
                    padding: '7px 8px',
                    border: '1px solid #3A4A4F',
                    borderRadius: 6,
                    cursor: 'pointer',
                  }}
                >
                  <input
                    type="checkbox"
                    checked={savedToolNames.includes(tool.name)}
                    onChange={(event) => {
                      if (!event.target.checked || tool.availability === 'available') {
                        toggleTool(tool.name, event.target.checked);
                      }
                    }}
                    aria-label={`Include ${tool.name}`}
                  />
                  <span>
                    <code style={{ display: 'block', color: '#D5E4E8', fontSize: 11 }}>
                      {tool.name}
                    </code>
                    <span style={{ display: 'block', color: '#80969F', fontSize: 10 }}>
                      {tool.availability === 'stale' ? ' · Unavailable in current catalog' : ''}
                      {tool.availability === 'disabled' ? ' · Currently unavailable' : ''}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          ) : null}
          {availableToolRows.length ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <div style={{ color: '#E0DED5', fontSize: 12, fontWeight: 600 }}>
                Available
              </div>
              {availableToolRows.map((tool) => (
                <label
                  key={tool.canonicalId}
                  style={{
                    display: 'grid',
                    gridTemplateColumns: '18px 1fr',
                    gap: 8,
                    alignItems: 'start',
                    padding: '7px 8px',
                    border: '1px solid #3A4A4F',
                    borderRadius: 6,
                    cursor: tool.available && tool.grantEligible ? 'pointer' : 'default',
                  }}
                >
                  <input
                    type="checkbox"
                    checked={false}
                    disabled={!tool.available || !tool.grantEligible}
                    onChange={(event) => toggleTool(tool.canonicalId, event.target.checked)}
                    aria-label={`Include ${tool.canonicalId}`}
                  />
                  <span>
                    <span title={tool.shortDescription} style={{ display: 'block', color: '#D5E4E8', fontSize: 11 }}>
                      {tool.displayName || tool.canonicalId}
                    </span>
                    <code style={{ display: 'block', color: '#80969F', fontSize: 10 }}>
                      {tool.canonicalId}
                    </code>
                    {!tool.available ? (
                      <span style={{ display: 'block', color: '#80969F', fontSize: 10 }}>
                        Currently unavailable
                      </span>
                    ) : !tool.grantEligible ? (
                      <span style={{ display: 'block', color: '#80969F', fontSize: 10 }}>
                        Not grant eligible
                      </span>
                    ) : null}
                  </span>
                </label>
              ))}
            </div>
          ) : !selectedToolRows.length && !toolDictionaryBusy && !toolOptionsError ? (
            <div style={{ color: '#91A9B8', fontSize: 11 }}>
              {showSelectedToolsOnly ? 'No tools are selected for this Card.' : 'No tools match this search.'}
            </div>
          ) : null}
        </div>
      );
    }

    return null;
  };

  const sectionBody = activeTab === 'Prompt'
    ? (
        <div data-testid="agent-manager-prompt-surface" style={{ display: 'grid', gap: 16 }}>
          <section aria-label="Prompt configuration">{renderSectionBody('Prompt')}</section>
        </div>
      )
    : activeTab === 'Runtime'
      ? (
          <div data-testid="agent-manager-runtime-surface" style={{ display: 'grid', gap: 16 }}>
            <section
              aria-label="Runtime usage"
              style={{
                display: 'flex', gap: 18, padding: '9px 11px', border: '1px solid #3A4A4F',
                borderRadius: 8, background: 'rgba(24,34,36,0.44)', color: '#D5E4E8', fontSize: 11.5,
              }}
            >
              <span>
                Avg runtime: {runtimeSnapshot === undefined
                  ? 'loading…'
                  : formatDuration(runtimeSnapshot.averageLatencyMs)}
              </span>
              <span>
                Tokens: {runtimeSnapshot === undefined
                  ? 'loading…'
                  : formatTokens(runtimeSnapshot.totalTokens)}
              </span>
            </section>
            <section aria-label="Runtime configuration">{renderSectionBody('Runtime')}</section>
            {editingSubagent ? (
              <section aria-label="Subagent configuration">
                <ProviderModelPicker
                  key={optionsScope}
                  subagent
                  activeProvider={activeProvider}
                  saved={describeDraft(scopedDraft?.subagentModel, subagentModelSelection)}
                  ready={runtimeDictionaryReady}
                  providerStatus={modelProviderStatus}
                  onSelect={selected => chooseScopedModel('subagentModel', selected)}
                />
              </section>
            ) : null}
          </div>
        )
      : activeTab === 'Skills'
          ? renderSectionBody('Skills')
          : activeTab === 'Tools'
            ? (
                <div data-testid="agent-manager-tools-surface" style={{ display: 'grid', gap: 16 }}>
                  {renderSectionBody('Tools')}
                  {renderSectionBody('Script')}
                </div>
              )
            : null;

  if (!isLocalConfigMode || !localConfig || !onSaveLocalConfig) {
    return (
      <div
        style={{
          padding: '12px 14px',
          borderRadius: 8,
          border: '1px solid #3A3A3A',
          background: 'rgba(15,18,22,0.46)',
          color: '#E0DED5',
          fontSize: 12,
        }}
      >
        Select an agent to edit.
      </div>
    );
  }

  if (!sectionBody) {
    return null;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, colorScheme: 'dark' }}>
      {sectionBody}
      {saveCardErrorMessage ? (
        <span role="alert" data-testid="agent-manager-save-error" style={{ color: '#FFA2A2', fontSize: 11.5 }}>
          {saveCardErrorMessage}
        </span>
      ) : null}
    </div>
  );
}
