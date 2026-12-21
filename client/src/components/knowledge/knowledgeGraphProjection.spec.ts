/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies exact provider-owned Entity projections compose into one joined view only through the complete canonical directory while preserving records, edges, and authority.
 * Entity: ThinkGraph
 * Relationship: This file verifies Engraphis Entity and relationship records retain their exact provider identity in the joined presentation.
 * Entity: KnowGraph
 * Relationship: This file verifies Graphiti Entity and relationship records retain their exact provider identity in the joined presentation.
 * Entity: CodeGraph
 * Relationship: Tests the originating Entity and the selected file's directed neighborhood independently of the full category view.
 */

import { describe, expect, it } from 'vitest';

import {
  DEFAULT_GRAPH_LAYER_VISIBILITY,
  composeThinkKnowPresentation as composeAuthorityThinkKnowPresentation,
  composeVisibleGraphLayers,
  displayedEntityMap,
  fuzzyEntityNameMatch,
  graphNodeImportance,
  knowledgePhysicsProjection,
  type GraphProjectionV1,
} from './knowledgeGraphProjection';
import { applyJevGraphPhysics } from './jevGraphPhysics';
import { createSpatialLayout } from './knowledgeGraphSpatialLayout';

const empty = (authority: 'thinkgraph' | 'knowgraph'): GraphProjectionV1 => ({
  schemaVersion: authority === 'thinkgraph'
    ? 'thinkgraph.engraphis.v1'
    : 'knowgraph.projection.v1',
  authority,
  projectId: 'project-1',
  nodes: [],
  edges: [],
});

it('resolves normalized Entity names and reports close fuzzy candidates without merging them', () => {
  const candidates = [
    { id: 'think:atb', label: 'Automated Trading Bots' },
    { id: 'think:rsi', label: 'RSI mean reversion' },
    { id: 'think:turtle-system', label: 'Turtle System 1' },
    { id: 'think:turtle-trading', label: 'Turtle trading' },
  ];
  expect(fuzzyEntityNameMatch('automated_trading-bots', candidates)).toMatchObject({ status: 'matched', entity: { id: 'think:atb' } });
  expect(fuzzyEntityNameMatch('RSI  Mean   Reversion', candidates)).toMatchObject({ status: 'matched', entity: { id: 'think:rsi' } });
  expect(fuzzyEntityNameMatch('Completely unrelated', candidates)).toMatchObject({ status: 'unmatched' });
  const ambiguous = fuzzyEntityNameMatch('Turtle', candidates);
  expect(ambiguous.status).toBe('ambiguous');
  expect(ambiguous.entity).toBeUndefined();
  expect(ambiguous.candidates.map(candidate => candidate.label)).toEqual(expect.arrayContaining(['Turtle System 1', 'Turtle trading']));
});

it('produces identical Jev weights, node mass and settled XYZ with or without agent connections', () => {
  const subjects = [{ id: 'trader-subject', label: 'Trader' }, { id: 'energy', label: 'Energy' }];
  const worker = { id: 'saved-worker', label: 'Trader', properties: { savedCardId: 'worker' } };
  const relationship = { id: 'knowledge', source: 'trader-subject', target: 'energy', predicate: 'SUPPORTS',
    properties: { jev: { status: 'success', winner: 'SUPPORTS', distribution: { SUPPORTS: 0.8 } } } };
  const contribution = { ...relationship, id: 'contribution', source: worker.id };
  const operational = { ...relationship, id: 'operational', properties: { ...relationship.properties, providerSemanticLayer: 'agentgraph' } };
  const stored = { ...empty('thinkgraph'), nodes: [...subjects, worker], edges: [relationship, contribution, operational] };
  const withCounts = (projection: GraphProjectionV1) => {
    const importance = graphNodeImportance(projection.nodes, projection.edges);
    const nodes = projection.nodes.map(node => ({ ...node, nodeImportance: importance.get(node.id) }));
    return { ...projection, nodes, scene: { nodes, edges: projection.edges, links: projection.edges } };
  };
  const observed = withCounts(stored);
  const actual = applyJevGraphPhysics(knowledgePhysicsProjection(observed), 'galaxy');
  const expected = applyJevGraphPhysics(withCounts({ ...stored, nodes: subjects, edges: [relationship] }), 'galaxy');
  expect(actual.nodes).toEqual(expected.nodes);
  expect(actual.edges).toEqual(expected.edges);
  expect(actual.scene).toEqual(expected.scene);
  expect(observed.edges.map(edge => edge.id)).toEqual(['knowledge', 'contribution', 'operational']);

  const settle = (projection: GraphProjectionV1) => {
    const { simulation, nodes } = createSpatialLayout({ nodes: projection.nodes, links: projection.edges,
      knowledgeDepth: new Map([['trader-subject', -8], ['energy', -42]]) });
    simulation.tick(110);
    return nodes.map(({ id, x, y, z }) => ({ id, x, y, z }));
  };
  expect(settle(actual)).toEqual(settle(expected));
});

