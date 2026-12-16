// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies the shared renderer's click arbitration, joined materials, edge transfer, river routes, and position preservation through its deterministic seam.
 * Entity: ThinkGraph
 * Relationship: This file verifies ThinkGraph nodes and relationships retain their distinct renderer material and semantic edge values.
 * Entity: KnowGraph
 * Relationship: This file verifies KnowGraph nodes and relationships retain their distinct renderer material and authority color.
 * Entity: CodeGraph
 * Relationship: Checks the Code swatch and the mixed Entity rim against the cyber film shared by the planar and depth renderers.
 * Entity: Jev Decisions
 * Relationship: This file verifies persisted Jev relationship strength, distance, and spring values reach the renderer without changing ordinary provider edges.
 */

import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { AGENT_GRAPH_MATERIAL, CODE_GRAPH_MATERIAL, CODE_GRAPH_PALETTE, solarpunkMaterialFields } from './knowledgeGraphProjection';

beforeAll(async () => {
  // The vendored renderer is an IIFE. Importing it installs its public test seam;
  // no graph, provider, or canvas is created by this proof.
  await import('../../vendor/engraphis/engraphis-graph.js');
});

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('Engraphis graph renderer contracts', () => {
  it('keeps the full Engraphis spectrum for agents and the green cyber film for Code', () => {
    const { materialRecipe } = (window as any).EngraphisGraph._internals;
    const film = materialRecipe('cyber', {}, 'theme', CODE_GRAPH_PALETTE.green, CODE_GRAPH_MATERIAL);
    expect(film.fixedPalette.cyan).toBe(CODE_GRAPH_PALETTE.green);
    const agent = materialRecipe('cyber', {}, 'theme', AGENT_GRAPH_MATERIAL.color, AGENT_GRAPH_MATERIAL);
    expect(agent.fixedPalette).toEqual({cyan:'#21dff3', blue:'#367cff', violet:'#8d61ff', magenta:'#ec4fc4', teal:'#4ce4cf'});
    expect(film.fixedPalette).not.toEqual(agent.fixedPalette);
    expect(film.codePresent).toBe(false);
    for (const source of ['think', 'know', 'paired'] as const) {
      const face = solarpunkMaterialFields(source, false, false);
      const plain = materialRecipe('cyber', {}, 'theme', '#ffffff', face);
      const withCode = materialRecipe('cyber', { material_code: CODE_GRAPH_PALETTE.green }, 'theme',
        '#ffffff', { ...face, material_code_present: true });
      expect(plain.codePresent).toBe(false);
      expect(withCode).toMatchObject({ codePresent: true, codeColour: film.identity,
        fixedPalette: plain.fixedPalette, face: plain.face, identity: plain.identity });
    }
  });

  it('fits a graph in a pane narrower than the normal fit padding', () => {
    const { fitScale } = (window as any).EngraphisGraph._internals;
    const graph = { x: [0, 200], y: [0, 100] };
    expect(fitScale(graph, 600, 400, 40)).toBeCloseTo(2.6);
    expect(fitScale(graph, 60, 400, 40)).toBeCloseTo(0.15);
    expect(fitScale(graph, 0, 400, 40)).toBeNull();
  });

  it('softens a Ctrl-wheel pinch and preserves the cursor and ordinary wheel events', () => {
    const { softenTrackpadPinch } = (window as any).EngraphisGraph._internals;
    const host = document.createElement('div');
    const canvas = host.appendChild(document.createElement('canvas'));
    const seen = vi.fn();
    host.addEventListener('wheel', softenTrackpadPinch, true);
    canvas.addEventListener('wheel', seen);

    canvas.dispatchEvent(new WheelEvent('wheel', {
      bubbles: true, cancelable: true, ctrlKey: true, deltaY: 20, clientX: 96, clientY: 42,
    }));
    expect(seen).toHaveBeenCalledTimes(1);
    expect(seen.mock.calls[0][0]).toMatchObject({ ctrlKey: false, deltaY: 40, clientX: 96, clientY: 42 });

    const wheel = new WheelEvent('wheel', { bubbles: true, deltaY: -120 });
    canvas.dispatchEvent(wheel);
    expect(seen).toHaveBeenLastCalledWith(wheel);
  });


  it('keeps category attraction non-radial, reciprocal and independent of file count', () => {
    const internals = (window as any).EngraphisGraph._internals;
    const run = (count: number) => {
      const target: any = { id: 'knowledge', x: 400, y: 0, vx: 0, vy: 0, radius: 10 };
      const files = Array.from({ length: count }, (_, index) => ({
        id: `file-${index}`, authority: 'codegraph', x: 0, y: 0, vx: 0, vy: 0, radius: 4,
        properties: { recordKind: 'file', features: ['Trading'],
          categoryTargets: { Trading: 'knowledge' }, categoryConnections: { Trading: 0 } },
      }));
      const nodes = [...files, target];
      const force = internals.codeCategoryForce(nodes);
      force(1);
      expect(nodes).toHaveLength(count + 1);
      expect(files.every(file => file.vx > 0 && file.vy === 0)).toBe(true);
      expect(target.vx).toBeLessThan(0);
      return { file: files[0].vx, target: target.vx };
    };
    expect(run(20)).toEqual(run(1));
    expect(internals.codeCategoryForce([{ id: 'knowledge', x: 0, y: 0 }])).toBeNull();
  });

  it('sizes code by unique caller count without changing knowledge sizing', () => {
    const { graphNodeRadius } = (window as any).EngraphisGraph._internals;
    const file = (count: number) => ({ authority: 'codegraph', properties: {
      recordKind: 'file', callerFileCount: count,
    } });
    expect(graphNodeRadius(file(12), 5, 0)).toBeGreaterThan(graphNodeRadius(file(2), 5, 1));
    expect(graphNodeRadius(file(2), 10, 0)).toBeCloseTo(2 * graphNodeRadius(file(2), 5, 0));
    expect(graphNodeRadius({}, 5, 0)).toBeCloseTo(1.2375);
  });

  it('resolves node single and double clicks before either callback mutates the canvas', () => {
    vi.useFakeTimers();
    const single = vi.fn();
    const double = vi.fn();
    const arbiter = (window as any).EngraphisGraph._internals
      .createNodeClickArbiter(single, double, 420);
    const center = { id: 'center' };

    arbiter.click(center);
    expect(single).not.toHaveBeenCalled();
    expect(double).not.toHaveBeenCalled();
    arbiter.click(center);
    expect(double).toHaveBeenCalledOnce();
    expect(double).toHaveBeenCalledWith(center);
    vi.advanceTimersByTime(420);
    expect(single).not.toHaveBeenCalled();

    const neighbor = { id: 'neighbor' };
    arbiter.click(neighbor);
    vi.advanceTimersByTime(419);
    expect(single).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(single).toHaveBeenCalledOnce();
    expect(single).toHaveBeenCalledWith(neighbor);
  });

  it('maps current relationship strength to width and preserves non-Jev defaults', () => {
    const internals = (window as any).EngraphisGraph._internals;
    expect(internals.semanticRelationshipStrength({ relationship_strength: 0.82 }))
      .toBeCloseTo(0.82);
    expect(internals.semanticRelationshipWidth({ relationship_strength: 0.82 }, 1))
      .toBeCloseTo(2.295);
    expect(internals.semanticRelationshipWidth({ relationship_strength: 0.82 }, 1, true, true))
      .toBeCloseTo(3.9015);
    expect(internals.semanticRelationshipWidth({
      relationship_strength: 0.82, visual_width: 1.6,
    }, 1)).toBeCloseTo(1.6);
    expect(internals.semanticRelationshipWidth({
      relationship_strength: 0.82, visual_width: 1.6,
    }, 0.75)).toBeCloseTo(1.2);
    expect(internals.semanticRelationshipWidth({
      relationship_strength: 0.8, visual_width: 1.8,
    }, 0.6)).toBeCloseTo(1.08);
    expect(internals.semanticRelationshipWidth({ weight: 9 }, 1)).toBeNull();
  });

  it('uses the persisted preferred distance and spring strength only when supplied', () => {
    const internals = (window as any).EngraphisGraph._internals;
    const edge = { rest_length: 16.16, spring_strength: 0.1744 };
    expect(internals.semanticRelationshipDistance(edge, 30)).toBeCloseTo(16.16);
    expect(internals.semanticRelationshipSpring(edge, 0.5)).toBeCloseTo(0.1744);
    expect(internals.semanticRelationshipDistance({}, 30)).toBe(30);
    expect(internals.semanticRelationshipSpring({}, 0.5)).toBe(0.5);
  });

  it('moves only the semantic output bound and maps importance to the displayed radius', () => {
    const { graphNodeRadius, semanticRelationshipWidth, semanticRelationshipDistance } = (window as any).EngraphisGraph._internals;
    const edge = { relationship_strength: 0.5, visual_width: 1.6, semantic_width_bounds: [0.35, 2.85],
      rest_length: 32, semantic_distance_bounds: [14, 38] };
    expect(semanticRelationshipWidth(edge, 0.5)).toBeCloseTo(0.975);
    expect(semanticRelationshipDistance(edge, 20, 20)).toBe(32);
    expect(semanticRelationshipDistance(edge, 28, 20)).toBe(38);
    expect(graphNodeRadius({ nodeImportance: { value: 0 } }, 5, 1)).toBe(2.5);
    expect(graphNodeRadius({ nodeImportance: { value: 1 } }, 5, 0)).toBe(7);
    expect(graphNodeRadius({ nodeImportance: { value: 1 } }, 8, 0)).toBe(10);
  });

  it('shortens crowded knowledge labels for display without changing the full name', () => {
    const { fitEntityLabels } = (window as any).EngraphisGraph._internals;
    const full = 'AST SpaceMobile investment evidence';
    const labels = [
      { x: 8, y: 24, text: 'Other', isHilite: false, rank: 0 },
      { x: 8, y: 24, text: full, isHilite: true, rank: 2 },
      { x: 12, y: 57, text: 'RDW', isHilite: false, rank: 1 },
      { x: 10, y: 180, text: 'Off screen', isHilite: false, rank: 3 },
    ];
    const fitted = fitEntityLabels(labels, (x: number, y: number) => ({ x, y }),
      (text: string) => text.length * 5, 135, 100, 12);
    expect(fitted.map((label: { text: string }) => label.text)).toEqual(['AST Spac…', 'RDW']);
    expect(labels[1].text).toBe(full);
  });

  it('puts focused neighbors on free rows without moving nodes in either view', () => {
    const { fitEntityLabels } = (window as any).EngraphisGraph._internals;
    const labels = ['Channel breakout', 'Channel reentry', 'Channel exit'].map((text, rank) =>
      ({ x: 238, y: 60, r: 4, text, isHilite: rank === 0, rank, focused: true }));
    for (const planar of [true, false]) {
      const result = fitEntityLabels(labels, (x: number, y: number) => ({ x, y }),
        (text: string) => text.length * 6, 244, 120, 16, 1, [], planar);
      expect(result.map((r: {text: string}) => r.text)).toEqual(labels.map(r => r.text));
      expect(new Set(result.map((r: {y: number}) => r.y)).size).toBe(3);
      expect(labels.every(r => r.x === 238 && r.y === 60)).toBe(true);
    }
  });

  it('retains pre-Magnetic right-only label placement in the 2D working scene', () => {
    const { fitEntityLabels } = (window as any).EngraphisGraph._internals;
    const labels = [{ x: 132, y: 30, r: 4, text: 'Right edge', isHilite: false, rank: 0 }];
    const project = (x: number, y: number) => ({ x, y });
    const measure = (text: string) => text.length * 5;
    expect(fitEntityLabels(labels, project, measure, 135, 100, 12, 1, [], true)).toEqual([]);
    expect(fitEntityLabels(labels, project, measure, 135, 100, 12)).toHaveLength(1);
  });

  it('places readable upper and lower arcs for focused names without moving their subjects', () => {
    const {fitEntityLabels}=(window as any).EngraphisGraph;
    const nodes=['Alpha','Beta'].map((text,i)=>({x:111.6,y:80,r:10,text,rank:i,focused:true,isHilite:!i}));
    const fitted=fitEntityLabels(nodes,(x:number,y:number)=>({x,y}),(s:string)=>6*s.length,200,160,14);
    expect(fitted.map((label:{arc:{side:number}})=>label.arc.side)).toEqual([1,-1]);
    expect(fitted[0].x).toBeCloseTo(100);
    expect(fitted[0].y).toBeLessThan(70);
    expect(fitted[1].y).toBeGreaterThan(90);
  });

  it('shares a curve guide between nearby real community links without changing their endpoints', () => {
    const { relationshipRiverGuides, relationshipRiverCurvature } = (window as any).EngraphisGraph._internals;
    const a = { id: 'A', x: -50, y: 0, community_id: 'west' };
    const b = { id: 'B', x: 50, y: 0, community_id: 'east' };
    const c = { id: 'C', x: -50, y: 15, community_id: 'west' };
    const d = { id: 'D', x: 50, y: 15, community_id: 'east' };
    const e = { id: 'E', x: -10, y: 45, community_id: 'other' };
    const f = { id: 'F', x: -10, y: -45, community_id: 'other' };
    const first = { id: 'ab', source: a, target: b };
    const second = { id: 'cd', source: c, target: d };
    const unrelated = { id: 'ef', source: e, target: f };
    const routes = new Map<string, string>();
    const guides = relationshipRiverGuides([a, b, c, d, e, f], [first, second, unrelated], routes);
    expect(relationshipRiverCurvature(first, guides.get('ab'))).toBeCloseTo(-0.174);
    expect(relationshipRiverCurvature(second, guides.get('cd'))).toBeCloseTo(0.174);
    expect(guides.has('ef')).toBe(false);
    expect(routes.get('ab')).toBe(routes.get('cd'));
    expect(routes.has('ef')).toBe(false);
    expect(first).toEqual({ id: 'ab', source: a, target: b });
  });

  it.each([
    ['THINK_MATERIAL', 'think', 'rgb(110,95,174)', 'rgb(99,199,154)', false],
    ['KNOW_MATERIAL', 'know', 'rgb(242,166,74)', 'rgb(242,209,107)', false],
    ['PAIRED_SOLARPUNK_MATERIAL', 'paired', 'rgb(11,14,18)', 'rgb(11,14,18)', true],
  ])('builds the %s renderer recipe from canonical node colors', (
    materialRole,
    modality,
    dominant,
    secondaryAccent,
    splitSurface,
  ) => {
    const internals = (window as any).EngraphisGraph._internals;
    const recipe = internals.solarpunkMaterialRecipe({
      material_kind: 'solarpunk',
      material_role: materialRole,
      material_blue: '#6E5FAE',
      material_orange: '#F2A64A',
      material_surface: '#0B0E12',
    }, {}, '#ffffff');

    expect(recipe).toMatchObject({
      family: 'solarpunk',
      materialRole,
      modality,
      materialBlue: 'rgb(110,95,174)',
      materialOrange: 'rgb(242,166,74)',
      materialSurface: 'rgb(11,14,18)',
      dominant,
      secondaryAccent,
      splitSurface,
    });
  });

  it('keeps authority color and secondary material accent distinct', () => {
    const internals = (window as any).EngraphisGraph._internals;
    const base = {
      material_kind: 'solarpunk',
      material_blue: '#4FA2AD',
      material_orange: '#F2A64A',
      material_surface: '#0B0E12',
    };
    const think = internals.solarpunkMaterialRecipe({
      ...base, material_role: 'THINK_MATERIAL', material_think_active: true,
    }, {}, '#ffffff');
    const know = internals.solarpunkMaterialRecipe({
      ...base, material_role: 'KNOW_MATERIAL', material_know_active: true,
    }, {}, '#ffffff');
    const paired = internals.solarpunkMaterialRecipe({
      ...base, material_role: 'PAIRED_SOLARPUNK_MATERIAL',
      material_think_active: true, material_know_active: true,
    }, {}, '#ffffff');

    expect(think).toMatchObject({
      modality: 'think', dominant: 'rgb(79,162,173)',
      secondaryAccent: 'rgb(99,199,154)',
      activityEmphasis: 'rgb(184,166,255)',
      solarRim: 'rgb(184,166,255)',
    });
    expect(think.secondaryAccent).not.toBe(think.materialOrange);
    expect(know).toMatchObject({
      modality: 'know', dominant: 'rgb(242,166,74)',
      secondaryAccent: 'rgb(242,209,107)',
      activityEmphasis: 'rgb(184,166,255)',
      solarRim: 'rgb(184,166,255)',
    });
    expect(know.secondaryAccent).not.toBe(know.materialBlue);
    expect(paired).toMatchObject({
      modality: 'paired', materialBlue: 'rgb(79,162,173)',
      materialOrange: 'rgb(242,166,74)', splitSurface: true,
    });
  });

  it('paints joined Solarpunk material as separate purple and orange halves', () => {
    const internals = (window as any).EngraphisGraph._internals;
    const base = {
      material_kind: 'solarpunk',
      material_role: 'PAIRED_SOLARPUNK_MATERIAL',
      material_blue: '#6E5FAE',
      material_orange: '#F2A64A',
      material_surface: '#0B0E12',
    };
    const resting = internals.solarpunkMaterialRecipe(base, {}, '#ffffff');
    const activated = internals.solarpunkMaterialRecipe({
      ...base,
      material_think_active: true,
      material_know_active: true,
    }, {}, '#ffffff');
    expect(resting).toMatchObject({
      modality: 'paired',
      surfaceModel: 'split-bicolor-gloss',
      dualBloom: true,
      splitSurface: true,
      innerLight: 'rgb(110,95,174)',
      solarRim: 'rgb(242,166,74)',
    });
    const splitFills: string[] = [];
    const context: any = {
      beginPath: vi.fn(), arc: vi.fn(), clip: vi.fn(), fill: vi.fn(), stroke: vi.fn(),
      save: vi.fn(), restore: vi.fn(),
      fillRect: vi.fn(function (this: any) { splitFills.push(this.fillStyle); }),
      fillStyle: '', strokeStyle: '', lineWidth: 1,
    };
    internals.paintMaterialDirect(context, 0, 0, 10, resting, 'signature');
    expect(splitFills).toEqual(['rgb(110,95,174)', 'rgb(242,166,74)']);
    expect(activated.activeExposure).toBeGreaterThan(resting.activeExposure);
    expect(internals.solarpunkMaterialRecipe({
      ...base,
      material_kind: 'ordinary',
    }, {}, '#ffffff')).toBeNull();
  });

  it('keeps blue/orange materials, adds a violet Code ring, and paints an iridescent Solarpunk rim with face arcs', () => {
    const internals = (window as any).EngraphisGraph._internals;
    const node = { material_kind: 'joined-cyber', material_role: 'PAIRED_CYBER_MATERIAL',
      material_blue: '#4FA2AD', material_orange: '#F2A64A' };
    const plain = internals.materialRecipe('cyber', {}, 'theme', '#ffffff', node);
    const code = internals.materialRecipe('cyber', {}, 'theme', '#ffffff', { ...node, material_code_present: true });
    expect(code).toMatchObject({ fixedPalette: plain.fixedPalette,
      codePresent: true, codeColour: 'rgb(141,97,255)' });
    expect(plain.codePresent).toBe(false);
    expect(code.identityKey).toBe(plain.identityKey);
    expect(code.face).toBe(plain.face);
    const conic = vi.fn(() => ({ addColorStop: vi.fn() }));
    const strokes: string[] = [];
    const context: any = { beginPath: vi.fn(), arc: vi.fn(), clip: vi.fn(), fill: vi.fn(),
      save: vi.fn(), restore: vi.fn(), fillRect: vi.fn(),
      createConicGradient: conic, createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
      stroke: vi.fn(function (this: any) { strokes.push(String(this.strokeStyle)); }),
      fillStyle: '', strokeStyle: '', lineWidth: 1 };
    internals.paintMaterialDirect(context, 0, 0, 10, code, 'full');
    expect(conic).toHaveBeenCalled();
    expect(context.arc.mock.calls.filter((call: number[]) => call[3] === -2.88 && call[4] === 0.72))
      .toHaveLength(13);
    expect(strokes.at(-1)).toBe('rgba(141,97,255,0.88)');
  });

  it('tints a joined WebGL face with amber while preserving the cool edge and face arcs', () => {
    const films: string[][] = [];
    const outlines: { color: CanvasRenderingContext2D['strokeStyle']; width: number }[] = [];
    const context = {
      beginPath: vi.fn(), arc: vi.fn(), clip: vi.fn(), fill: vi.fn(),
      stroke: vi.fn(function (this: CanvasRenderingContext2D) {
        outlines.push({ color: this.strokeStyle, width: this.lineWidth });
      }),
      save: vi.fn(), restore: vi.fn(), fillRect: vi.fn(),
      createConicGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
      createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
      createLinearGradient: vi.fn(() => {
        const stops: string[] = [];
        films.push(stops);
        return { addColorStop: (_offset: number, color: string) => stops.push(color) };
      }),
    } as unknown as CanvasRenderingContext2D;

    expect(window.EngraphisGraph.paintKnowledgeMaterial(context, 64, 64, 52, {
      id: 'joined-test', label: 'Joined material',
      material_kind: 'joined-cyber', material_role: 'PAIRED_CYBER_MATERIAL',
      material_blue: '#4FA2AD', material_orange: '#F2A64A',
    })).toBe(true);
    expect(context.fillRect).not.toHaveBeenCalled();
    expect(films[0][0]).toBe('rgb(125,163,145)');
    expect(films[0]).not.toContain('rgb(242,166,74)');
    expect(context.createConicGradient).toHaveBeenCalled();
    expect(context.arc).toHaveBeenCalledWith(64, 64, expect.any(Number), -2.88, 0.72);
    expect(outlines.slice(-2)).toEqual([
      { color: 'rgba(242,166,74,0.68)', width: 52 * 0.038 },
      { color: 'rgba(79,162,173,0.65)', width: 52 * 0.021 },
    ]);
  });

  it('uses the supplied authority relationship colors without changing predicates', () => {
    const internals = (window as any).EngraphisGraph._internals;
    for (const edge of [
      { material_kind: 'solarpunk', material_color: '#4FA2AD',
        material_authority: 'thinkgraph', predicate: 'DEPENDS_ON' },
      { material_kind: 'solarpunk', material_color: '#F2A64A',
        material_authority: 'knowgraph', predicate: 'SOURCED_BY' },
    ]) {
      expect(internals.solarpunkLinkColour(edge, true, false))
        .toBe(edge.material_authority === 'knowgraph'
          ? 'rgba(242,166,74,0.4)'
          : 'rgba(79,162,173,0.4)');
    }
    expect(internals.solarpunkLinkColour({ material_kind: 'ordinary' }, true, false))
      .toBeNull();
  });

  it('keeps the Cyberpunk recipe unchanged while Joined substitutes only its node palette', () => {
    const internals = (window as any).EngraphisGraph._internals;
    const ordinary = internals.materialRecipe('cyber', {}, 'theme', '#ffffff');
    expect(ordinary).toMatchObject({
      family: 'iridescent-pvd',
      fixedPalette: {
        cyan: '#21dff3', blue: '#367cff', violet: '#8d61ff',
        magenta: '#ec4fc4', teal: '#4ce4cf',
      },
    });

    const think = internals.materialRecipe('cyber', {}, 'theme', '#ffffff', {
      material_kind: 'joined-cyber', material_role: 'THINK_MATERIAL',
      material_blue: '#4FA2AD', material_orange: '#F2A64A',
    });
    const know = internals.materialRecipe('cyber', {}, 'theme', '#ffffff', {
      material_kind: 'joined-cyber', material_role: 'KNOW_MATERIAL',
      material_blue: '#4FA2AD', material_orange: '#F2A64A',
    });
    const code = internals.materialRecipe('cyber', {}, 'theme', '#ffffff', {
      authority: 'codegraph', properties: { recordKind: 'file' },
    });
    const paired = internals.materialRecipe('cyber', {}, 'theme', '#ffffff', {
      material_kind: 'joined-cyber', material_role: 'PAIRED_CYBER_MATERIAL',
      material_blue: '#4FA2AD', material_orange: '#F2A64A',
    });

    expect(think).toMatchObject({
      family: ordinary.family,
      fixedPalette: {
        cyan: '#4FA2AD', blue: '#4FA2AD', violet: '#4FA2AD',
        magenta: '#4FA2AD', teal: '#4FA2AD',
      },
    });
    expect(know).toMatchObject({
      family: ordinary.family,
      fixedPalette: {
        cyan: '#F2A64A', blue: '#F2A64A', violet: '#F2A64A',
        magenta: '#F2A64A', teal: '#F2A64A',
      },
    });
    expect(code).toMatchObject({
      family: ordinary.family,
      fixedPalette: ordinary.fixedPalette,
    });
    expect(paired.family).toBe(ordinary.family);
    expect(paired.fixedPalette).toMatchObject({
      cyan: '#4FA2AD', blue: '#4FA2AD', magenta: '#F2A64A', teal: '#4FA2AD',
    });
    expect(paired.fixedPalette.violet).not.toBe(ordinary.fixedPalette.violet);
  });

  it('keeps established coordinates across graph revisions without overwriting graph fields', () => {
    const internals = (window as any).EngraphisGraph._internals;
    const refreshed = internals.preserveRefreshPosition(
      { id: 'a', x: 12, y: -4, vx: 0.25, vy: -0.5, oldOnly: true },
      { id: 'a', x: 100, y: 200, label: 'updated', local_resettle: true },
    );
    expect(refreshed).toMatchObject({
      id: 'a', x: 12, y: -4, vx: 0.25, vy: -0.5,
      label: 'updated', local_resettle: true,
    });
    expect(refreshed.oldOnly).toBeUndefined();
  });
});
