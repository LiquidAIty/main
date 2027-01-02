/**
 * Entity: Projects
 * Relationship: This file verifies each new Project receives an independent canonical source-default deck and exact persistence readback.
 * Entity: Saved Cards
 * Relationship: This file verifies the source-default roster contains exactly Main, Builder, ThinkGraph, Magnetic, Team, and KnowGraph with stable saved identities.
 * Entity: Card Prompts
 * Relationship: This file verifies the six source-default prompts are loaded from dedicated Markdown assets without changing their exact persisted bytes.
 * Entity: Card Topology
 * Relationship: Verifies that new Projects connect Main to Builder and Builder to Team through Bot Mode.
 * Entity: Main Chat
 * Relationship: This file verifies Main's source-default saved mode, profile, model, and selected capabilities.
 * Entity: Builder Card
 * Relationship: This file verifies Builder's source-default saved profile, model, skills, and construction toolsets.
 * Entity: ThinkGraph
 * Relationship: This file verifies the source-default ThinkGraph Card receives only its intended Engraphis operations.
 * Entity: KnowGraph
 * Relationship: This file verifies the source-default KnowGraph Card uses its intended model and Graphiti operations.
 * Entity: Magnetic Membership
 * Relationship: Verifies that Magnetic starts without Team on its specialist bus.
 * Entity: Team
 * Relationship: This file verifies Team retains its distinct saved identity, model, and bounded research toolset.
 * Entity: Card Profiles
 * Relationship: This file verifies every source-default Card has one unique stable profile and expected runtime mode.
 * Entity: Tool Catalog
 * Relationship: This file verifies the exact source-default capability selections stored on the core Cards.
 * Entity: Hermes
 * Relationship: Verifies only the source-default Main Card receives the native Hermes recovery operation.
 */

import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  createDefaultProjectDeck,
  DEFAULT_PROJECT_DECK,
  DEFAULT_PROJECT_DECK_ID,
  isDefaultProjectDeckReadback,
} from './defaultProjectDeck';

const EXPECTED_PROMPT_CONTRACTS = [
  {
    asset: 'magnetic.md',
    templateId: 'prompt_magentic',
    cardId: 'card_magentic',
    bytes: 4699,
    sha256: 'c38911c88faaa369088169c4076fc485843a045b747b8bcb37d2e2fccf822291',
  },
  {
    asset: 'main.md',
    templateId: 'prompt_main_chat',
    cardId: 'card_main_chat',
    bytes: 14570,
    sha256: '8f6c00a0aa555bbe296083e93d082919c6157bb33433b6525ad9ccae0d351d7a',
  },
  {
    asset: 'builder.md',
    templateId: 'prompt_builder',
    cardId: 'builder',
    bytes: 5859,
    sha256: '2c81942d431f365d48ece6a2327045bd9f91bc07ee51c885bfabe9ad02b30a87',
  },
  {
    asset: 'thinkgraph.md',
    templateId: 'prompt_thinkgraph',
    cardId: 'card_thinkgraph',
    bytes: 7381,
    sha256: 'faa759df35aeeb1a31c0e8117f89c999f18d4a75488f6426e2cbfb6fca77a000',
  },
  {
    asset: 'team.md',
    templateId: 'prompt_team',
    cardId: 'card_team',
    bytes: 2344,
    sha256: '175e766fc7fe2e725dca476862b0aeb378a4411dabc4322061aeb5b3da039886',
  },
  {
    asset: 'knowgraph.md',
    templateId: 'prompt_knowgraph',
    cardId: 'card_knowgraph',
    bytes: 15402,
    sha256: '838e73507d0e3c27288c53e0f9873e1e4281d3b2811a07172d8ee8acf606912c',
  },
] as const;