it('omits empty ThinkGraph shells while keeping supported isolates and existing links', () => {
  const think = {
    ...empty('thinkgraph'),
    nodes: [
      { id: 'shell', label: 'Retired subject', mentionCount: 0, properties: { evidence: [], references: [] } },
      { id: 'standalone', label: 'Working reasoning', mentionCount: 0, properties: { evidence: [{ id: 'live' }], references: [] } },
      { id: 'linked', label: 'Linked subject', mentionCount: 0, properties: { evidence: [], references: [] } },
      { id: 'target', label: 'Relationship target' },
    ],
    edges: [{ id: 'link', source: 'linked', target: 'target', predicate: 'supports' }],
  };
  const know = {
    ...empty('knowgraph'),
    nodes: [{ id: 'know', label: 'Sourced subject', mentionCount: 0, properties: { evidence: [], references: [] } }],
  };
  const display = composeAuthorityThinkKnowPresentation(think, know);
  expect(display.projection.nodes.map(node => node.label)).toEqual([
    'Working reasoning', 'Linked subject', 'Relationship target', 'Sourced subject',
  ]);
  expect(display.projection.edges).toHaveLength(1);
  expect(think.nodes).toHaveLength(4);
});

const currentProjections = (
  think: GraphProjectionV1,
  know: GraphProjectionV1,
) => {
  const thinkNodes = think.nodes.map(node => ({
    ...node,
    canonicalName: node.canonicalName ?? node.label,
    entityKind: node.entityKind ?? node.type ?? 'person_or_concept',
    projectId: node.projectId ?? think.projectId,
  }));
  const knowNodes = know.nodes.map(node => ({
    ...node,
    canonicalName: node.canonicalName ?? node.label,
    entityKind: node.entityKind ?? node.type ?? 'Entity',
    projectId: node.projectId ?? know.projectId,
  }));
  const thinkEntities = thinkNodes.filter(node => Boolean(node.canonicalName));
  const knowEntities = knowNodes.filter(node => Boolean(node.canonicalName));
  const entitiesByName = new Map<string, any>();
  for (const node of thinkEntities) {
    entitiesByName.set(String(node.canonicalName), {
      authority: 'thinkgraph' as const,
      canonicalName: String(node.canonicalName),
      engraphisEntityId: node.id,
    });
  }
  for (const node of knowEntities) {
    const canonicalName = String(node.canonicalName);
    const current = entitiesByName.get(canonicalName);
    entitiesByName.set(canonicalName, current ? {
      authority: 'both' as const,
      canonicalName,
      engraphisEntityId: current.engraphisEntityId,
      graphitiEntityId: node.id,
    } : {
      authority: 'knowgraph' as const,
      canonicalName,
      graphitiEntityId: node.id,
    });
  }
  const entities = [...entitiesByName.values()];
  const directory = {
    schemaVersion: 'graph-entity-directory' as const,
    projectId: think.projectId,
    complete: true as const,
    counts: {
      engraphis: thinkEntities.length,
      graphiti: knowEntities.length,
      total: entities.length,
    },
    revisions: { engraphis: 'think-current', graphiti: 'know-current' },
    entities,
    sha256: 'a'.repeat(64),
    bytes: 512,
    estimatedTokens: 128,
    readDurationMs: 1,
  };
  return {
    thinkgraph: {
      ...think,
      nodes: thinkNodes,
      canonicalEntityDirectory: directory,
    },
    knowgraph: { ...know, nodes: knowNodes },
  };
};

const composeThinkKnowPresentation = (
  think: GraphProjectionV1,
  know: GraphProjectionV1,
) => {
  const projections = currentProjections(think, know);
  return composeAuthorityThinkKnowPresentation(
    projections.thinkgraph, projections.knowgraph,
  );
};

describe('knowledge graph projection composition', () => {
  it('counts distinct current links and supports and keeps the same importance when a layer is hidden', () => {
    const { thinkgraph, knowgraph } = currentProjections({ ...empty('thinkgraph'),
      nodes: [{ id: 'think-a', label: 'A', properties: { supportingRecordIds: ['t1', 't1'] } },
        { id: 'think-b', label: 'B' }],
      edges: [{ id: 'link', source: 'think-a', target: 'think-b', predicate: 'USES' }],
    }, { ...empty('knowgraph'),
      nodes: [{ id: 'know-a', label: 'A', properties: { supportingRecordIds: ['k1'] } },
        { id: 'know-b', label: 'B' }],
      edges: [{ id: 'old', source: 'know-a', target: 'know-b', predicate: 'USES', validTo: '2026-10-01' }],
    });
    const code = { ...empty('thinkgraph'), authority: 'codegraph' };
    const importance = (knowgraphVisible: boolean) => composeVisibleGraphLayers(thinkgraph, knowgraph, code,
      { thinkgraph: true, knowgraph: knowgraphVisible, codegraph: false })
      .projection.nodes.find(node => node.label === 'A')?.nodeImportance;
    expect(importance(true)).toEqual({ relationships: 1, records: 2,
      value: 0.5 * Math.log(2) / Math.log(9) + 0.5 * Math.log(3) / Math.log(7) });
    expect(importance(false)).toEqual(importance(true));
  });
  it('publishes Entity identities without visual relationship evidence and respects all-off', () => {
    const think = { ...empty('thinkgraph'), nodes: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }],
      edges: [{ id: 'e', source: 'a', target: 'b', predicate: 'USES', properties: {
        jev: { winner: 'USES', distribution: { USES: 0.8, REQUIRES: 0.2 } },
        evidence: [{ content: 'Not map content' }],
      } }] };
    const code = { ...empty('thinkgraph'), authority: 'codegraph' };
    const presentation = composeVisibleGraphLayers(think, empty('knowgraph'), code,
      { thinkgraph: true, knowgraph: false, codegraph: false });
    const map = displayedEntityMap(presentation);
    expect(map.entities).toHaveLength(2);
    expect(map.relationships).toEqual([]);
    expect(JSON.stringify(map)).not.toContain('USES');
    expect(JSON.stringify(map)).not.toContain('distribution');
    expect(JSON.stringify(map)).not.toContain('Not map content');
    const off = displayedEntityMap(composeVisibleGraphLayers(think, empty('knowgraph'), code,
      { thinkgraph: false, knowgraph: false, codegraph: false }));
    expect(off.entities).toEqual([]);
    expect(off.relationships).toEqual([]);
  });
  it('groups one exact authoritative Entity per authority while retaining provider evidence and edges', () => {
    const think = {
      ...empty('thinkgraph'),
      nodes: [
        { id: 'think-1', canonicalId: 'shared-entity', label: 'Shared',
          properties: { evidence: [{ id: 'think-evidence' }] } },
        { id: 'same-id', label: 'Case', properties: {} },
        { id: 'think-target', label: 'Think target', properties: {} },
        { id: 'empty', label: '', properties: {} },
      ],
      edges: [{
        id: 'same-edge', source: 'think-1', target: 'think-target', predicate: 'DEPENDS_ON',
        layer: 'causal', properties: {},
      }],
    };
    const know = {
      ...empty('knowgraph'),
      nodes: [
        { id: 'know-1', canonicalId: 'shared-entity', label: 'Shared',
          properties: { evidence: [{ id: 'know-evidence' }] } },
        { id: 'same-id', label: 'case', properties: {} },
        { id: 'know-target', label: 'Know target', properties: {} },
        { id: 'empty', label: '', properties: {} },
      ],
      edges: [{
        id: 'same-edge', source: 'know-1', target: 'know-target', predicate: 'SUPPORTS',
        layer: 'semantic', properties: {},
      }],
    };
    const before = structuredClone({ think, know });
  
    const presentation = composeThinkKnowPresentation(think, know);
    const sharedVisualId = presentation.visualNodeIdByProviderMember.get('thinkgraph:think-1');
    expect(sharedVisualId).toBe(presentation.visualNodeIdByProviderMember.get('knowgraph:know-1'));
    expect(presentation.nodeVariants.get(sharedVisualId!)?.map(
      variant => [variant.authority, variant.node.id],
    )).toEqual([
      ['thinkgraph', think.nodes[0].id],
      ['knowgraph', know.nodes[0].id],
    ]);
    expect(presentation.nodeVariants.get(sharedVisualId!)?.map(
      variant => [variant.authority, variant.node.properties?.evidence],
    )).toEqual([
      ['thinkgraph', [{ id: 'think-evidence' }]],
      ['knowgraph', [{ id: 'know-evidence' }]],
    ]);
    expect(presentation.visualNodeIdByProviderMember.get('thinkgraph:same-id'))
      .not.toBe(presentation.visualNodeIdByProviderMember.get('knowgraph:same-id'));
    expect(presentation.visualNodeIdByProviderMember.get('thinkgraph:empty'))
      .not.toBe(presentation.visualNodeIdByProviderMember.get('knowgraph:empty'));
    expect(presentation.projection.edges.map(edge => [edge.id, edge.layer, edge.predicate]))
      .toEqual([
        ['thinkgraph:same-edge', 'thinkgraph', 'DEPENDS_ON'],
        ['knowgraph:same-edge', 'knowgraph', 'SUPPORTS'],
      ]);
    expect(presentation.projection.edges[0].properties?.providerSemanticLayer).toBe('causal');
    expect(presentation.projection.edges[1].properties?.providerSemanticLayer).toBe('semantic');
    expect(presentation.edgeVariants.get('thinkgraph:same-edge')?.edge).toBe(think.edges[0]);
    expect(presentation.edgeVariants.get('knowgraph:same-edge')?.edge).toBe(know.edges[0]);
    expect(presentation.projection.nodes.find(node => node.id === sharedVisualId)).toMatchObject({
      material_kind: 'joined-cyber',
      material_role: 'PAIRED_CYBER_MATERIAL',
      material_blue: '#57C2CD',
      material_orange: '#F1B44D',
    });
    expect({ think, know }).toEqual(before);
  
    const renamedProviderIds = composeThinkKnowPresentation(
      { ...think, nodes: [{ id: 'replacement-think', canonicalId: 'shared-entity', label: 'Shared', properties: {} }], edges: [] },
      { ...know, nodes: [{ id: 'replacement-know', canonicalId: 'shared-entity', label: 'Shared', properties: {} }], edges: [] },
    );
    expect(renamedProviderIds.visualNodeIdByProviderMember.get('thinkgraph:replacement-think'))
      .toBe(sharedVisualId);
  });

  it('joins exact names, keeps different names separate, and never uses provider IDs as join keys', () => {
    const think = {
      ...empty('thinkgraph'),
      nodes: [
        { id: 'think-exact', label: 'Exact', properties: {} },
        { id: 'think-different', label: 'Think name', properties: {} },
        { id: 'think-target', label: 'Think target', properties: {} },
      ],
      edges: [
        { id: 'think-mismatch', source: 'think-exact', target: 'think-target', predicate: 'THINK_REL', properties: {} },
        { id: 'think-same-rel', source: 'think-different', target: 'think-target', predicate: 'SAME_REL', properties: {} },
      ],
    };
    const know = {
      ...empty('knowgraph'),
      nodes: [
        { id: 'know-exact', label: 'Exact', properties: {} },
        { id: 'know-different', label: 'Know name', properties: {} },
        { id: 'know-target', label: 'Know target', properties: {} },
      ],
      edges: [
        { id: 'know-mismatch', source: 'know-exact', target: 'know-target', predicate: 'KNOW_REL', properties: {} },
        { id: 'know-same-rel', source: 'know-different', target: 'know-target', predicate: 'SAME_REL', properties: {} },
      ],
    };
    const before = structuredClone({ think, know });
  
    const presentation = composeThinkKnowPresentation(think, know);
    const exactVisualId = presentation.visualNodeIdByProviderMember.get('thinkgraph:think-exact');
    expect(exactVisualId).toBe(
      presentation.visualNodeIdByProviderMember.get('knowgraph:know-exact'),
    );
    expect(presentation.nodeVariants.get(exactVisualId!)?.map(
      variant => [variant.authority, variant.node.id],
    )).toEqual([
      ['thinkgraph', think.nodes[0].id],
      ['knowgraph', know.nodes[0].id],
    ]);
    expect(presentation.visualNodeIdByProviderMember.get('thinkgraph:think-different'))
      .not.toBe(presentation.visualNodeIdByProviderMember.get('knowgraph:know-different'));
  
    expect(presentation.projection.edges).toHaveLength(think.edges.length + know.edges.length);
    expect(presentation.edgeVariants.size).toBe(think.edges.length + know.edges.length);
    for (const visualEdge of presentation.projection.edges) {
      const providerVariant = presentation.edgeVariants.get(visualEdge.id)!;
      expect(visualEdge.source).toBe(presentation.visualNodeIdByProviderMember.get(
        `${providerVariant.authority}:${providerVariant.edge.source}`,
      ));
      expect(visualEdge.target).toBe(presentation.visualNodeIdByProviderMember.get(
        `${providerVariant.authority}:${providerVariant.edge.target}`,
      ));
    }
    expect({ think, know }).toEqual(before);
    expect(think.nodes.map(node => node.id)).toEqual(['think-exact', 'think-different', 'think-target']);
    expect(know.nodes.map(node => node.id)).toEqual(['know-exact', 'know-different', 'know-target']);
    expect(think.edges.map(edge => edge.id)).toEqual(['think-mismatch', 'think-same-rel']);
    expect(know.edges.map(edge => edge.id)).toEqual(['know-mismatch', 'know-same-rel']);
  
    const trimmed = composeThinkKnowPresentation(
      { ...empty('thinkgraph'), nodes: [{ id: 'think-trimmed', label: '  Trimmed name  ', properties: {} }] },
      { ...empty('knowgraph'), nodes: [{ id: 'know-trimmed', label: 'Trimmed name', properties: {} }] },
    );
    expect(trimmed.projection.nodes).toHaveLength(2);
    expect(trimmed.visualNodeIdByProviderMember.get('thinkgraph:think-trimmed'))
      .toBe('thinkgraph:think-trimmed');
    expect(trimmed.visualNodeIdByProviderMember.get('knowgraph:know-trimmed'))
      .toBe('knowgraph:know-trimmed');
  });

  it('keeps ambiguous and cross-Project Entities separate while the exact directory owns identity', () => {
    const think = {
      ...empty('thinkgraph'),
      nodes: [
        { id: 'think-a', label: 'Shared', type: 'person_or_concept', properties: {} },
        { id: 'think-b', label: 'Shared', type: 'person_or_concept', properties: {} },
      ],
    };
    const know = {
      ...empty('knowgraph'),
      nodes: [{ id: 'know-a', label: 'Shared', type: 'Organization', properties: {} }],
    };
    expect(composeThinkKnowPresentation(think, know).projection.nodes.map(node => node.id))
      .toEqual(['thinkgraph:think-a', 'thinkgraph:think-b', 'knowgraph:know-a']);
  
    const current = currentProjections(
      { ...empty('thinkgraph'), nodes: [{ id: 'think-kind', label: 'Subject', type: 'person_or_concept', properties: {} }] },
      { ...empty('knowgraph'), nodes: [{ id: 'know-kind', label: 'Subject', type: 'Organization', properties: {} }] },
    );
    const currentThink = current.thinkgraph;
    currentThink.nodes[0] = { ...currentThink.nodes[0], entityKind: 'conflicting-kind' };
    const currentKnow = current.knowgraph;
    expect(composeAuthorityThinkKnowPresentation(currentThink, currentKnow).projection.nodes.map(node => node.id))
      .toEqual(['node-name:Subject']);
  
    const otherProject = { ...currentKnow, projectId: 'project-2' };
    expect(composeAuthorityThinkKnowPresentation(currentThink, otherProject).projection.nodes.map(node => node.id))
      .toEqual(['thinkgraph:think-kind', 'knowgraph:know-kind']);
  });

  it('joins exact Rocket Lab names while retaining both provider records', () => {
    const think = {
      ...empty('thinkgraph'),
      nodes: [{
        id: 'ent-think-rocket-lab', canonicalId: 'ent-think-rocket-lab',
        label: 'Rocket Lab', properties: {},
      }],
    };
    const know = {
      ...empty('knowgraph'),
      nodes: [{
        id: 'uuid-know-rocket-lab', canonicalId: 'uuid-know-rocket-lab',
        label: 'Rocket Lab', properties: {},
      }],
    };
  
    expect(composeThinkKnowPresentation(think, know).projection.nodes)
      .toHaveLength(1);
  });

  it('keeps the exact source Entity and only the chosen file and its direct structural neighbors on file entry', () => {
    const current = currentProjections({
      ...empty('thinkgraph'),
      nodes: [{ id: 'one', label: 'Shared', properties: {} }, { id: 'two', label: 'Other', properties: {} }],
    }, empty('knowgraph'));
    const code: GraphProjectionV1 = {
      schemaVersion: 'codegraph.projection.v1', authority: 'codegraph', projectId: 'project-1',
      nodes: [
        { id: 'feature:shared', label: 'Shared', properties: { recordKind: 'feature', featureName: 'Shared' } },
        ...['chosen', 'caller', 'import', 'sibling'].map(id => ({
          id, label: id, properties: { recordKind: 'file', filePath: 'client/' + id + '.ts',
            features: ['chosen', 'sibling'].includes(id) ? ['Shared'] : [] },
        })),
      ],
      edges: [
        { id: 'a', source: 'caller', target: 'chosen', predicate: 'CALLS', properties: {structuralAuthority: 'cbm'} },
        { id: 'b', source: 'chosen', target: 'import', predicate: 'IMPORTS', properties: {structuralAuthority: 'cbm'} },
        { id: 'c', source: 'sibling', target: 'caller', predicate: 'CALLS', properties: {structuralAuthority: 'cbm'} },
      ],
    };
    const open = (origin: string) => composeVisibleGraphLayers(current.thinkgraph, current.knowgraph, code,
      { ...DEFAULT_GRAPH_LAYER_VISIBILITY, codegraph: true }, 'feature:shared', 'chosen', origin);
    const overview = composeVisibleGraphLayers(current.thinkgraph, current.knowgraph, code,
      { ...DEFAULT_GRAPH_LAYER_VISIBILITY, codegraph: true });
    const origin = overview.visualNodeIdByProviderMember.get('thinkgraph:one')!;
    expect(origin).toBe('thinkgraph:one');
    const graph = open(origin);
    expect(graph.projection.nodes.map(n => n.label).sort()).toEqual(['Shared', 'caller', 'chosen', 'import']);
    expect(graph.projection.edges.map(e => e.predicate)).toEqual(['CALLS', 'IMPORTS']);
    expect(graph.nodeVariants.get(origin)?.[0].node.id).toBe('one');
    expect(graph.codeNodeVariants?.get(origin)?.id).toBe('feature:shared');
    expect(open('thinkgraph:two').projection.nodes.some(n => n.id === 'thinkgraph:two')).toBe(false);
  });

  it('connects a backtested bot through exact ticker references even when no names match', () => {
    const current=currentProjections({...empty('thinkgraph'),nodes:[
      {id:'ticker',label:'Company',properties:{}},{id:'different',label:'Bot',properties:{}}
    ]},empty('knowgraph'));
    const work={work:'original',ticker:{authority:'thinkgraph',entityId:'ticker'},symbol:'SYM',completed:'2026-01-01'};
    const code={...empty('thinkgraph'),authority:'codegraph',nodes:[{id:'bot',label:'Bot',properties:{
      recordKind:'feature',featureName:'Bot',sourceAuthority:'quant-backtest-work',backtests:[work,work],
    }}]};
    const graph=composeVisibleGraphLayers(current.thinkgraph,current.knowgraph,code,
      {...DEFAULT_GRAPH_LAYER_VISIBILITY,codegraph:true});
    expect(graph.projection.edges).toEqual([expect.objectContaining({
      source:'thinkgraph:ticker',target:'codegraph:bot',predicate:'BACKTESTED_WITH',
      properties:expect.objectContaining({workId:'original'}),
    })]);
    expect(graph.codeNodeVariants?.has('thinkgraph:different')).toBe(false);
  });

  it('associates independent Features in the overview and opens Files only on explicit Feature expansion', () => {
    const current = currentProjections(
      {
        ...empty('thinkgraph'),
        nodes: [{ id: 'think-shared', label: 'Shared', properties: {} }],
      },
      {
        ...empty('knowgraph'),
        nodes: [{ id: 'know-shared', label: 'Shared', properties: {} }],
      },
    );
    const code: GraphProjectionV1 = {
      schemaVersion: 'codegraph.projection.v1',
      authority: 'codegraph',
      projectId: 'project-1',
      nodes: [
        { id: 'feature:shared', label: 'Shared', authority: 'codegraph', type: 'Feature', etype: 'Feature', properties: { recordKind: 'feature', featureName: 'Shared' } },
        { id: 'file:shared', label: 'shared.ts', authority: 'codegraph', type: 'File', etype: 'File', properties: { recordKind: 'file', filePath: 'client/shared.ts', qualifiedName: 'file:shared', features: ['Shared'] } },
      ],
      edges: [{ id: 'feature-file', source: 'feature:shared', target: 'file:shared', predicate: 'FEATURE_CONTRIBUTION' }],
    };
    const before = structuredClone({ current, code });

    const defaultView = composeVisibleGraphLayers(
      current.thinkgraph,
      current.knowgraph,
      code,
      { ...DEFAULT_GRAPH_LAYER_VISIBILITY },
    );
    expect(defaultView.projection.nodes.map(node => node.label)).toEqual(['Shared']);
    expect(defaultView.codeNodeVariants).toEqual(new Map());
    expect(defaultView.projection.nodes[0].material_code_present).toBe(false);

    const codeOn = composeVisibleGraphLayers(current.thinkgraph, current.knowgraph, code,
      { ...DEFAULT_GRAPH_LAYER_VISIBILITY, codegraph: true });
    expect(codeOn.projection.nodes.map(node => node.id)).toEqual(['codegraph:feature%3Ashared','node-name:Shared']);
    expect(codeOn.codeNodeVariants?.get('node-name:Shared')?.id).toBe('feature:shared');
    expect(codeOn.projection.nodes[1].material_code_present).toBe(true);

    const withCode = composeVisibleGraphLayers(
      current.thinkgraph,
      current.knowgraph,
      code,
      { ...DEFAULT_GRAPH_LAYER_VISIBILITY, codegraph: true },
      'feature:shared',
    );
    const codeVisualId = withCode.visualNodeIdByCodeProviderMember?.get('file:shared');
    expect(codeVisualId).toBe('codegraph:file%3Ashared');
    expect(withCode.visualNodeIdByCodeProviderMember?.has('feature:shared')).toBe(false);
    expect(withCode.projection.nodes.map(node => [node.id, node.label])).toEqual([
      ['codegraph:file%3Ashared', 'shared.ts'],
    ]);
    expect(withCode.projection.nodes[0].properties?.filePath).toBe('client/shared.ts');
    expect(withCode.codeNodeVariants?.has('node-name:Shared')).toBe(false);
    expect(withCode.projection.edges).toEqual([]);
    expect(withCode.nodeVariants.get('node-name:Shared')?.map(item => item.authority)).toEqual(['thinkgraph', 'knowgraph']);

    const withoutThink = composeVisibleGraphLayers(
      current.thinkgraph,
      current.knowgraph,
      code,
      { thinkgraph: false, knowgraph: true, codegraph: true },
    );
    const knowOnlyVisualId = withoutThink.visualNodeIdByProviderMember.get(
      'knowgraph:know-shared',
    );
    expect(withoutThink.nodeVariants.get(knowOnlyVisualId!)?.map(item => item.authority))
      .toEqual(['knowgraph']);
    expect({ current, code }).toEqual(before);
  });

});