describe('backend-owned default Project deck', () => {
  it('enables the existing media generation toolsets for a new Builder Card', () => {
    const builder = createDefaultProjectDeck().nodes.find(card => card.id === 'builder');
    expect(builder?.runtimeOptions?.toolsets).toContain('image_gen');
    expect(builder?.runtimeOptions?.toolsets).toContain('video_gen');
  });

  it('keeps Magnetic taskgraph-only and enables memory on the other source-default Cards', () => {
    for (const card of createDefaultProjectDeck().nodes) {
      if (card.id === 'card_magentic') expect(card.runtimeOptions?.toolsets).toEqual(['card-tools', 'web']);
      else expect(card.runtimeOptions?.toolsets, card.title).toContain('memory');
    }
  });
  it('loads byte-identical source-default prompts from dedicated Markdown assets', () => {
    const source = readFileSync(join(__dirname, 'defaultProjectDeck.ts'), 'utf8');
    const templates = new Map(
      DEFAULT_PROJECT_DECK.promptTemplates.map((template) => [template.id, template.content]),
    );
    const cards = new Map(DEFAULT_PROJECT_DECK.nodes.map((card) => [card.id, card]));

    expect(source).not.toContain('# CARD_PROMPT_V1');
    expect(source).not.toContain('[ROLE]');

    for (const contract of EXPECTED_PROMPT_CONTRACTS) {
      const asset = readFileSync(join(__dirname, 'prompts', contract.asset), 'utf8');
      const assetPrompt = asset.endsWith('\n') ? asset.slice(0, -1) : asset;
      const templatePrompt = templates.get(contract.templateId);
      const cardPrompt = cards.get(contract.cardId)?.prompt;

      expect(templatePrompt).toBe(assetPrompt);
      expect(cardPrompt).toBe(assetPrompt);
      expect(Buffer.byteLength(assetPrompt, 'utf8')).toBe(contract.bytes);
      expect(createHash('sha256').update(assetPrompt, 'utf8').digest('hex'))
        .toBe(contract.sha256);
    }
  });

  it('defines exactly the six intended core Cards with unique stable profiles', () => {
    expect(DEFAULT_PROJECT_DECK.id).toBe(DEFAULT_PROJECT_DECK_ID);
    expect(DEFAULT_PROJECT_DECK.projectCodeFolder).toBe('workspace');
    expect(DEFAULT_PROJECT_DECK.nodes.map((card) => ({
      id: card.id,
      title: card.title,
      mode: card.runtime.mode,
      profile: card.runtime.profile,
    }))).toEqual([
      { id: 'card_main_chat', title: 'Main', mode: 'main', profile: 'main' },
      { id: 'builder', title: 'Builder', mode: 'delegate', profile: 'builder' },
      { id: 'card_thinkgraph', title: 'ThinkGraph', mode: 'delegate', profile: 'thinkgraph' },
      { id: 'card_magentic', title: 'Magnetic', mode: 'magentic_one', profile: 'card_magentic' },
      { id: 'card_team', title: 'Team', mode: 'delegate', profile: 'team' },
      { id: 'card_knowgraph', title: 'KnowGraph', mode: 'delegate', profile: 'knowgraph' },
    ]);
    expect(new Set(DEFAULT_PROJECT_DECK.nodes.map((card) => card.runtime.profile)).size)
      .toBe(DEFAULT_PROJECT_DECK.nodes.length);
  });

  it('enables Builder to reach Team without enrolling Team in Magnetic', () => {
    const builder = DEFAULT_PROJECT_DECK.nodes.find(card => card.id === 'builder');
    expect(builder?.runtimeOptions).toMatchObject({ orchestrator: true, subagentType: 'none' });
    expect(DEFAULT_PROJECT_DECK.edges).toEqual([
      {
        id: 'edge_main_chat_agent_builder',
        source: 'card_main_chat',
        target: 'builder',
        edgeType: 'flow',
      },
      {
        id: 'edge_builder_team',
        source: 'builder',
        target: 'card_team',
        sourceHandle: 'card-control',
        edgeType: 'flow',
      },
    ]);
  });

  it('keeps the exact saved role configuration on its owning Cards', () => {
    const byId = new Map(DEFAULT_PROJECT_DECK.nodes.map((card) => [card.id, card]));
    for (const card of byId.values()) {
      expect(card.runtimeOptions).toMatchObject({
        provider: 'openrouter', accessMode: 'openrouter-api', modelKey: 'deepseek/deepseek-v4.1-flash-1017',
      });
      expect((card.runtimeOptions?.tools ?? []).includes('documents.import_pdf')).toBe(card.id === 'card_knowgraph');
    }
    expect(byId.get('card_main_chat')?.runtimeOptions).toMatchObject({
      subagentType: 'none',
      modelKey: 'deepseek/deepseek-v4.1-flash-1017',
      tools: [
        'project.retrieve',
        'creative_canvas.read',
        'canvas.inspect',
        'engraphis_recall_context',
        'engraphis_get_memory',
        'graphiti.get_know',
        'graphiti.get_entity_knows',
        'graphiti.search_knows',
        'graphiti.search_nodes',
        'graphiti.search_memory_facts',
        'agentgraph.recover',
        'worldview.set_capability',
      ],
    });
    expect([...byId.values()].filter(card =>
      card.runtimeOptions?.tools?.includes('agentgraph.recover'))).toHaveLength(1);
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'Project Entity identity map as the current directory',
    );
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'existing Engraphis or Graphiti readers',
    );
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'do not paste raw source lists unless the user explicitly asks',
    );
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'Do not tell KnowGraph not to write graphs or memories',
    );
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'Unless the user explicitly prohibits Project-knowledge persistence itself',
    );
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'The Know inspector owns provenance and record detail',
    );
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'do not call ThinkGraph to retrieve, refresh, confirm, or persist ordinary per-turn context',
    );
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'broader historical summary across multiple prior Thinks',
    );
    expect(byId.get('card_main_chat')?.prompt).toContain(
      'Do not call ThinkGraph to perform, trigger, refresh, or confirm automatic completed-turn capture',
    );
    expect(byId.get('builder')).toMatchObject({
      professionalJob: 'Developer and Presenter',
      professionalIcon: 'presenter',
      professionalIconEnabled: true,
    });
    expect(byId.get('builder')?.runtimeOptions).toMatchObject({
      subagentType: 'none',
      modelKey: 'deepseek/deepseek-v4.1-flash-1017',
      skills: ['builder', 'codebase-inspection'],
      tools: [
        'project.retrieve',
        'creative_canvas.read',
        'creative_canvas.edit',
        'creative_canvas.write_content',
        'canvas.inspect',
        'canvas.upsert_wire',
        'card.create',
        'card.update_configuration',
        'engraphis_recall_context',
        'engraphis_get_memory',
        'engraphis_retire',
        'engraphis_retire_relationship',
        'graphiti.get_know',
        'graphiti.get_entity_knows',
        'graphiti.search_knows',
        'graphiti.remove_know',
        'graphiti.delete_entity_edge',
        'graphiti.delete_episode',
        'graphiti.clear_graph',
        'graphiti.search_nodes',
        'graphiti.search_memory_facts',
        'cbm.search_graph',
        'cbm.trace_path',
        'cbm.get_code_snippet',
        'cbm.check_index_coverage',
        'cbm.detect_changes',
        'cbm.search_code',
        'cbm.query_graph',
      ],
      toolsets: ['web', 'terminal', 'file', 'browser', 'vision', 'image_gen', 'video_gen', 'code_execution', 'skills', 'memory'],
    });
    expect(byId.get('card_thinkgraph')?.runtimeOptions?.tools).toEqual([
      'engraphis_recall_context',
      'engraphis_get_memory',
      'engraphis_add_thinks',
      'engraphis_correct',
      'engraphis_retire',
      'engraphis_retire_relationship',
      'engraphis_discover_actions',
      'engraphis_execute_read',
      'engraphis_read_entity',
    ]);
    expect(byId.get('card_thinkgraph')?.prompt).toContain(
      'A completed Main exchange with a source reference is input to process using engraphis_add_thinks',
    );
    expect(byId.get('card_thinkgraph')?.prompt).toContain(
      'An explicit summary is not a new Think',
    );
    expect(byId.get('card_thinkgraph')?.prompt).toContain(
      'Explicit summary output: a concise read-only synthesis',
    );
    expect(byId.get('card_thinkgraph')?.prompt).toContain(
      'never more than one Think for the same Entity in that turn',
    );
    expect(byId.get('card_thinkgraph')?.prompt).toContain(
      'Each tool item has entity_name and a concise, self-contained content paragraph',
    );
    expect(byId.get('card_thinkgraph')?.prompt).toContain(
      'Process only the current exchange, not previous extraction turns. Preserve record IDs, attribution, uncertainty, and its source reference.',
    );
    expect(byId.get('card_thinkgraph')?.prompt).not.toContain(
      'use the most Relevant Think first',
    );
    expect(byId.get('card_thinkgraph')?.prompt).not.toContain(
      'One Think may relate to several Entities',
    );
    expect(byId.get('card_team')?.runtimeOptions).toMatchObject({
      modelKey: 'deepseek/deepseek-v4.1-flash-1017',
      tools: [
        'canvas.inspect',
        'engraphis_recall_context',
        'engraphis_get_memory',
        'graphiti.search_nodes',
        'graphiti.search_memory_facts',
        'graphiti.get_episodes',
      ],
      toolsets: ['web', 'terminal', 'file', 'browser', 'vision', 'code_execution', 'card-tools', 'skills', 'memory'],
    });
    expect(byId.get('card_magentic')?.runtimeOptions).toMatchObject({
      modelKey: 'deepseek/deepseek-v4.1-flash-1017',
      toolsets: ['card-tools', 'web'],
    });
    expect(byId.get('card_knowgraph')?.runtimeOptions).toMatchObject({
      modelKey: 'deepseek/deepseek-v4.1-flash-1017',
      subagentType: 'none',
      tools: expect.arrayContaining([
        'documents.ingest',
        'documents.search',
        'documents.get_passage',
        'find_recent_sec_filing_signals',
        'graphiti.add_know',
        'graphiti.get_know',
        'graphiti.get_entity_knows',
        'graphiti.get_status',
        'graphiti.search_knows',
      ]),
      toolsets: ['web', 'terminal', 'code_execution', 'skills', 'memory'],
    });
    expect(Object.fromEntries(DEFAULT_PROJECT_DECK.nodes.map((card) => [
      card.id,
      card.runtimeOptions?.skills,
    ]))).toEqual({
      card_main_chat: ['main', 'hermes-agent'],
      builder: ['builder', 'codebase-inspection'],
      card_thinkgraph: ['thinkgraph', 'hermes-agent'],
      card_magentic: ['card_magentic', 'hermes-agent'],
      card_team: ['team', 'hermes-agent'],
      card_knowgraph: ['knowgraph', 'grounded-citations', 'youtube-content'],
    });
    expect(byId.get('card_knowgraph')?.runtimeOptions?.skills).toEqual([
      'knowgraph', 'grounded-citations', 'youtube-content',
    ]);
    expect(byId.get('card_knowgraph')?.prompt).toContain(
      'One Know is one first-class durable Graphiti Know',
    );
    expect(byId.get('card_knowgraph')?.prompt).toContain(
      'Do not create another team, board, scheduler, worker pool, or delegation runtime',
    );
    expect(byId.get('card_knowgraph')?.prompt).toContain(
      'preserve the returned final or resolved URL exactly',
    );
    expect(byId.get('card_knowgraph')?.prompt).toContain(
      'from hermes_constants import get_hermes_home',
    );
    expect(byId.get('card_knowgraph')?.prompt).not.toContain('hermes_cli.__file__');
    expect(byId.get('card_knowgraph')?.prompt).toContain('For web-sourced findings');
    expect(byId.get('card_knowgraph')?.prompt).toContain('graphiti.add_know documentPassageId path instead of the web-file citation procedure');
    expect(byId.get('card_knowgraph')?.prompt).toContain('verify the exact quote and source match');
    expect(byId.get('card_knowgraph')?.prompt).toContain('Indexing never creates a Know.');
    expect(byId.get('card_knowgraph')?.prompt).toContain(
      'When retrieval does not return a usable final URL and matching passage, do not persist that finding',
    );
    expect(byId.get('card_knowgraph')?.prompt).not.toContain(
      'use the saved grounded-citations skill',
    );
    expect(byId.get('card_knowgraph')?.prompt).not.toContain('For and Against');
    expect(byId.get('card_knowgraph')?.prompt).not.toContain('two-sided cited record');
    expect(byId.get('card_knowgraph')?.prompt).toContain(
      'the Know inspector, not the chat answer, presents citations and Graphiti record detail',
    );
    expect(byId.get('card_knowgraph')?.prompt).toContain(
      'omit persistence logistics instead of claiming completion',
    );
  });

  it('returns an independent document copy for every Project creation', () => {
    const first = createDefaultProjectDeck();
    const second = createDefaultProjectDeck();
    first.nodes[0].title = 'Changed locally';
    first.edges.length = 0;

    expect(second).toEqual(DEFAULT_PROJECT_DECK);
    expect(DEFAULT_PROJECT_DECK.nodes[0].title).toBe('Main');
    expect(DEFAULT_PROJECT_DECK.edges).toHaveLength(2);
  });

  it('accepts server revision metadata but rejects any changed seed behavior', () => {
    const persisted = createDefaultProjectDeck();
    for (const [index, card] of persisted.nodes.entries()) {
      card.enabled = true;
      card._cardRevisionId = `revision-${index}`;
      card._cardRevision = 1;
      card._cardRevisionSha256 = `hash-${index}`;
      card.runtimeOptions = {
        ...card.runtimeOptions,
        tools: card.runtimeOptions?.tools ?? [],
        toolsets: card.runtimeOptions?.toolsets ?? [],
      };
    }
    persisted.edges = persisted.edges.map((edge) => ({ ...edge, enabled: true }));

    expect(isDefaultProjectDeckReadback(persisted)).toBe(true);
    persisted.nodes[0].runtimeOptions = {
      ...persisted.nodes[0].runtimeOptions,
      tools: ['unexpected.tool'],
    };
    expect(isDefaultProjectDeckReadback(persisted)).toBe(false);
  });
});
