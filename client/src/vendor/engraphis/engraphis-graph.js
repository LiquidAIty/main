/* Engraphis knowledge graph — the dashboard's opt-in force-graph engine.
   Restores the shipped behaviour: GRAPH_PRESETS, GSTYLE render modes (cyber/galaxy/solar/classic),
   STYLE_PAL / STYLE_LAYERS / STYLE_BG, COMMUNITY_PALS, GRAPH_HEAT, colour-by community/type/connections,
   GRAPH_PALETTES with per-entity-type overrides, d3 force wiring, directional particles, label ranking,
   hover neighbourhood highlight, freeze, fit and reheat. Values copied from dashboard.js.

   The public graph endpoint calls its fields `label`, `from` and `to`; the engine also
   accepts the renderer-friendly `name`, `source` and `target` aliases so it can be used
   with both the dashboard adapter and standalone scene payloads. */
(function () {
  const NODE_DOUBLE_CLICK_WINDOW_MS = 420;
  function createNodeClickArbiter(onNodeClick, onNodeDoubleClick,
    windowMs = NODE_DOUBLE_CLICK_WINDOW_MS) {
    let timer = 0, pending = null;
    const cancel = () => {
      clearTimeout(timer);
      timer = 0;
      pending = null;
    };
    const click = node => {
      if (!onNodeDoubleClick) {
        if (onNodeClick) onNodeClick(node);
        return;
      }
      if (pending && String(pending.id) === String(node.id)) {
        cancel();
        onNodeDoubleClick(node);
        return;
      }
      if (pending && onNodeClick) onNodeClick(pending);
      cancel();
      pending = node;
      timer = setTimeout(() => {
        const selected = pending;
        timer = 0;
        pending = null;
        if (selected && onNodeClick) onNodeClick(selected);
      }, windowMs);
    };
    return { click, cancel };
  }
  const PRESETS = {
    original: { label: 'Original force', repel: 120, link: 30, gravity: 14, font: 13, size: 5, linkw: 1, labelDensity: 40, curve: 0, particles: 0 },
    compact: { label: 'Compact clusters', repel: 42, link: 20, gravity: 26, font: 12, size: 5, linkw: 0.7, labelDensity: 30, curve: 0.08, particles: 0 },
    communities: { label: 'Community islands', repel: 48, link: 16, gravity: 48, font: 12, size: 5, linkw: 0.72, labelDensity: 24, curve: 0.12, particles: 0 },
    radial: { label: 'Radial orbit', repel: 68, link: 26, gravity: 12, font: 13, size: 5, linkw: 0.75, labelDensity: 55, curve: 0.22, particles: 0 },
    constellation: { label: 'Constellation flow', repel: 34, link: 16, gravity: 38, font: 12, size: 5, linkw: 0.65, labelDensity: 35, curve: 0.32, particles: 2 },
    custom: { label: 'Custom tuning', curve: 0.1, particles: 0 }
  };

  const STYLE_PAL = {
    solar: { person_or_concept: '#ffb454', mention: '#3fd2c7', hashtag: '#ffd68a', email: '#8ea8ff', organization: '#5b9bff', location: '#ff8f6b' },
    cyber: { person_or_concept: '#ff3ea5', mention: '#b6ff3c', hashtag: '#ffe14d', email: '#8b7bff', organization: '#22e0ff', location: '#ff5c7a' }
  };
  const STYLE_LAYERS = {
    classic: { temporal: '#6f9fd8', entity: '#5aafb3', causal: '#d7a84b', semantic: '#8c83e8' },
    solar: { temporal: '#5b9bff', entity: '#3fd2c7', causal: '#ffb454', semantic: '#ffd68a' },
    cyber: { temporal: '#22e0ff', entity: '#b6ff3c', causal: '#ffe14d', semantic: '#ff3ea5' }
  };
  /* The per-style pane backgrounds are NOT defined here. `style-src-attr 'none'` forbids
     writing them onto the element, so dashboard.css owns them behind
     `#graph-net[data-graph-style="galaxy|solar|cyber"]` and this file only sets that
     attribute. Keeping a second copy of the gradients in JS would be dead drift. */
  const PALETTES = {
    theme: null,
    aurora: { person_or_concept: '#8b7cf6', mention: '#2dd4bf', hashtag: '#fbbf24', email: '#60a5fa', organization: '#f472b6', location: '#a3e635' },
    ocean: { person_or_concept: '#38bdf8', mention: '#2dd4bf', hashtag: '#facc15', email: '#818cf8', organization: '#22d3ee', location: '#34d399' },
    ember: { person_or_concept: '#f97316', mention: '#fb7185', hashtag: '#facc15', email: '#a78bfa', organization: '#ef4444', location: '#84cc16' },
    contrast: { person_or_concept: '#0072b2', mention: '#009e73', hashtag: '#e69f00', email: '#56b4e9', organization: '#cc79a7', location: '#d55e00' }
  };
  const THEME_ETYPE = { person_or_concept: '#8c83e8', mention: '#5aafb3', hashtag: '#d7a84b', email: '#6f9fd8', organization: '#58b882', location: '#df7478' };
  /* Community colour is the *palette slot*, not the node: `nodeColor` indexes this by the
     community id, and communities are numbered by size (largest == 0). The legend beside the
     canvas paints its swatches from `.graph-cluster-N` in dashboard.css, which encodes the
     Cyber palette — the default style — slot for slot. These arrays must therefore stay
     byte-identical to `COMMUNITY_PALS` in dashboard.js, or "Cluster 1" gets one colour in the
     legend and another on the canvas. Ordering is load-bearing; this is not free-choice art. */
  const COMMUNITY_PALS = {
    classic: ['#8c83e8', '#5aafb3', '#d7a84b', '#6f9fd8', '#58b882', '#df7478', '#b07de0', '#4fb0a0', '#e0894a', '#7c9be0', '#e06a9a', '#9ac25a'],
    solar: ['#ffb454', '#5b9bff', '#3fd2c7', '#ffd68a', '#ff8f6b', '#8ea8ff', '#ffc24a', '#6ac0d0', '#ff9f7a', '#7ab0ff', '#e0b050', '#5fd0b0'],
    cyber: ['#22e0ff', '#ff3ea5', '#b6ff3c', '#ffe14d', '#8b7bff', '#ff5c7a', '#3affd0', '#ff7be0', '#7affea', '#c0ff4a', '#5c9bff', '#ff9b3c']
  };
  const GRAPH_HEAT = ['#3f7bff', '#6a5cff', '#a24bff', '#e0479f', '#ff6b6b', '#ffc23d'];

  /* Flow particles are per *relation*, and force-graph advances every one of them on every
     frame — three particles on a few thousand relations is tens of thousands of animated
     objects and a canvas that stops responding. The classic renderer already refuses to draw
     them past this many links (`data.links.length>800` in dashboard.js's graphRender); the
     opt-in engine uses the same cutoff rather than inventing a second large-graph signal. */
  const PARTICLE_LINK_LIMIT = 800;

  /* The classic renderer's large-graph signal (`GPERF` in dashboard.js, set from the rendered
     data as `nodes>600 || links>2400`). Past it the classic path drops the galaxy starfield
     outright — `if(GPERF.large)return` in graphStyleBackground — because repainting 110 stars
     plus every node and link on every frame is what makes a big store unusable. The opt-in
     engine reuses the same thresholds rather than inventing a second signal. */
  const LARGE_NODE_LIMIT = 600;
  const LARGE_LINK_LIMIT = 2400;

  /* "Show all nodes" may return twenty thousand entities. A D3 simulation for even a
     few thousand of them monopolises the main thread long enough to make the Ledger feel
     hung, irrespective of its eventual tick/cooldown limit. Keep live centre gravity for
     overview-sized full graphs only; anything beyond the same large-graph cut-off as the
     classic renderer uses the centred deterministic layout below. That preserves every node,
     makes the gravity control compact/expand the layout, and leaves the UI responsive. */
  const FULL_FORCE_NODE_LIMIT = LARGE_NODE_LIMIT;
  const FULL_FORCE_LINK_LIMIT = LARGE_LINK_LIMIT;

  /* `zoomToFit()` derives its bounds from force-graph's default node geometry rather than
     our custom canvas radius. A compact, nearly-linear graph can therefore produce a 10×+
     fit zoom even though its rendered nodes already fill the canvas. At that scale a normal
     drag maps to a tiny world-space movement and reheating makes the rest of the layout look
     like it is racing away. Keep auto-fit useful without letting its scale become unstable. */
  const MAX_AUTO_FIT_ZOOM = 4;
  const MIN_ZOOM_FIT_FRACTION = 1 / 3;

  function fitScale(bbox, width, height, padding) {
    if (!bbox || !bbox.x || !bbox.y || !Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return null;
    const xSpan = bbox.x[1] - bbox.x[0], ySpan = bbox.y[1] - bbox.y[0];
    if (!Number.isFinite(xSpan) || !Number.isFinite(ySpan)) return null;
    const inset = Math.min(padding, width / 4, height / 4);
    return Math.min(MAX_AUTO_FIT_ZOOM,
      (width - 2 * inset) / Math.max(xSpan, 1e-12),
      (height - 2 * inset) / Math.max(ySpan, 1e-12));
  }

  function softenTrackpadPinch(event) {
    if (!event.ctrlKey || event.deltaMode !== 0 || !Number.isFinite(event.deltaY) || event.deltaY === 0) return;
    event.preventDefault();
    event.stopPropagation();
    // D3 applies a 10x multiplier to Ctrl-wheel. Forward a smaller wheel step at the same cursor.
    event.target.dispatchEvent(new WheelEvent('wheel', {
      bubbles: true, cancelable: true,
      clientX: event.clientX, clientY: event.clientY,
      deltaY: Math.max(-120, Math.min(120, 2 * event.deltaY)),
    }));
  }

  const SETTINGS_ALPHA_TARGET = 0.12;
  const ALPHA_TARGET_HOLD_MS = 180;

  const MIN_NODE_SPEED = 8;
  const MAX_NODE_SPEED = 48;

  /* The classic renderer's *dense* signal (`GPERF.dense`, `links>1500` in dashboard.js). Past
     it the classic path turns off the two per-edge costs that scale with the link count and
     buy nothing at that density: link curvature (a quadratic bezier per relation instead of a
     straight line) and the directional arrowhead (a filled triangle per relation, recomputed
     every frame). Relation labels get the same treatment unless one node is highlighted. Same
     thresholds and same behaviour here — a second signal would only drift. */
  const DENSE_LINK_LIMIT = 1500;

  /* Relation labels are the noisiest layer on the canvas, so — exactly as the classic
     `linkCanvasObject` does — they only appear once the user has zoomed in past this scale. */
  const LINK_LABEL_MIN_SCALE = 2.4;

  function hasOwn(value, key) {
    return value != null && Object.prototype.hasOwnProperty.call(value, key);
  }
  function idOf(value) { return value && typeof value === 'object' ? value.id : value; }
  function nodeName(node) {
    if (node === undefined || node === null) return '';
    if (typeof node !== 'object' && typeof node !== 'function') return String(node);
    return String(node.name || node.label || node.id || '');
  }
  function showRelationLabel(label) {
    return Boolean(label) && String(label).toLowerCase() !== 'co_occurs';
  }
  /* Replace force-graph's round flow particles with a small directional glyph. The vendor
     callback supplies the particle's current position and its link; the context already has
     the resolved particle colour, so this only changes the silhouette and orientation. */
  function paintFlowArrow(x, y, link, ctx, globalScale) {
    const source = link && link.source;
    const target = link && link.target;
    if (!source || !target || !Number.isFinite(source.x) || !Number.isFinite(target.x)) return;
    const dx = target.x - source.x;
    const dy = target.y - source.y;
    if (!dx && !dy) return;
    const size = 1 / Math.sqrt(Math.max(0.01, Number(globalScale) || 1));
    const angle = Math.atan2(dy, dx);
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(angle);
    ctx.beginPath();
    ctx.moveTo(size * 0.55, 0);
    ctx.lineTo(-size * 0.45, size * 0.32);
    ctx.lineTo(-size * 0.45, -size * 0.32);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
  function explicitVisualSizeWeight(node) {
    const value = Number(node && node.visual_size_weight);
    return Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : null;
  }
  function linearVisualNodeRadius(base, weight) {
    const size = Number.isFinite(+base) && +base > 0 ? +base : 3;
    const minimum = Math.max(0.8, size * 0.35);
    const maximum = Math.max(minimum, size * 1.1);
    return minimum + (maximum - minimum) * weight;
  }
  /* Attached words own the small-node scale. Jev can only augment that size by
     up to 50%, within the same bounds; material, degree and mass cannot replace it. */
  function graphNodeRadius(node, base, metric) {
    const size = Number.isFinite(+base) && +base > 0 ? +base : 3;
    const importance = node && node.nodeImportance && node.nodeImportance.value;
    if (Number.isFinite(importance)) {
      return 2.5 + (Math.max(2.5, size + 2) - 2.5) * Math.max(0, Math.min(1, importance));
    }
    const wordWeight = explicitVisualSizeWeight(node);
    if (wordWeight !== null || (node && ['thinkgraph', 'knowgraph', 'joined', 'engraphis'].includes(node.authority))) {
      const minimum = linearVisualNodeRadius(size, 0);
      const wordRadius = linearVisualNodeRadius(size, wordWeight === null ? 0 : wordWeight);
      const words = Number(node && node.properties && node.properties.attachedWordCount);
      if (!Number.isFinite(words) || words <= 0) return minimum;
      const suppliedJev = Number(node.visual_jev_weight);
      const jevWeight = Number.isFinite(suppliedJev) ? Math.max(0, Math.min(1, suppliedJev)) : 0;
      return Math.min(linearVisualNodeRadius(size, 1), wordRadius * (1 + jevWeight / 2));
    }
    if (node && node.authority === 'codegraph'
      && typeof node.visual_radius === 'number' && Number.isFinite(node.visual_radius)
      && node.visual_radius > 0) {
      return (size / 5) * Math.min(64, node.visual_radius);
    }
    if (node && node.authority === 'codegraph' && node.properties?.recordKind === 'file') {
      return (size / 5) * (1.4 + 0.7 * Math.log1p(Math.max(0, Number(node.properties.callerFileCount) || 0)));
    }
    if (node && node.cluster) {
      const members = Math.max(1, Number(node.members) || 1);
      const radius = size * 0.45 * (1.4 + Math.min(3, Math.sqrt(members) * 0.7));
      return Math.max(2, Math.min(size * 2.7, radius));
    }
    const normalized = Math.max(0, Math.min(1, Number(metric) || 0));
    const radius = size * 0.45 * (0.55 + Math.min(1.6, normalized * 1.9));
    return Math.max(0.8, Math.min(size * 1.1, radius));
  }
  // Annotation categories influence layout only. No category bodies or synthetic links enter
  // the graph. Moving the category centre toward a real Entity translates its files together;
  // local CBM connectivity, rather than equal spokes, supplies the weaker inward preference.
  function codeCategoryForce(nodes) {
    const byId = new Map(nodes.map(node => [node.id, node]));
    const codeFiles = nodes.filter(node => node.authority === 'codegraph' && node.properties?.recordKind === 'file');
    const categories = new Map();
    nodes.forEach(node => {
      if (node.authority !== 'codegraph' || node.properties?.recordKind !== 'file') return;
      const names = Array.isArray(node.properties.features) ? [...new Set(node.properties.features)] : [];
      names.forEach(name => {
        if (typeof name !== 'string') return;
        if (!categories.has(name)) categories.set(name, []);
        categories.get(name).push({ node, shares: names.length });
      });
    });
    if (!codeFiles.length) return null;
    return alpha => {
      categories.forEach((entries, name) => {
        const members = entries.filter(({ node }) => Number.isFinite(node.x) && Number.isFinite(node.y));
        if (!members.length) return;
        const cx = members.reduce((sum, { node }) => sum + node.x, 0) / members.length;
        const cy = members.reduce((sum, { node }) => sum + node.y, 0) / members.length;
        const spread = Math.sqrt(members.reduce((sum, { node }) =>
          sum + (node.x - cx) ** 2 + (node.y - cy) ** 2, 0) / members.length);
        const spacing = members.reduce((sum, { node }) => sum + (node.radius || 4), 0) / members.length;
        const targetId = members[0].node.properties.categoryTargets?.[name];
        const target = targetId ? byId.get(targetId) : null;
        let moveX = 0, moveY = 0;
        if (target && Number.isFinite(target.x) && Number.isFinite(target.y)) {
          const dx = target.x - cx, dy = target.y - cy;
          const distance = Math.hypot(dx, dy);
          const rest = (target.radius || 4) + spread + spacing * 2 + 24;
          if (distance > 1e-6) {
            const pull = (distance - rest) * 0.008 * alpha / distance;
            moveX = dx * pull; moveY = dy * pull;
            if (target.fx == null && target.fy == null) {
              target.vx = (target.vx || 0) - moveX;
              target.vy = (target.vy || 0) - moveY;
            }
          }
        }
        members.forEach(({ node, shares }) => {
          if (node.fx != null || node.fy != null) return;
          const degree = Math.max(0, Number(node.properties.categoryConnections?.[name]) || 0);
          const dx = cx - node.x, dy = cy - node.y, distance = Math.hypot(dx, dy);
          const rest = (node.radius || 4) + spacing + spread / (1 + Math.log1p(degree));
          const pull = degree && distance > rest
            ? (distance - rest) / distance * 0.012 * alpha : 0;
          node.vx = (node.vx || 0) + (moveX + dx * pull) / shares;
          node.vy = (node.vy || 0) + (moveY + dy * pull) / shares;
        });
      });
      codeFiles.forEach(node => {
        if (node.fx != null || node.fy != null) return;
        node.vx = (node.vx || 0) * 0.82;
        node.vy = (node.vy || 0) * 0.82;
      });
    };
  }

  function finitePositive(value, fallback, ceiling) {
    const number = Number(value);
    if (!Number.isFinite(number) || number <= 0) return fallback;
    return Math.min(number, ceiling === undefined ? Number.MAX_VALUE : ceiling);
  }
  function communityKey(node) {
    if (node && node.community_id !== undefined && node.community_id !== null) {
      return String(node.community_id);
    }
    return String(node && node.community !== undefined && node.community !== null
      ? node.community : 0);
  }
  function relationshipRiverGuides(nodes, links, selectedRoutes) {
    const byId = new Map(nodes.map(node => [node.id, node]));
    const groups = new Map();
    const routeByLink = new Map();
    const add = (key, link) => {
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(link);
    };
    for (const link of links) {
      if (link.ghost || link.suggested) continue;
      const from = byId.get(linkEndpoint(link, 'source')), to = byId.get(linkEndpoint(link, 'target'));
      if (!from || !to || from === to || from.layout_anchor || to.layout_anchor) continue;
      const members = [communityKey(from), communityKey(to)];
      const corridor = members[0] !== members[1] ? JSON.stringify(['community', ...members.sort()]) : null;
      const hubs = [from.id, to.id].map(id => JSON.stringify(['entity', id]));
      const segment = { id: String(link.id), source: from, target: to };
      if (corridor) add(corridor, segment);
      hubs.forEach(hub => add(hub, segment));
      routeByLink.set(segment.id, [corridor, ...hubs]);
    }
    return new Map([...routeByLink].flatMap(([id, routes]) => {
      const route = routes.find(key => groups.get(key)?.length >= 2);
      if (!route) return [];
      if (selectedRoutes) selectedRoutes.set(id, route);
      const peers = groups.get(route).slice(0, 10).filter(peer => peer.id !== id);
      return [[id, peers]];
    }));
  }
  function relationshipRiverCurvature(link, peers) {
    const { source: from, target: to } = link;
    if (!from || !to || !peers?.length) return undefined;
    const dx = to.x - from.x, dy = to.y - from.y;
    const length = Math.hypot(dx, dy);
    if (!length) return undefined;
    const middleX = (from.x + to.x) / 2, middleY = (from.y + to.y) / 2;
    let offset = 0, count = 0;
    for (const peer of peers) {
      const a = peer.source, b = peer.target;
      if (!a || !b) continue;
      const parallel = Math.abs(dx * (b.x - a.x) + dy * (b.y - a.y)) / (length * Math.hypot(b.x - a.x, b.y - a.y));
      const x = (a.x + b.x) / 2 - middleX, y = (a.y + b.y) / 2 - middleY;
      if (!(parallel > 0.68) || Math.hypot(x, y) > Math.min(90, 0.55 * length)) continue;
      offset += (x * dy - y * dx) / length;
      count++;
    }
    if (!count || Math.abs(offset) < 1e-6) return undefined;
    return Math.max(-0.28, Math.min(0.28, 1.16 * offset / (count * length)));
  }
  function fallbackGravityMass(degree, maxDegree) {
    const normalized = Math.max(0, Math.min(1,
      finitePositive(degree, 0, Number.MAX_VALUE) / Math.max(1, Number(maxDegree) || 1)));
    return 1 + 15 * normalized * normalized;
  }
  const BASE_NODE_RADIUS_SCALE = 1.2;
  function radiusFromGravityMass(mass) {
    return BASE_NODE_RADIUS_SCALE
      * (1.5 + 2 * Math.pow(finitePositive(mass, 1, 1000), 2 / 3));
  }
  /* Preserve projected metadata and CodeGraph's structural size. Think/Know paint
     uses explicit word weight plus the bounded Jev boost, not visual_radius. */
  function sanitizeEvidenceMetrics(nodes, maxDegree) {
    const values = Array.isArray(nodes) ? nodes : [];
    values.forEach(node => {
      if (node.ghost) {
        node.gravity_mass = 0;
        node.visual_radius = finitePositive(node.visual_radius, 2.5, 64);
        return;
      }
      node.gravity_mass = finitePositive(
        node.gravity_mass, fallbackGravityMass(node.degree, maxDegree), 1000
      );
      const projectedRadius = ['thinkgraph', 'knowgraph', 'joined', 'codegraph'].includes(node.authority)
        && typeof node.visual_radius === 'number' && Number.isFinite(node.visual_radius)
        && node.visual_radius > 0;
      node.visual_radius = projectedRadius
        ? Math.min(64, node.visual_radius)
        : Math.min(64, radiusFromGravityMass(node.gravity_mass));
    });
    return values;
  }

  function seededHash(seed, value) {
    const text = String(seed === undefined ? 0 : seed) + ':' + String(value);
    let hash = 2166136261;
    for (let i = 0; i < text.length; i++) {
      hash ^= text.charCodeAt(i);
      hash = Math.imul(hash, 16777619);
    }
    return hash >>> 0;
  }
  function communityCenters(nodes) {
    const centers = new Map();
    (nodes || []).forEach(node => {
      if (node.ghost || !Number.isFinite(node.x) || !Number.isFinite(node.y)) return;
      const mass = finitePositive(node.gravity_mass, 1, 1000);
      const key = communityKey(node);
      let center = centers.get(key);
      if (!center) {
        center = { id: key, mass: 0, x: 0, y: 0, nodes: [] };
        centers.set(key, center);
      }
      center.mass += mass;
      center.x += node.x * mass;
      center.y += node.y * mass;
      center.nodes.push(node);
    });
    centers.forEach(center => {
      if (center.mass > 0) { center.x /= center.mass; center.y /= center.mass; }
    });
    return centers;
  }
  function graphVelocityLimit(linkDistance) {
    const link = Math.max(8, Number(linkDistance) || 16);
    return Math.max(MIN_NODE_SPEED, Math.min(MAX_NODE_SPEED, link * 0.9));
  }

  function limitGraphVelocity(nodes, limit) {
    let maximumSpeed = 0;
    for (const node of nodes) {
      node.vx = !node.ghost && Number.isFinite(node.vx) ? node.vx : 0;
      node.vy = !node.ghost && Number.isFinite(node.vy) ? node.vy : 0;
      maximumSpeed = Math.max(maximumSpeed, Math.hypot(node.vx, node.vy));
    }
    // One scale preserves the relative impulses across the whole layout.
    if (maximumSpeed <= limit) return;
    const scale = limit / maximumSpeed;
    for (const node of nodes) {
      node.vx *= scale;
      node.vy *= scale;
    }
  }

  function semanticRelationshipStrength(link) {
    if (!link) return null;
    const value = Number(link.relationship_strength);
    return Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : null;
  }
  function semanticOutputWithMaximum(value, bounds, maximum) {
    const [low, high] = bounds;
    return low + (Math.max(low, maximum) - low) * ((value - low) / (high - low));
  }
  function semanticRelationshipWidth(link, multiplier = 1, focused = false, active = false) {
    const strength = semanticRelationshipStrength(link);
    if (strength === null) return null;
    const suppliedWidth = Number(link.visual_width);
    const bounds = link.semantic_width_bounds;
    const setting = Math.max(0, Number(multiplier) || 0);
    const width = bounds && Number.isFinite(suppliedWidth)
      ? semanticOutputWithMaximum(suppliedWidth, bounds, bounds[0] + (bounds[1] - bounds[0]) * setting)
      : (Number.isFinite(suppliedWidth) && suppliedWidth > 0 ? suppliedWidth : 0.45 + 2.25 * strength) * setting;
    if (!focused) return width;
    return active ? width * 1.7 : Math.max(0.25, width * 0.35);
  }
  function semanticRelationshipDistance(link, fallback, defaultControl = fallback) {
    const value = Number(link && link.rest_length);
    const bounds = link && link.semantic_distance_bounds;
    if (bounds && Number.isFinite(value)) {
      return semanticOutputWithMaximum(value, bounds, bounds[1] + fallback - defaultControl);
    }
    return Number.isFinite(value) && value > 0 ? value : fallback;
  }
  function semanticRelationshipSpring(link, fallback) {
    const value = Number(link && link.spring_strength);
    return Number.isFinite(value) && value >= 0 ? value : fallback;
  }

  function relationshipSpring(link, nodesById) {
    const source = typeof link.source === 'object' ? link.source : nodesById.get(linkEndpoint(link, 'source'));
    const target = typeof link.target === 'object' ? link.target : nodesById.get(linkEndpoint(link, 'target'));
    return semanticRelationshipSpring(link, 1 / Math.max(1, Math.min(source?.degree || 1, target?.degree || 1)));
  }

  // Keep letters upright along the upper or lower arc. The same positions
  // work in graph units (2D) and screen pixels (3D).
  function paintCurvedName(ctx, label, scale = 1) {
    const { radius, side } = label.arc;
    const letters = Array.from(label.text);
    const advances = letters.map(letter => ctx.measureText(letter).width);
    let cursor = -advances.reduce((total, w) => total + w, 0) / 2;
    ctx.save();
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.lineWidth = 2.5 / scale;
    ctx.lineJoin = 'round';
    ctx.strokeStyle = 'rgba(10,10,10,.92)';
    for (let i = 0; i < letters.length; i++) {
      const angle = (cursor + advances[i] / 2) / radius;
      ctx.save();
      ctx.translate(label.x + radius * Math.sin(angle), label.y + side * radius * (1 - Math.cos(angle)));
      ctx.rotate(side * angle);
      ctx.strokeText(letters[i], 0, 0);
      ctx.fillText(letters[i], 0, 0);
      ctx.restore();
      cursor += advances[i];
    }
    ctx.restore();
  }

  function fitEntityLabels(labels, project, measure, width, height, lineHeight, scale = 1, reserved = [], originalPlacement = false) {
    const placed = [];
    const overlaps = (a, b) =>
      a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    const prioritized = [...labels].sort((a, b) =>
      Number(b.isHilite) - Number(a.isHilite) || a.rank - b.rank);
    const fitText = (text, available) => {
      if (measure(text) > available) {
        const chars = Array.from(text);
        let low = 0, high = chars.length;
        while (low < high) {
          const middle = Math.ceil((low + high) / 2);
          if (measure(chars.slice(0, middle).join('').trimEnd() + '…') <= available) low = middle;
          else high = middle - 1;
        }
        if (!low) return '';
        const shortened = chars.slice(0, low).join('').trimEnd();
        const wordEnd = shortened.lastIndexOf(' ');
        return (wordEnd > shortened.length / 2 ? shortened.slice(0, wordEnd) : shortened) + '…';
      }
      return text;
    };
    nextLabel: for (const label of prioritized) {
      const point = project(label.x, label.y);
      if (label.focused && Number.isFinite(label.r)) {
        const x = point.x - (label.r + 1.6) * scale;
        const span = Array.from(label.text).reduce((sum, ch) => sum + measure(ch), 0);
        const radius = Math.max(label.r * scale + lineHeight, span / 1.9);
        const bow = radius * (1 - Math.cos(span / (2 * radius)));
        const half = radius * Math.sin(span / (2 * radius)) + lineHeight * .48;
        for (const side of [1, -1]) {
          const y = point.y - side * (label.r * scale + lineHeight * .5 + 5 + bow);
          const box = { left: x - half, right: x + half,
            top: y - lineHeight / 2 - (side < 0 ? bow : 0),
            bottom: y + lineHeight / 2 + (side > 0 ? bow : 0) };
          if (box.left < 0 || box.right > width || box.top < 0 || box.bottom > height ||
              reserved.some(r => overlaps(box, r)) || placed.some(r => overlaps(box, r.box))) continue;
          placed.push({ label: { ...label, x: label.x - label.r - 1.6, y: label.y + (y - point.y) / scale,
            arc: { radius: radius / scale, side } }, box });
          continue nextLabel;
        }
      }
      if (point.y < lineHeight / 2 || point.y + lineHeight / 2 > height) continue;
      const cap = label.focused ? width : originalPlacement ? width / 3 : Math.min(width / 3, label.isHilite ? 220 : 160);
      const leftEnd = Number.isFinite(label.r) ? point.x - 2 * (label.r + 1.6) * scale : -1;
      // In a selection give each endpoint a chance on either side, including
      // adjacent rows. Keep ordinary overview placement and zoom unchanged.
      const sides = label.focused ? (width - point.x >= leftEnd ? [1, -1] : [-1, 1]) : originalPlacement ? [1] : [1, -1];
      const rows = label.focused ? [0, -1, 1, -2, 2, -3, 3] : [0];
      position: for (const row of rows) for (const side of sides) {
        const available = Math.min(cap, side === 1 ? width - point.x : leftEnd);
        if ((originalPlacement ? available <= 0 : available < 18) || (side === 1 ? point.x < 0 : leftEnd > width)) continue;
        const text = fitText(label.text, available);
        if (!text) continue;
        const textWidth = measure(text);
        const left = side === 1 ? point.x : leftEnd - textWidth;
        const y = point.y + row * lineHeight;
        const box = { left, right: left + textWidth, top: y - lineHeight / 2, bottom: y + lineHeight / 2 };
        if (box.top < 0 || box.bottom > height) continue;
        if (reserved.some(prior => overlaps(box, prior)) || placed.some(({ box: prior }) => overlaps(box, prior))) continue;
        placed.push({ label: { ...label, x: label.x + (left - point.x) / scale, y: label.y + row * lineHeight / scale, text }, box });
        break position;
      }
    }
    return placed.map(({ label }) => label);
  }
  function turnHeatIntensity(node) {
    if (!node || node.turn_heat_active !== true) return 0;
    const heat = Number(node.turn_heat);
    if (!Number.isFinite(heat) || heat <= 0) return 0.35;
    return Math.max(0.35, Math.min(1, heat / (heat + 1)));
  }
  function preserveRefreshPosition(previous, incoming) {
    const copy = Object.assign({}, incoming);
    if (!previous) {
      // Provider scenes use a different coordinate scale from this force layout.
      // New knowledge nodes must use D3's local initialization even when another
      // provider has already painted; only established renderer positions survive.
      if (['thinkgraph', 'knowgraph', 'joined', 'engraphis'].includes(copy.authority)) {
        ['x', 'y', 'vx', 'vy', 'fx', 'fy'].forEach(key => { delete copy[key]; });
      }
      return copy;
    }
    ['x', 'y', 'vx', 'vy', 'fx', 'fy'].forEach(key => {
      if (Number.isFinite(previous[key])) copy[key] = previous[key];
    });
    return copy;
  }

  function fallbackCommunityBridges(nodes, links) {
    const byId = new Map((nodes || []).map(node => [node.id, node]));
    const grouped = new Map();
    (links || []).forEach(link => {
      if (!link || link.ghost || Number(link.physics_strength) === 0) return;
      const source = byId.get(linkEndpoint(link, 'source'));
      const target = byId.get(linkEndpoint(link, 'target'));
      if (!source || !target || source.ghost || target.ghost) return;
      let left = communityKey(source), right = communityKey(target);
      if (left === right) return;
      if (right < left) { const swap = left; left = right; right = swap; }
      const key = left + '|' + right;
      let bridge = grouped.get(key);
      if (!bridge) {
        bridge = {
          id: 'compat-bridge-' + seededHash(0, key),
          source_community: left, target_community: right,
          physics_strength: 0, edge_count: 0
        };
        grouped.set(key, bridge);
      }
      bridge.edge_count++;
      bridge.physics_strength += Math.max(0, Math.min(1,
        Number.isFinite(Number(link.strength)) ? Number(link.strength) : 0.2));
    });
    const bridges = [...grouped.values()];
    bridges.forEach(bridge => {
      bridge.physics_strength = Math.max(0.05, Math.min(1,
        bridge.physics_strength / Math.max(1, bridge.edge_count)));
    });
    return bridges.sort((a, b) => a.id.localeCompare(b.id));
  }
  function validNodeId(value) {
    const type = typeof value;
    return type === 'string' || type === 'boolean'
      || (type === 'number' && Number.isFinite(value));
  }
  function linkEndpoint(link, side) {
    if (!link || (typeof link !== 'object' && typeof link !== 'function')) return null;
    const value = link[side] !== undefined ? link[side] : link[side === 'source' ? 'from' : 'to'];
    return idOf(value);
  }
  function asOfValue(value) {
    if (value instanceof Date) {
      const parsed = value.getTime();
      return Number.isFinite(parsed) ? parsed : null;
    }
    if (typeof value === 'number') return Number.isFinite(value) ? value * (value < 1e11 ? 1000 : 1) : null;
    if (typeof value === 'string' && value.trim()) {
      const numeric = Number(value);
      if (Number.isFinite(numeric)) return asOfValue(numeric);
      const parsed = Date.parse(value);
      return Number.isFinite(parsed) ? parsed : null;
    }
    return null;
  }
  function temporalValue(item, key, fallback) {
    if (!item || (typeof item !== 'object' && typeof item !== 'function')) return fallback;
    const value = item[key] !== undefined ? item[key] : item[key === 'valid_from' ? 'born' : 'closed'];
    if (value === undefined || value === null || value === '') return fallback;
    const parsed = asOfValue(value);
    return parsed === null ? fallback : parsed;
  }

  /* Node and link labels come from ingested memories, i.e. untrusted text. force-graph's
     tooltip renders a string label through `innerHTML` (see float-tooltip in
     vendor/force-graph.min.js), so every label handed to it must already be escaped. */
  function esc(value) {
    if (value === undefined || value === null) return '';
    return String(value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function hexRgb(c) {
    const fallback = [140, 131, 232];
    if (typeof c !== 'string') return fallback;
    const value = c.trim();
    if (!value) return fallback;
    if (value[0] === '#') {
      const hex = value.length === 4
        ? value[1] + value[1] + value[2] + value[2] + value[3] + value[3]
        : value.slice(1, 7);
      if (!/^[0-9a-f]{6}$/i.test(hex)) return fallback;
      const n = parseInt(hex, 16);
      return [n >> 16 & 255, n >> 8 & 255, n & 255];
    }
    const matches = value.match(/-?\d+(?:\.\d+)?/g) || [];
    if (matches.length < 3) return fallback;
    return matches.slice(0, 3).map(component => Math.max(0, Math.min(255, Math.round(Number(component)))));
  }
  function alpha(c, a) { const [r, g, b] = hexRgb(c); return 'rgba(' + r + ',' + g + ',' + b + ',' + a + ')'; }
  function mixColours(a, b, amount) {
    const [ar, ag, ab] = hexRgb(a), [br, bg, bb] = hexRgb(b), t = Math.max(0, Math.min(1, amount));
    return 'rgb(' + Math.round(ar + (br - ar) * t) + ',' + Math.round(ag + (bg - ag) * t) + ',' + Math.round(ab + (bb - ab) * t) + ')';
  }
  function contrastOn(c) { const [r, g, b] = hexRgb(c); return (0.2126 * r + 0.7152 * g + 0.0722 * b) > 150 ? '#111827' : '#f8fafc'; }

  const MATERIAL_CACHE_CAPACITY = 192;
  const MATERIAL_CACHE = new Map();
  const MATERIAL_CACHE_METRICS = {
    hits: 0, misses: 0, allocations: 0, evictions: 0, clears: 0
  };
  /* Full sprites are intentionally oversampled. A 24px master blurred the grain back into
     the same soft radial blob when a hub was displayed at 35–55 screen pixels. */
  const MATERIAL_RADIUS = { signature: 5, bezel: 12, full: 40 };
  let materialCanvasFactory = null;
  let materialCacheDpr = null;

  function colourKey(c) { return hexRgb(c).join(','); }
  function rgbString(c) { const [r, g, b] = hexRgb(c); return 'rgb(' + r + ',' + g + ',' + b + ')'; }

  /* Screen-space detail is deliberately independent of the simulation's world-space radius.
     A distant hub and a nearby leaf therefore spend the same work for the same visible size. */
  function materialTier(screenRadius, forceLow) {
    if (forceLow || !Number.isFinite(+screenRadius) || +screenRadius < 6) return 'signature';
    return +screenRadius < 12 ? 'bezel' : 'full';
  }

  /* The preferred signature is (style, themeColors, paletteName, identity, materialNode). The older
     (style, identity, themeColors) ordering remains accepted for test and compatibility seams. */
  function materialRecipe(styleName, themeOrIdentity, paletteOrTheme, maybeIdentity, materialNode) {
    let themeColors, paletteName, identity;
    if (themeOrIdentity && typeof themeOrIdentity === 'object') {
      themeColors = themeOrIdentity;
      paletteName = typeof paletteOrTheme === 'string' ? paletteOrTheme : 'theme';
      identity = maybeIdentity || themeColors.accent || '#8c83e8';
    } else {
      identity = themeOrIdentity || '#8c83e8';
      themeColors = paletteOrTheme && typeof paletteOrTheme === 'object' ? paletteOrTheme : {};
      paletteName = 'theme';
    }
    const style = ['cyber', 'galaxy', 'solar', 'classic'].indexOf(styleName) < 0 ? 'classic' : styleName;
    const surface = themeColors.surface || themeColors.canvas || '#0e1014';
    const substrate = mixColours(surface, '#02050a', style === 'classic' ? 0.68 : 0.78);
    const base = {
      styleName: style, paletteName, substrate, identity: rgbString(identity),
      identityKey: colourKey(identity), substrateKey: colourKey(substrate),
      codePresent: materialNode?.material_code_present === true,
      codeColour: rgbString(themeColors.material_code || '#8d61ff')
    };
    if (style === 'cyber') {
      let fixedPalette = {
        cyan: '#21dff3', blue: '#367cff', violet: '#8d61ff',
        magenta: '#ec4fc4', teal: '#4ce4cf'
      };
      let materialIdentity = identity;
      if (materialNode && materialNode.material_kind === 'joined-cyber') {
        const think = materialNode.material_blue || themeColors.material_blue || '#3979e8';
        const know = materialNode.material_orange || themeColors.material_orange || '#f2a64a';
        if (materialNode.material_role === 'CODE_MATERIAL') {
          const green = materialNode.color || themeColors.material_code || '#60d995';
          fixedPalette = { cyan: green, blue: mixColours(green, '#125343', 0.42), violet: green,
            magenta: mixColours(green, '#efffea', 0.38), teal: mixColours(green, '#16a687', 0.48) };
          materialIdentity = green;
        } else if (materialNode.material_role === 'THINK_MATERIAL') {
          fixedPalette = { cyan: think, blue: think, violet: think, magenta: think, teal: think };
          materialIdentity = think;
        } else if (materialNode.material_role === 'KNOW_MATERIAL') {
          fixedPalette = { cyan: know, blue: know, violet: know, magenta: know, teal: know };
          materialIdentity = know;
        } else if (materialNode.material_role === 'PAIRED_CYBER_MATERIAL') {
          fixedPalette = {
            cyan: think, blue: think, violet: mixColours(think, know, 0.5),
            magenta: know, teal: think
          };
          materialIdentity = mixColours(think, know, 0.5);
        }
      }
      return Object.assign(base, {
        family: 'iridescent-pvd', fixedPalette, film: fixedPalette,
        identity: rgbString(materialIdentity), identityKey: colourKey(materialIdentity),
        outer: mixColours(substrate, '#01040a', 0.82),
        bezel: mixColours(substrate, '#101626', 0.46),
        face: mixColours(substrate, '#182237', 0.48),
        edge: '#677386', sheen: fixedPalette.violet
      });
    }
    if (style === 'galaxy') {
      const fixedPalette = {
        navy: '#111a3b', blue: '#3979e8', violet: '#8d68df', highlight: '#aab9ee'
      };
      return Object.assign(base, {
        family: 'anodized-alloy', fixedPalette,
        outer: mixColours(substrate, '#02040d', 0.76),
        bezel: mixColours(substrate, '#151a34', 0.54),
        face: mixColours(substrate, fixedPalette.navy, 0.68),
        edge: '#7587bb', sheen: fixedPalette.blue
      });
    }
    if (style === 'solar') {
      const fixedPalette = {
        ember: '#713018', copper: '#b85c2f', amber: '#f18a32',
        gold: '#ffc46b', shadow: '#2b1008'
      };
      return Object.assign(base, {
        family: 'brushed-copper', fixedPalette,
        outer: mixColours(substrate, '#0a0402', 0.72),
        bezel: mixColours(substrate, '#351609', 0.62),
        face: mixColours(substrate, fixedPalette.copper, 0.48),
        edge: fixedPalette.amber, sheen: fixedPalette.gold
      });
    }
    const fixedPalette = {
      charcoal: '#242d36', steel: '#778593', highlight: '#c0c9cf', coolEdge: '#8aa7bd'
    };
    return Object.assign(base, {
      family: 'satin-gunmetal', fixedPalette,
      outer: mixColours(substrate, '#05080b', 0.68),
      bezel: mixColours(substrate, '#20272e', 0.52),
      face: mixColours(substrate, fixedPalette.charcoal, 0.72),
      edge: fixedPalette.coolEdge, sheen: fixedPalette.highlight
    });
  }

  const SOLARPUNK_MATERIAL_ROLES = {
    THINK_MATERIAL: 'think',
    KNOW_MATERIAL: 'know',
    PAIRED_SOLARPUNK_MATERIAL: 'paired'
  };

  /* This is a transient render recipe, not another public graph style. Only explicitly
     annotated render nodes enter it; every other node continues through materialRecipe(). */
  function solarpunkMaterialRecipe(node, themeColors, identity) {
    if (!node || node.material_kind !== 'solarpunk') return null;
    const materialRole = String(node.material_role || '');
    const modality = SOLARPUNK_MATERIAL_ROLES[materialRole];
    if (!modality) return null;
    const theme = themeColors && typeof themeColors === 'object' ? themeColors : {};
    const blue = rgbString(node.material_blue || theme.material_blue
      || theme.blue || theme.accent || identity || '#37adaa');
    const orange = rgbString(node.material_orange || theme.material_orange
      || theme.orange || '#f2a64a');
    const thinkSecondary = rgbString('#63c79a');
    const knowSecondary = rgbString('#f2d16b');
    const neutralEmphasis = rgbString('#dffaff');
    const activityEmphasis = rgbString('#b8a6ff');
    const surface = rgbString(node.material_surface || theme.material_surface
      || theme.surface || theme.canvas || '#0b0e12');
    const thinkActive = node.material_think_active === true;
    const knowActive = node.material_know_active === true;
    const turnHeatActive = node.turn_heat_active === true;
    const turnHeat = turnHeatIntensity(node);
    const activeExposure = Math.min(1,
      (thinkActive ? 0.14 : 0) + (knowActive ? 0.14 : 0) + turnHeat * 0.48);
    const dominant = modality === 'paired' ? surface : modality === 'know' ? orange : blue;
    const identityColour = modality === 'paired'
      ? surface : dominant;
    const substrate = mixColours(surface, '#020508', 0.76);
    const face = modality === 'paired'
      ? mixColours(surface, '#101923', 0.42)
      : mixColours(surface, dominant, 0.26);
    const activeKey = [
      thinkActive ? 1 : 0, knowActive ? 1 : 0, turnHeatActive ? 1 : 0,
      Math.round(turnHeat * 100), Math.round(activeExposure * 100)
    ].join(',');
    return {
      paletteName: 'transient-node-material', family: 'solarpunk',
      materialRole, modality, surfaceModel: modality === 'paired'
        ? 'split-bicolor-gloss' : 'unified-gloss',
      splitSurface: modality === 'paired', dualBloom: modality === 'paired',
      materialBlue: blue, materialOrange: orange, materialSurface: surface,
      codePresent: node.material_code_present === true, codeColour: rgbString(theme.material_code || '#8d61ff'),
      thinkSecondary, knowSecondary, neutralEmphasis, activityEmphasis,
      secondaryAccent: modality === 'think' ? thinkSecondary
        : modality === 'know' ? knowSecondary : surface,
      blueKey: colourKey(blue), orangeKey: colourKey(orange), surfaceKey: colourKey(surface),
      thinkActive, knowActive, turnHeatActive, turnHeat, activeExposure, activeKey,
      substrate, substrateKey: colourKey(substrate), face,
      identity: identityColour, identityKey: colourKey(identityColour),
      dominant,
      innerLight: modality === 'paired' ? blue : neutralEmphasis,
      solarRim: modality === 'paired' ? orange : activityEmphasis,
      outer: mixColours(substrate, '#010305', 0.80),
      bezel: mixColours(substrate, surface, 0.34),
      edge: modality === 'think' ? blue : orange,
      sheen: modality === 'know' ? orange : blue
    };
  }

  function fillCircle(ctx, x, y, r, fill) {
    ctx.beginPath(); ctx.arc(x, y, Math.max(0.1, r), 0, 6.2832); ctx.fillStyle = fill; ctx.fill();
  }
  function strokeCircle(ctx, x, y, r, stroke, width) {
    ctx.beginPath(); ctx.arc(x, y, Math.max(0.1, r), 0, 6.2832);
    ctx.lineWidth = width; ctx.strokeStyle = stroke; ctx.stroke();
  }
  function fillSplitCircle(ctx, x, y, r, left, right) {
    ctx.save();
    ctx.beginPath(); ctx.arc(x, y, Math.max(0.1, r), 0, 6.2832); ctx.clip();
    ctx.fillStyle = left; ctx.fillRect(x - r, y - r, r, r * 2);
    ctx.fillStyle = right; ctx.fillRect(x, y - r, r, r * 2);
    ctx.restore();
  }

  function gradient(ctx, kind, args, stops) {
    const maker = ctx[kind];
    if (typeof maker !== 'function') return stops[Math.floor(stops.length / 2)][1];
    const result = maker.apply(ctx, args);
    stops.forEach(stop => result.addColorStop(stop[0], stop[1]));
    return result;
  }
  function identityRing(ctx, x, y, r, recipe, strength) {
    strokeCircle(ctx, x, y, r * 0.955, alpha(recipe.identity, strength), Math.max(0.32, r * 0.045));
  }
  function materialHalo(ctx, x, y, r, tier, colour, opacity, shiftX, shiftY) {
    if (tier === 'signature') return;
    const reach = tier === 'full' ? 1.12 : 1.14;
    const halo = gradient(ctx, 'createRadialGradient', [
      x + r * (shiftX || 0), y + r * (shiftY || 0), r * 0.48,
      x, y, r * reach
    ], [
      [0, alpha(colour, opacity)], [0.68, alpha(colour, opacity * 0.42)],
      [1, alpha(colour, 0)]
    ]);
    fillCircle(ctx, x, y, r * reach, halo);
  }

  function directionalBrush(ctx, x, y, r, angle, dark, light, strength) {
    if (typeof ctx.moveTo !== 'function' || typeof ctx.lineTo !== 'function') return;
    const alongX = Math.cos(angle), alongY = Math.sin(angle);
    const normalX = -alongY, normalY = alongX;
    const bound = r * 0.76;
    for (let i = -13; i <= 13; i++) {
      const offset = i * r * 0.052;
      const span = Math.sqrt(Math.max(0, bound * bound - offset * offset));
      const cx = x + normalX * offset, cy = y + normalY * offset;
      ctx.lineWidth = Math.max(0.18, r * (0.007 + Math.abs(i % 3) * 0.002));
      ctx.strokeStyle = alpha(i % 4 === 0 ? dark : light,
        strength * (0.48 + Math.abs(i % 5) * 0.13));
      ctx.beginPath();
      ctx.moveTo(cx - alongX * span, cy - alongY * span);
      ctx.lineTo(cx + alongX * span, cy + alongY * span);
      ctx.stroke();
    }
  }

  function paintCyberMaterial(ctx, x, y, r, recipe, tier, knowledgeFace) {
    const f = recipe.fixedPalette;
    const paired = knowledgeFace?.paired;
    materialHalo(ctx, x, y, r, tier, f.cyan, 0.20, -0.15, 0.12);
    materialHalo(ctx, x, y, r, tier, f.magenta, 0.17, 0.16, -0.14);
    fillCircle(ctx, x, y, r, recipe.outer);
    fillCircle(ctx, x, y, r * 0.94, recipe.bezel);
    if (tier === 'signature') {
      fillCircle(ctx, x, y, r * 0.79, mixColours(f.magenta, f.cyan, 0.58));
      strokeCircle(ctx, x, y, r * 0.82, alpha(f.violet, 0.84), Math.max(0.35, r * 0.09));
      identityRing(ctx, x, y, r, recipe, 0.88);
      return;
    }
    const rimMaker = typeof ctx.createConicGradient === 'function' ? 'createConicGradient' : 'createLinearGradient';
    const rimArgs = rimMaker === 'createConicGradient'
      ? [-2.2, x, y] : [x - r * 0.8, y - r * 0.8, x + r * 0.8, y + r * 0.8];
    const rim = gradient(ctx, rimMaker, rimArgs, [
      [0, f.cyan], [0.20, f.blue], [0.40, f.violet], [0.61, paired ? mixColours(f.cyan, f.magenta, 0.40) : f.magenta],
      [0.80, f.teal], [1, f.cyan]
    ]);
    fillCircle(ctx, x, y, r * 0.89, rim);
    /* The PVD spectrum owns the face, not just its rim: a fixed warm crown crosses a
       graphite-violet mid-band into a visibly cyan lower face. */
    const film = gradient(ctx, 'createLinearGradient',
      [x - r * 0.16, y - r * 0.80, x + r * 0.22, y + r * 0.80], [
        [0, paired ? mixColours(f.cyan, f.magenta, 0.28) : mixColours(recipe.face, f.magenta, 0.82)],
        [0.22, mixColours(recipe.face, paired ? mixColours(f.cyan, f.magenta, 0.13) : f.violet, 0.78)],
        [0.48, mixColours(recipe.face, f.blue, 0.58)],
        [0.73, mixColours(recipe.face, f.cyan, 0.82)],
        [1, mixColours(recipe.face, f.teal, 0.68)]
      ]);
    fillCircle(ctx, x, y, r * (paired ? 0.855 : 0.81), film);
    const spectralBand = gradient(ctx, 'createLinearGradient',
      [x - r * 0.78, y + r * 0.48, x + r * 0.72, y - r * 0.56], [
        [0, alpha(f.cyan, 0)], [0.31, alpha(f.cyan, 0.16)],
        [0.48, alpha('#eef8ff', 0.28)], [0.58, alpha(f.magenta, 0.18)],
        [1, alpha(f.magenta, 0)]
      ]);
    fillCircle(ctx, x, y, r * 0.80, spectralBand);
    const shade = gradient(ctx, 'createRadialGradient',
      [x - r * 0.27, y - r * 0.34, r * 0.04, x, y, r * 0.82], [
        [0, alpha('#f3f7ff', 0.38)], [0.23, alpha('#aebcff', 0.08)],
        [0.66, alpha('#02040a', 0.03)], [1, alpha('#010207', 0.42)]
      ]);
    fillCircle(ctx, x, y, r * 0.80, shade);
    if (tier === 'full') {
      for (let i = 0; i < 13; i++) {
        ctx.lineWidth = Math.max(0.25, r * (knowledgeFace && i % 3 === 0 ? 0.024 : 0.009 + (i % 3) * 0.003));
        ctx.strokeStyle = alpha(i % 3 === 0 ? f.cyan : (i % 3 === 1 ? f.violet : f.magenta),
          0.075 + (i % 4) * 0.018);
        ctx.beginPath(); ctx.arc(x, y, r * (0.16 + i * 0.048), -2.88, 0.72); ctx.stroke();
      }
    }
    ctx.lineWidth = Math.max(0.36, r * 0.030);
    ctx.strokeStyle = alpha('#f5fbff', 0.48);
    ctx.beginPath(); ctx.arc(x, y, r * 0.73, -2.66, -1.14); ctx.stroke();
    if (paired) {
      // Keep the warm identity line distinct from the iridescent film underneath.
      strokeCircle(ctx, x, y, r * 0.94, alpha(f.magenta, 0.68), r * 0.038);
      strokeCircle(ctx, x, y, r * 0.99, alpha(f.cyan, 0.65), r * 0.021);
    } else identityRing(ctx, x, y, r, recipe, 0.78);
  }

  function paintGalaxyMaterial(ctx, x, y, r, recipe, tier) {
    const f = recipe.fixedPalette;
    materialHalo(ctx, x, y, r, tier, mixColours(f.blue, f.violet, 0.48), 0.11, -0.10, -0.10);
    fillCircle(ctx, x, y, r, recipe.outer);
    fillCircle(ctx, x, y, r * 0.93, recipe.bezel);
    if (tier === 'signature') {
      fillCircle(ctx, x, y, r * 0.80, recipe.face);
      strokeCircle(ctx, x, y, r * 0.84, alpha(f.violet, 0.82), Math.max(0.35, r * 0.08));
      identityRing(ctx, x, y, r, recipe, 0.82);
      return;
    }
    const face = gradient(ctx, 'createLinearGradient',
      [x - r * 0.72, y - r * 0.72, x + r * 0.72, y + r * 0.72], [
        [0, mixColours(recipe.face, f.highlight, 0.34)],
        [0.26, mixColours(recipe.face, f.blue, 0.40)],
        [0.52, mixColours(recipe.face, f.violet, 0.28)],
        [0.76, recipe.face], [1, mixColours(recipe.face, f.navy, 0.72)]
      ]);
    fillCircle(ctx, x, y, r * 0.83, face);
    const sheen = gradient(ctx, 'createLinearGradient',
      [x - r * 0.76, y + r * 0.64, x + r * 0.68, y - r * 0.70], [
        [0, alpha(f.navy, 0)], [0.34, alpha(f.blue, 0.07)],
        [0.47, alpha(f.violet, 0.34)], [0.56, alpha(f.highlight, 0.24)],
        [0.68, alpha(f.blue, 0.08)],
        [1, alpha(f.navy, 0)]
      ]);
    fillCircle(ctx, x, y, r * 0.82, sheen);
    if (tier === 'full') {
      directionalBrush(ctx, x, y, r, -0.54, f.navy, f.highlight, 0.13);
      for (let i = 0; i < 14; i++) {
        ctx.lineWidth = Math.max(0.20, r * (0.008 + (i % 2) * 0.003));
        ctx.strokeStyle = alpha(i % 2 ? f.blue : f.violet, 0.055 + (i % 4) * 0.018);
        ctx.beginPath(); ctx.arc(x, y, r * (0.14 + i * 0.047), -2.94, 0.46); ctx.stroke();
      }
    }
    ctx.lineWidth = Math.max(0.34, r * 0.026);
    ctx.strokeStyle = alpha(f.highlight, 0.38);
    ctx.beginPath(); ctx.arc(x, y, r * 0.75, -2.70, -1.18); ctx.stroke();
    strokeCircle(ctx, x, y, r * 0.88, alpha(f.violet, 0.72), Math.max(0.38, r * 0.046));
    identityRing(ctx, x, y, r, recipe, 0.76);
  }

  function paintSolarMaterial(ctx, x, y, r, recipe, tier) {
    const f = recipe.fixedPalette;
    materialHalo(ctx, x, y, r, tier, f.amber, 0.14, -0.08, -0.12);
    fillCircle(ctx, x, y, r, recipe.outer);
    fillCircle(ctx, x, y, r * 0.95, recipe.bezel);
    if (tier === 'signature') {
      fillCircle(ctx, x, y, r * 0.78, f.copper);
      strokeCircle(ctx, x, y, r * 0.84, f.amber, Math.max(0.42, r * 0.10));
      identityRing(ctx, x, y, r, recipe, 0.70);
      return;
    }
    const copper = gradient(ctx, 'createRadialGradient',
      [x - r * 0.20, y - r * 0.24, r * 0.025, x, y, r * 0.86], [
        [0, f.gold], [0.15, f.amber], [0.38, '#c66a38'],
        [0.68, f.copper], [0.86, f.ember], [1, f.shadow]
      ]);
    fillCircle(ctx, x, y, r * 0.82, copper);
    const copperSheen = gradient(ctx, 'createLinearGradient',
      [x - r * 0.74, y + r * 0.52, x + r * 0.70, y - r * 0.60], [
        [0, alpha(f.shadow, 0)], [0.38, alpha(f.amber, 0.08)],
        [0.50, alpha(f.gold, 0.34)], [0.62, alpha(f.ember, 0.10)],
        [1, alpha(f.shadow, 0)]
      ]);
    fillCircle(ctx, x, y, r * 0.80, copperSheen);
    strokeCircle(ctx, x, y, r * 0.90, f.gold, Math.max(0.42, r * 0.055));
    strokeCircle(ctx, x, y, r * 0.85, alpha(f.ember, 0.94), Math.max(0.34, r * 0.036));
    if (tier === 'full') {
      /* Fixed phase and opacity sequences make the circular brush grain deterministic. */
      for (let i = 0; i < 25; i++) {
        const radius = r * (0.12 + i * 0.027);
        ctx.lineWidth = Math.max(0.19, r * (0.008 + (i % 3) * 0.0025));
        ctx.strokeStyle = alpha(i % 4 === 0 ? f.gold : f.shadow, 0.085 + (i % 5) * 0.018);
        ctx.beginPath();
        ctx.arc(x, y, radius, -3.02 + (i % 3) * 0.07, 2.94 - (i % 4) * 0.05);
        ctx.stroke();
      }
    }
    ctx.lineWidth = Math.max(0.38, r * 0.030);
    ctx.strokeStyle = alpha('#fff0c0', 0.48);
    ctx.beginPath(); ctx.arc(x, y, r * 0.73, -2.70, -1.14); ctx.stroke();
    identityRing(ctx, x, y, r, recipe, 0.66);
  }

  function paintClassicMaterial(ctx, x, y, r, recipe, tier) {
    const f = recipe.fixedPalette;
    fillCircle(ctx, x, y, r, recipe.outer);
    fillCircle(ctx, x, y, r * 0.94, recipe.bezel);
    if (tier === 'signature') {
      fillCircle(ctx, x, y, r * 0.79, recipe.face);
      strokeCircle(ctx, x, y, r * 0.84, alpha(f.coolEdge, 0.76), Math.max(0.35, r * 0.08));
      identityRing(ctx, x, y, r, recipe, 0.68);
      return;
    }
    const steel = gradient(ctx, 'createLinearGradient',
      [x - r * 0.72, y - r * 0.72, x + r * 0.72, y + r * 0.72], [
        [0, mixColours(recipe.face, f.highlight, 0.48)],
        [0.24, mixColours(recipe.face, f.steel, 0.38)],
        [0.50, recipe.face], [0.76, mixColours(recipe.face, '#111820', 0.34)],
        [1, mixColours(recipe.face, '#05080b', 0.66)]
      ]);
    fillCircle(ctx, x, y, r * 0.83, steel);
    const satin = gradient(ctx, 'createRadialGradient',
      [x - r * 0.26, y - r * 0.31, r * 0.04, x, y, r * 0.86], [
        [0, alpha(f.highlight, 0.26)], [0.38, alpha(f.steel, 0.03)],
        [0.74, alpha('#070a0d', 0.08)], [1, alpha('#020304', 0.42)]
      ]);
    fillCircle(ctx, x, y, r * 0.82, satin);
    if (tier === 'full' && typeof ctx.moveTo === 'function' && typeof ctx.lineTo === 'function') {
      directionalBrush(ctx, x, y, r, 0.04, '#020507', f.highlight, 0.16);
    }
    ctx.lineWidth = Math.max(0.34, r * 0.026);
    ctx.strokeStyle = alpha('#edf5fb', 0.34);
    ctx.beginPath(); ctx.arc(x, y, r * 0.74, -2.70, -1.16); ctx.stroke();
    strokeCircle(ctx, x, y, r * 0.88, alpha(f.coolEdge, 0.62), Math.max(0.34, r * 0.040));
    identityRing(ctx, x, y, r, recipe, 0.62);
  }

  function paintSolarpunkMaterial(ctx, x, y, r, recipe, tier) {
    const blue = recipe.materialBlue, orange = recipe.materialOrange;
    const paired = recipe.modality === 'paired';
    const primary = recipe.modality === 'know' ? orange : blue;
    const secondary = recipe.secondaryAccent;
    const emphasis = recipe.turnHeatActive
      ? recipe.activityEmphasis : recipe.neutralEmphasis;
    const exposure = recipe.activeExposure || 0;
    /* Every modality uses the same circular geometry and top-left light direction. Paired
       material keeps the two native authorities visibly separate instead of blending them. */
    if (paired) {
      materialHalo(ctx, x, y, r, tier, blue,
        0.17 + (recipe.thinkActive ? 0.07 : 0) + exposure * 0.035,
        -0.14, -0.12);
      materialHalo(ctx, x, y, r, tier, orange,
        0.16 + (recipe.knowActive ? 0.07 : 0) + exposure * 0.035,
        -0.08, -0.10);
    } else {
      materialHalo(ctx, x, y, r, tier, primary,
        0.20 + exposure * 0.035, -0.14, -0.12);
      materialHalo(ctx, x, y, r, tier, emphasis,
        (recipe.turnHeatActive ? 0.14 : recipe.thinkActive || recipe.knowActive ? 0.10 : 0.025)
          + exposure * 0.045,
        -0.08, -0.10);
    }
    fillCircle(ctx, x, y, r, recipe.outer);
    fillCircle(ctx, x, y, r * 0.94, recipe.bezel);
    if (tier === 'signature') {
      if (paired) fillSplitCircle(ctx, x, y, r * 0.79, blue, orange, recipe.materialSurface);
      else fillCircle(ctx, x, y, r * 0.79,
        mixColours(recipe.face, primary, 0.38 + exposure * 0.12));
      strokeCircle(ctx, x, y, r * 0.85, alpha(paired ? orange : primary, 0.88),
        Math.max(0.36, r * 0.085));
      if (paired) strokeCircle(ctx, x, y, r * 0.76, alpha(blue, 0.72),
        Math.max(0.28, r * 0.045));
      return;
    }
    const rim = gradient(ctx, 'createRadialGradient', [
      x - r * 0.28, y - r * 0.32, r * 0.03, x, y, r * 0.92
    ], [
      [0, mixColours(paired ? orange : primary, '#ffffff', 0.22 + exposure * 0.16)],
      [0.58, paired ? orange : primary],
      [1, mixColours(recipe.substrate, paired ? orange : secondary, paired ? 0.34 : 0.18)]
    ]);
    if (paired) fillSplitCircle(ctx, x, y, r * 0.89, blue, orange, recipe.materialSurface);
    else fillCircle(ctx, x, y, r * 0.89, rim);
    const face = gradient(ctx, 'createRadialGradient', [
      x - r * 0.28, y - r * 0.32, r * 0.025, x, y, r * 0.84
    ], paired ? [
      [0, mixColours(blue, '#ffffff', 0.22 + exposure * 0.20)],
      [0.24, mixColours(recipe.face, blue, 0.52 + exposure * 0.10)],
      [0.58, mixColours(recipe.face, blue, 0.18)],
      [0.82, recipe.face], [1, mixColours(recipe.face, '#010306', 0.72)]
    ] : [
      [0, mixColours(primary, '#ffffff', 0.24 + exposure * 0.20)],
      [0.25, mixColours(recipe.face, primary, 0.58 + exposure * 0.10)],
      [0.62, mixColours(recipe.face, primary, 0.24)],
      [1, mixColours(recipe.face, '#010306', 0.68)]
    ]);
    if (paired) fillSplitCircle(
      ctx, x, y, r * 0.81,
      mixColours(recipe.materialSurface, blue, 0.72),
      mixColours(recipe.materialSurface, orange, 0.72),
      recipe.materialSurface
    );
    else fillCircle(ctx, x, y, r * 0.81, face);
    const gloss = gradient(ctx, 'createRadialGradient', [
      x - r * 0.31, y - r * 0.36, r * 0.02, x, y, r * 0.80
    ], [
      [0, alpha('#ffffff', 0.34 + exposure * 0.22)],
      [0.20, alpha('#ffffff', 0.08 + exposure * 0.08)],
      [0.56, alpha(paired ? recipe.materialSurface : primary, 0.035 + exposure * 0.045)],
      [1, alpha('#020406', 0.34)]
    ]);
    fillCircle(ctx, x, y, r * 0.80, gloss);
    if (paired) {
      strokeCircle(ctx, x, y, r * 0.88, alpha(orange, 0.94), Math.max(0.40, r * 0.052));
      strokeCircle(ctx, x, y, r * 0.83, alpha(blue, 0.72 + exposure * 0.14),
        Math.max(0.30, r * 0.030));
    } else {
      strokeCircle(ctx, x, y, r * 0.88, alpha(primary, 0.88), Math.max(0.38, r * 0.048));
      strokeCircle(ctx, x, y, r * 0.83, alpha(secondary, 0.24), Math.max(0.26, r * 0.025));
      if (recipe.turnHeatActive || recipe.thinkActive || recipe.knowActive) {
        strokeCircle(ctx, x, y, r * 0.93, alpha(emphasis,
          recipe.turnHeatActive ? 0.68 : 0.48), Math.max(0.30, r * 0.032));
      }
    }
    ctx.lineWidth = Math.max(0.34, r * 0.026);
    ctx.strokeStyle = alpha('#f5fbff', 0.34 + exposure * 0.24);
    ctx.beginPath(); ctx.arc(x, y, r * 0.73, -2.70, -1.16); ctx.stroke();
  }

  function paintMaterialDirect(ctx, x, y, r, recipe, tier, knowledgeFace) {
    const detail = tier || 'full';
    if (recipe.family === 'solarpunk') paintSolarpunkMaterial(ctx, x, y, r, recipe, detail);
    else if (recipe.family === 'iridescent-pvd') paintCyberMaterial(ctx, x, y, r, recipe, detail, knowledgeFace);
    else if (recipe.family === 'anodized-alloy') paintGalaxyMaterial(ctx, x, y, r, recipe, detail);
    else if (recipe.family === 'brushed-copper') paintSolarMaterial(ctx, x, y, r, recipe, detail);
    else paintClassicMaterial(ctx, x, y, r, recipe, detail);
    if (recipe.codePresent) {
      strokeCircle(ctx, x, y, r * 1.05, alpha(recipe.codeColour, 0.88), Math.max(0.5, r * 0.035));
    }
  }

  function paintKnowledgeMaterial(ctx, x, y, radius, node) {
    if (!node || node.material_kind !== 'joined-cyber' || !node.material_role) return false;
    const recipe = materialRecipe('cyber', { surface: node.material_surface }, 'theme', node.color, node);
    paintMaterialDirect(ctx, x, y, radius, recipe, 'full', { paired: node.material_role === 'PAIRED_CYBER_MATERIAL' });
    return true;
  }

  function solarpunkLinkColour(link, active, focus) {
    if (!link || link.material_kind !== 'solarpunk'
      || typeof link.material_color !== 'string' || !link.material_color) return null;
    return active
      ? alpha(link.material_color, focus ? 0.85 : 0.4)
      : alpha(link.material_color, 0.06);
  }

  function clearMaterialCache(resetStats) {
    MATERIAL_CACHE.clear();
    materialCacheDpr = null;
    MATERIAL_CACHE_METRICS.clears += 1;
    if (resetStats) {
      MATERIAL_CACHE_METRICS.hits = 0;
      MATERIAL_CACHE_METRICS.misses = 0;
      MATERIAL_CACHE_METRICS.allocations = 0;
      MATERIAL_CACHE_METRICS.evictions = 0;
      MATERIAL_CACHE_METRICS.clears = 0;
    }
  }
  function materialCacheStats() {
    return {
      size: MATERIAL_CACHE.size, capacity: MATERIAL_CACHE_CAPACITY,
      limit: MATERIAL_CACHE_CAPACITY, hits: MATERIAL_CACHE_METRICS.hits,
      misses: MATERIAL_CACHE_METRICS.misses, allocations: MATERIAL_CACHE_METRICS.allocations,
      evictions: MATERIAL_CACHE_METRICS.evictions, clears: MATERIAL_CACHE_METRICS.clears
    };
  }
  function setMaterialCanvasFactory(factory) {
    materialCanvasFactory = typeof factory === 'function' ? factory : null;
    clearMaterialCache();
  }
  function makeMaterialCanvas(width, height) {
    if (materialCanvasFactory) return materialCanvasFactory(width, height);
    if (typeof OffscreenCanvas !== 'undefined') return new OffscreenCanvas(width, height);
    if (typeof document !== 'undefined' && document.createElement) {
      const canvas = document.createElement('canvas');
      canvas.width = width; canvas.height = height;
      return canvas;
    }
    return null;
  }
  function normalDpr(value) {
    const dpr = Number.isFinite(+value) ? +value : 1;
    return Math.max(1, Math.min(3, Math.round(dpr * 2) / 2));
  }
  function currentDpr() {
    return normalDpr(typeof window !== 'undefined' && window.devicePixelRatio ? window.devicePixelRatio : 1);
  }
  function materialCacheKey(recipe, tier, dpr) {
    if (recipe.family === 'solarpunk') {
      return [
        recipe.family, recipe.materialRole, recipe.modality,
        recipe.blueKey, recipe.orangeKey, recipe.surfaceKey, recipe.activeKey,
        tier, normalDpr(dpr), recipe.codePresent ? 1 : 0
      ].join('|');
    }
    return [
      recipe.styleName, recipe.substrateKey, recipe.identityKey,
      tier, normalDpr(dpr), recipe.codePresent ? 1 : 0
    ].join('|');
  }
  function createMaterialSprite(recipe, tier, dpr) {
    const radius = MATERIAL_RADIUS[tier] || MATERIAL_RADIUS.full;
    const padding = tier === 'full' ? 3 : 1.5;
    const half = radius + padding;
    const ratio = normalDpr(dpr);
    const pixels = Math.max(2, Math.ceil(half * 2 * ratio));
    const canvas = makeMaterialCanvas(pixels, pixels);
    if (!canvas || typeof canvas.getContext !== 'function') return null;
    const spriteCtx = canvas.getContext('2d');
    if (!spriteCtx) return null;
    if (typeof spriteCtx.scale === 'function') {
      spriteCtx.scale(ratio, ratio);
      paintMaterialDirect(spriteCtx, half, half, radius, recipe, tier);
    } else {
      paintMaterialDirect(spriteCtx, half * ratio, half * ratio, radius * ratio, recipe, tier);
    }
    MATERIAL_CACHE_METRICS.allocations += 1;
    return { canvas, half, radius, width: pixels, height: pixels };
  }
  function materialSprite(recipe, tier, dpr) {
    const ratio = normalDpr(dpr);
    if (materialCacheDpr !== null && materialCacheDpr !== ratio) clearMaterialCache();
    materialCacheDpr = ratio;
    const key = materialCacheKey(recipe, tier, ratio);
    if (MATERIAL_CACHE.has(key)) {
      const value = MATERIAL_CACHE.get(key);
      MATERIAL_CACHE.delete(key); MATERIAL_CACHE.set(key, value);
      MATERIAL_CACHE_METRICS.hits += 1;
      return value;
    }
    MATERIAL_CACHE_METRICS.misses += 1;
    const value = createMaterialSprite(recipe, tier, ratio);
    if (!value) return null;
    MATERIAL_CACHE.set(key, value);
    if (MATERIAL_CACHE.size > MATERIAL_CACHE_CAPACITY) {
      MATERIAL_CACHE.delete(MATERIAL_CACHE.keys().next().value);
      MATERIAL_CACHE_METRICS.evictions += 1;
    }
    return value;
  }
  function paintMaterialSurface(ctx, x, y, r, scale, recipe, forceLow, forceFull) {
    /* Preserve the material detail tier without changing node geometry. */
    const tier = forceFull ? 'full' : materialTier(r * Math.max(0.01, scale), forceLow);
    const sprite = materialSprite(recipe, tier, currentDpr());
    if (sprite && typeof ctx.drawImage === 'function') {
      const half = r * sprite.half / sprite.radius;
      ctx.drawImage(sprite.canvas, x - half, y - half, half * 2, half * 2);
    } else {
      paintMaterialDirect(ctx, x, y, r, recipe, tier);
    }
    return tier;
  }

  function sampleMaterialColour(styleName, position, identity, themeColors) {
    const recipe = materialRecipe(styleName, themeColors || {}, 'theme', identity || '#8c83e8');
    const p = position || 'center';
    let colour;
    if (recipe.family === 'iridescent-pvd') {
      colour = p === 'top'
        ? mixColours(recipe.face, recipe.fixedPalette.magenta, 0.64)
        : p === 'bottom'
          ? mixColours(recipe.face, recipe.fixedPalette.cyan, 0.65)
          : mixColours(recipe.face, recipe.fixedPalette.violet, 0.54);
    } else if (recipe.family === 'anodized-alloy') {
      colour = p === 'top'
        ? mixColours(recipe.face, recipe.fixedPalette.violet, 0.30)
        : p === 'bottom'
          ? mixColours(recipe.face, recipe.fixedPalette.navy, 0.44)
          : mixColours(recipe.face, recipe.fixedPalette.blue, 0.22);
    } else if (recipe.family === 'brushed-copper') {
      colour = p === 'top' ? recipe.fixedPalette.amber
        : p === 'bottom' ? recipe.fixedPalette.ember : recipe.fixedPalette.copper;
    } else {
      colour = p === 'top'
        ? mixColours(recipe.face, recipe.fixedPalette.highlight, 0.26)
        : p === 'bottom'
          ? mixColours(recipe.face, '#11161b', 0.36)
          : mixColours(recipe.face, recipe.fixedPalette.steel, 0.16);
    }
    const rgb = hexRgb(colour);
    return [rgb[0], rgb[1], rgb[2], 255];
  }

  function renderMaterialSample(options, identity, themeColors, screenRadius, dpr, forceLow) {
    let styleName, paletteName;
    if (options && typeof options === 'object') {
      styleName = options['style'] || 'cyber';
      identity = options.identityColor || options.identity || '#8c83e8';
      themeColors = options.themeColors || {};
      paletteName = options.palette || 'theme';
      screenRadius = options.screenRadius === undefined
        ? (options.radius === undefined ? 16 : options.radius)
        : options.screenRadius;
      dpr = options.dpr === undefined ? 1 : options.dpr;
      forceLow = !!options.forceLow;
    } else {
      styleName = options || 'cyber';
      paletteName = 'theme';
      identity = identity || '#8c83e8';
      themeColors = themeColors || {};
      screenRadius = screenRadius === undefined ? 16 : screenRadius;
      dpr = dpr === undefined ? 1 : dpr;
    }
    const recipe = materialRecipe(styleName, themeColors, paletteName, identity);
    const tier = materialTier(screenRadius, forceLow);
    const sprite = materialSprite(recipe, tier, dpr);
    let pixels = [];
    if (sprite && sprite.canvas && typeof sprite.canvas.getContext === 'function') {
      const sampleCtx = sprite.canvas.getContext('2d');
      if (sampleCtx && typeof sampleCtx.getImageData === 'function') {
        try { pixels = Array.from(sampleCtx.getImageData(0, 0, sprite.width, sprite.height).data); } catch (_err) { pixels = []; }
      }
    }
    return {
      canvas: sprite ? sprite.canvas : null,
      width: sprite ? sprite.width : 0, height: sprite ? sprite.height : 0,
      pixels, tier, recipe, cache: materialCacheStats()
    };
  }

  function makeStars() {
    const a = [], c = ['#dfe6ff', '#dfe6ff', '#c9b6ff', '#a7c6ff', '#ffd9ef'];
    for (let i = 0; i < 110; i++) a.push({ x: (Math.random() - 0.5) * 1200, y: (Math.random() - 0.5) * 1200, r: Math.random() * 1.1 + 0.25, a: Math.random() * 0.7 + 0.25, tw: Math.random() * 1.6 + 0.4, ph: Math.random() * 6.28, c: c[i % c.length] });
    return a;
  }
  const STARS = makeStars();

  /* Relations that cross topics rather than describe one. The classic renderer keeps them
     visible and traversable but builds its *clustering* adjacency without them (`GCOMM_ADJ`
     in dashboard.js), because a single sparse `influences` edge otherwise fuses two unrelated
     topics into one connected component — one Community-Islands colour and one force centre
     for both. Same semantics here. */
  const CLUSTER_EXCLUDED_LABELS = { influences: true };
  function clustersAcross(link) {
    return !!(link && hasOwn(CLUSTER_EXCLUDED_LABELS, link.label));
  }

  function communities(nodes, links) {
    const adj = Object.create(null);
    // Traversal adjacency (hover neighbourhood, focus depth, bridges, betweenness) keeps every
    // relation; only the community BFS below reads `clusterAdj`.
    const clusterAdj = Object.create(null);
    const nodesById = new Map(nodes.map(node => [node.id, node]));
    nodes.forEach(n => { adj[n.id] = []; clusterAdj[n.id] = []; });
    links.forEach(l => {
      const s = linkEndpoint(l, 'source'), t = linkEndpoint(l, 'target');
      if (adj[s]) adj[s].push(t);
      if (adj[t]) adj[t].push(s);
      if (l.ghost || clustersAcross(l)) return;
      if (clusterAdj[s]) clusterAdj[s].push(t);
      if (clusterAdj[t]) clusterAdj[t].push(s);
    });
    // Respect clusters supplied with the data (a store that already knows its topics);
    // otherwise fall back to connected-component BFS, as the dashboard does.
    if (nodes.length && nodes.every(n => n.community !== undefined && n.community !== null)) return adj;
    const seen = new Set();
    const groups = [];
    nodes.forEach(n => {
      if (seen.has(n.id)) return;
      // Read head instead of Array#shift: shift() is O(n) per pop, which turns this BFS
      // quadratic on the large stores the dashboard is expected to open.
      const queue = [n.id];
      let head = 0;
      seen.add(n.id);
      while (head < queue.length) {
        const id = queue[head++];
        (clusterAdj[id] || []).forEach(next => { if (!seen.has(next)) { seen.add(next); queue.push(next); } });
      }
      // `queue` has accumulated the whole component by now, so it *is* the group.
      groups.push(queue);
    });
    /* Rank by size before the IDs become visible. `graphRenderLegend()` sorts communities by
       size and labels the largest "Cluster 1", while node colour indexes the palette by the
       community ID itself (`nodeColor` -> `commPal()[community % n]`). Assigning IDs in raw
       node order therefore let the legend describe one component with another's swatch
       whenever a smaller component happened to appear first in the payload. The classic
       renderer sorts its components the same way (`graphComputeCommunities` in dashboard.js),
       so largest == community 0 == palette slot 0 == "Cluster 1" on both paths. */
    groups.sort((a, b) => b.length - a.length);
    groups.forEach((group, index) => {
      group.forEach(id => { const node = nodesById.get(id); if (node) node.community = index; });
    });
    return adj;
  }

  function maxOf(values, floor) {
    // Math.max(...array) throws RangeError once the array outgrows the argument limit,
    // which a real store reaches long before the renderer gets slow.
    let best = floor;
    for (let i = 0; i < values.length; i++) if (values[i] > best) best = values[i];
    return best;
  }

  /* Brandes betweenness — which entity is the bridge whose loss would split a topic.
     Brandes is O(V·E); on a large store that is seconds of blocked main thread, so above
     BETWEENNESS_PIVOTS sources we run the standard pivot approximation over a deterministic,
     evenly-spaced sample. The score is only ever used as a *relative* size/highlight signal
     (it is normalised to the maximum), so a sampled estimate is fit for purpose. */
  const BETWEENNESS_PIVOTS = 220;
  const BETWEENNESS_BUDGET = 1.5e6;
  function betweenness(nodes, adj) {
    const bc = Object.create(null);
    nodes.forEach(n => { bc[n.id] = 0; });
    // Each pivot costs O(V) just to initialise its bookkeeping, so cap pivots by total work
    // as well as by count: without the budget a 60k-entity store blocks the main thread for
    // ~25s. This is a relative sizing signal, so fewer pivots degrades quality, not truth.
    const pivots = Math.max(1, Math.min(
      BETWEENNESS_PIVOTS,
      Math.floor(BETWEENNESS_BUDGET / Math.max(1, nodes.length))
    ));
    const stride = nodes.length > pivots ? Math.ceil(nodes.length / pivots) : 1;
    for (let index = 0; index < nodes.length; index += stride) {
      const src = nodes[index];
      const stack = [], pred = Object.create(null), sigma = Object.create(null);
      const dist = Object.create(null), delta = Object.create(null);
      nodes.forEach(n => { pred[n.id] = []; sigma[n.id] = 0; dist[n.id] = -1; delta[n.id] = 0; });
      sigma[src.id] = 1; dist[src.id] = 0;
      const queue = [src.id];
      let head = 0;
      while (head < queue.length) {
        const v = queue[head++];
        stack.push(v);
        (adj[v] || []).forEach(w => {
          if (dist[w] < 0) { dist[w] = dist[v] + 1; queue.push(w); }
          if (dist[w] === dist[v] + 1) { sigma[w] += sigma[v]; pred[w].push(v); }
        });
      }
      while (stack.length) {
        const w = stack.pop();
        pred[w].forEach(v => { delta[v] += (sigma[v] / sigma[w]) * (1 + delta[w]); });
        if (w !== src.id) bc[w] += delta[w];
      }
    }
    const max = maxOf(Object.values(bc), 1);
    nodes.forEach(n => { n.betweenness = bc[n.id] / max; });
    return bc;
  }

  /* Bridge edges (Tarjan): removing one disconnects part of the store. */
  function edgeKey(a, b) {
    const left = JSON.stringify([typeof a, String(a)]);
    const right = JSON.stringify([typeof b, String(b)]);
    return left < right ? left + '|' + right : right + '|' + left;
  }
  function findBridges(nodes, links, adj) {
    const disc = Object.create(null), low = Object.create(null);
    const parent = Object.create(null), bridges = new Set();
    const multiplicity = Object.create(null);
    links.forEach(link => {
      const s = linkEndpoint(link, 'source'), t = linkEndpoint(link, 'target');
      const key = edgeKey(s, t);
      multiplicity[key] = (multiplicity[key] || 0) + 1;
    });
    let timer = 0;
    // Iterative Tarjan. The recursive form recurses once per node along a path, so a
    // chain-shaped component of a few thousand entities overflows the call stack and takes
    // the whole render down with it — an explicit frame stack has no such ceiling.
    const visit = root => {
      const frames = [{ u: root, i: 0 }];
      disc[root] = low[root] = ++timer;
      while (frames.length) {
        const frame = frames[frames.length - 1];
        const u = frame.u, neighbors = adj[u] || [];
        if (frame.i < neighbors.length) {
          const v = neighbors[frame.i++];
          if (!disc[v]) {
            parent[v] = u;
            disc[v] = low[v] = ++timer;
            frames.push({ u: v, i: 0 });
          } else if (v !== parent[u]) {
            low[u] = Math.min(low[u], disc[v]);
          }
          continue;
        }
        frames.pop();
        const p = parent[u];
        if (p !== undefined) {
          low[p] = Math.min(low[p], low[u]);
          const key = edgeKey(p, u);
          if (low[u] > disc[p] && multiplicity[key] === 1) {
            bridges.add(edgeKey(p, u));
          }
        }
      }
    };
    nodes.forEach(n => { if (!disc[n.id]) visit(n.id); });
    links.forEach(l => {
      const s = linkEndpoint(l, 'source'), t = linkEndpoint(l, 'target');
      l.bridge = bridges.has(edgeKey(s, t));
    });
    return bridges;
  }

  function create(el, options) {
    if (typeof ForceGraph === 'undefined') throw new Error('force-graph not loaded');
    if (!el || typeof el.getAttribute !== 'function') throw new Error('graph container missing');
    const opts = options || {};
    const state = {
      // Named `styleName`, not `style`: scripts/externalize_dashboard_assets.py scans this
      // asset for runtime inline-style mutation with a text pattern, and a plain data field
      // by the shorter name reads as one. The longer name keeps that gate honest.
      styleName: 'cyber', colorBy: 'community', palette: 'theme',
      overrides: Object.create(null), themeColors: Object.create(null),
      settings: Object.assign({}, PRESETS.compact, {
        mode: 'compact', labels: false, flow: true, frozen: false,
      }),
      minDegree: 1, showUnlinked: true, layers: { temporal: true, entity: true, causal: true, semantic: true, code: false },
      path: null, asOf: null, ghost: true, sizeBy: 'degree', bridges: false, suggestions: false,
      collapse: 'auto', renderMode: opts.renderMode === 'full' || opts.renderMode === 'all' ? 'full' : 'overview'
    };
    let raw = { nodes: [], links: [], suggestions: [], communities: [], community_bridges: [], meta: {} };
    let adj = Object.create(null), liveAdj = Object.create(null), hilite = null, hoverSet = null, maxDeg = 1;
    let selectedLinkId = null, selectedNodeId = null;
    // The classic renderer treats label density as a hard ranked cap, not merely a looser
    // degree threshold. Keeping chosen IDs outside the paint callback bounds fillText work.
    let labelRanks = new Map();
    let pendingLabels = [];
    let zoom = 1, collapsed = false;
    /* Recomputed from the *rendered* data on every render, exactly as the classic path
       recomputes GPERF — filters and focus can take a huge store down to a small view. */
    let large = false, dense = false, materialLow = false;
    let staticFullLayout = false, fullLayoutDirty = true;
    /* The node/link arrays last handed to force-graph. Seeding is not free: the vendor copies
       the data in and d3 resets the simulation alpha to 1, so a paint-only change would restart
       the whole layout. See `sameData`/`render`. */
    let seeded = null;
    let clusterExpandTimer = 0;
    let destroyed = false, running = true, fitTimer = 0, suspended = 0, pendingRender = null;
    const nodeClickArbiter = createNodeClickArbiter(
      node => { if (!destroyed && opts.onNodeClick) opts.onNodeClick(node); },
      opts.onNodeDoubleClick
        ? node => { if (!destroyed) opts.onNodeDoubleClick(node); }
        : null,
    );
    let physicsFrame = 0, physicsReheatPending = false;
    let softAlphaTimer = 0, initialFitFrame = 0;
    let suppressNodeClickAfterDrag = false, dragClickFrame = 0;
    const hasBrowserFrameClock = typeof window !== 'undefined'
      && typeof window.requestAnimationFrame === 'function';
    const requestFrame = hasBrowserFrameClock
      ? window.requestAnimationFrame.bind(window)
      : callback => setTimeout(callback, 0);
    const cancelFrame = typeof window !== 'undefined' && typeof window.cancelAnimationFrame === 'function'
      ? window.cancelAnimationFrame.bind(window)
      : clearTimeout;
    let betweennessReady = false;
    const fg = ForceGraph()(el);
    const api = {};
    let knowledgePresentation = null;
    const nodeOpacity = id => knowledgePresentation?.nodeOpacity.get(id) ?? 1;
    const linkOpacity = id => knowledgePresentation?.linkOpacity.get(id) ?? 1;
    const dimLink = (color, link) => color.replace(/,([\d.]+)\)$/, (_, opacity) => ',' + Number(opacity) * linkOpacity(link.id) + ')');
    function updateLabelRanks(nodes) {
      if (!state.settings.labels) { labelRanks = new Map(); return; }
      const heat = knowledgePresentation?.attention?.nodes;
      const limit = Math.max(1, Math.round(Number(state.settings.labelDensity) || 40));
      const original = opts.originalLabelPlacement?.();
      labelRanks = new Map(nodes.filter(n => !n.cluster && !n.ghost && !n.layout_anchor && nodeOpacity(n.id) > 0)
        .sort((a, b) => (heat?.get(b.id) ?? 0) - (heat?.get(a.id) ?? 0)
          || (original ? 0 : Math.max(b.nodeImportance?.value || 0, b.visual_jev_weight || 0)
            - Math.max(a.nodeImportance?.value || 0, a.visual_jev_weight || 0))
          || (b.degree || 0) - (a.degree || 0) || (b.betweenness || 0) - (a.betweenness || 0)
          || String(a.id).localeCompare(String(b.id)))
        .slice(0, limit).map((n, rank) => [n.id, rank]));
    }

    function paintVisualAttention(ctx, scale) {
      const attention = knowledgePresentation?.attention;
      if (!attention?.nodes.size) return;
      const { nodes, links } = fg.graphData();
      ctx.save();
      try {
        ctx.lineCap = 'round';
        for (const link of links) {
          const strength = attention.links.get(link.id);
          const { source, target } = link;
          if (!strength || link.ghost || link.suggested || !linkOpacity(link.id)
              || ![source?.x, source?.y, target?.x, target?.y].every(Number.isFinite)) continue;
          ctx.strokeStyle = alpha('#9671E8', (0.22 + 0.50 * strength) * linkOpacity(link.id));
          ctx.lineWidth = (2.6 + 2 * strength) / scale;
          ctx.beginPath();
          ctx.moveTo(source.x, source.y);
          const control = link.__controlPoints;
          if (control?.length === 2) ctx.quadraticCurveTo(...control, target.x, target.y);
          else if (control?.length === 4) ctx.bezierCurveTo(...control, target.x, target.y);
          else ctx.lineTo(target.x, target.y);
          ctx.stroke();
        }
        for (const node of nodes) {
          const strength = attention.nodes.get(node.id);
          if (strength && nodeOpacity(node.id) && [node.x, node.y, node.radius].every(Number.isFinite)) {
            strokeCircle(ctx, node.x, node.y, node.radius + 1.15 / scale, alpha('#9671E8', 0.30 + 0.52 * strength), 1.1 / scale);
          }
        }
      } finally { ctx.restore(); }
    }
    el.addEventListener('wheel', softenTrackpadPinch, { capture: true, passive: false });

    let activeDragNode = null;

    function setActiveDragNode(node) {
      activeDragNode = node || null;
    }

    let velocityGuardForce = null;

    function makeVelocityGuardForce() {
      const force = () => limitGraphVelocity(force.nodes || fg.graphData().nodes || [], graphVelocityLimit(state.settings.link));
      force.initialize = nodes => { force.nodes = nodes; };
      return force;
    }

    function installVelocityGuard() {
      if (!velocityGuardForce) velocityGuardForce = makeVelocityGuardForce();
      // Keep this boundary available to dependency-light callers too. In a browser D3
      // invokes it after the motion forces; in the Node/static harness it still provides
      // the same finite-value and shared-scale contract when D3 is absent.
      fg.d3Force('velocityGuard', null);
      fg.d3Force('velocityGuard', velocityGuardForce);
    }

    function updateZoomFloor(bbox, padding = 40) {
      const scale = fitScale(bbox, el.clientWidth, el.clientHeight, padding);
      if (scale !== null) fg.minZoom(scale * MIN_ZOOM_FIT_FRACTION);
      return scale;
    }

    function autoFit(duration, padding) {
      const bbox = fg.getGraphBbox(node => nodeOpacity(node.id) > 0);
      for (const { layout_anchor: anchor } of fg.graphData().nodes) {
        if (!bbox || !anchor) continue;
        bbox.x[0] = Math.min(bbox.x[0], anchor.x - anchor.radius);
        bbox.x[1] = Math.max(bbox.x[1], anchor.x + anchor.radius);
        bbox.y[0] = Math.min(bbox.y[0], anchor.y - anchor.radius);
        bbox.y[1] = Math.max(bbox.y[1], anchor.y + anchor.radius);
      }
      const scale = updateZoomFloor(bbox, padding);
      if (scale === null) return;
      fg.centerAt((bbox.x[0] + bbox.x[1]) / 2, (bbox.y[0] + bbox.y[1]) / 2, duration);
      fg.zoom(scale, duration);
    }

    function cancelAutoFit() {
      clearTimeout(fitTimer);
      fitTimer = 0;
      cancelFrame(initialFitFrame);
      initialFitFrame = 0;
    }

    function suppressNodeClick() {
      suppressNodeClickAfterDrag = true;
      cancelFrame(dragClickFrame);
      // force-graph dispatches its synthetic click from pointer-up on the next animation
      // frame. Clear after that frame, not a zero-delay timer, so dragging a node can never
      // open the click-only connections panel.
      dragClickFrame = requestFrame(() => {
        suppressNodeClickAfterDrag = false;
        dragClickFrame = 0;
      });
    }

    /* Reduced motion still controls cosmetic animation and camera transitions. Physics is
       deliberately controlled by the visible Freeze switch instead: otherwise the switch can
       say "off" while an OS preference silently leaves every graph static. */
    function reduced() {
      if (typeof opts.reducedMotion === 'function') return !!opts.reducedMotion();
      try {
        return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
      } catch (e) { return false; }
    }
    /* force-graph already keeps redrawing while the simulation runs or any link still has
       particles in flight, so `autoPauseRedraw(false)` is only needed for paint this engine
       does behind its back: the galaxy starfield lives in onRenderFramePre and is invisible
       to that change detection. Everywhere else, letting force-graph park the redraw is what
       keeps a settled graph off the CPU. */
    function needsContinuousFrames() {

      return !reduced() && state.styleName === 'galaxy' && !large;
    }
    /* Betweenness is the one analysis that is superlinear in the store size, and nothing in
       the default view consumes it — the bridge overlay and betweenness-sizing are both off.
       Computing it lazily keeps opening the graph cheap; the first toggle pays for it once. */
    function ensureBetweenness() {
      if (betweennessReady) return;
      betweennessReady = true;
      betweenness(raw.nodes, liveAdj && Object.keys(liveAdj).length ? liveAdj : adj);
    }
    /* Apply a batch of setters with exactly one render at the end. Each public setter renders
       on its own, so a single dashboard sync used to cost six full re-simulations (and six
       zoom-to-fit timers). The caller also states the intent explicitly, because the merged
       intent of the individual setters is not the caller's: `setSettings` asks for a reheat
       whenever the patch carries a physics key, and the dashboard's sync hands it the whole
       GSET — so it would reheat even on a `render(false, false)` refresh. */
    function batch(fn, fit, reheat) {
      suspended++;
      try { fn(api); } finally {
        suspended--;
        const queuedPhysics = physicsReheatPending;
        physicsReheatPending = false;
        const preservePositions = Boolean(pendingRender && pendingRender[3]);
        pendingRender = null;
        render(!!fit, !!reheat || queuedPhysics, false, preservePositions);
      }
    }

    /* Priority mirrors the classic renderer's graphTypeColor(): an explicit user override wins,
       then a non-classic style's own palette, then the *active theme*. The theme tier is the
       reason `themeColors` exists — it cannot be folded into `overrides`, which outrank
       STYLE_PAL. The dashboard owns the CSS custom properties (`--entity-*`), so it supplies
       the resolved values through setThemeColors() on every applyTheme()/graphRecolor();
       THEME_ETYPE stays only as the standalone-embed fallback for a caller that never does. */
    function etypeColor(type) {
      const override = hasOwn(state.overrides, type) ? state.overrides[type] : null;
      if (typeof override === 'string' && override) return override;
      const stylePalette = state.styleName !== 'classic' ? STYLE_PAL[state.styleName] : null;
      const styled = stylePalette && hasOwn(stylePalette, type) ? stylePalette[type] : null;
      if (typeof styled === 'string' && styled) return styled;
      const themed = hasOwn(state.themeColors, type) ? state.themeColors[type] : null;
      if (typeof themed === 'string' && themed) return themed;
      return hasOwn(THEME_ETYPE, type) ? THEME_ETYPE[type] : '#8c83e8';
    }
    function selectedPalette() {
      const palette = hasOwn(PALETTES, state.palette) ? PALETTES[state.palette] : null;
      if (!palette) return null;
      const values = Object.values(palette).filter(value => typeof value === 'string' && value);
      return values.length ? values : null;
    }
    /* A palette is a colour family, not merely an entity-type override. Previously the
       default Community and Connections modes skipped `overrides`, so choosing Aurora,
       Ocean, Ember, or High contrast changed no pixels unless the user also discovered the
       separate Entity type selector. Use the selected family in every node-colour mode;
       Theme retains the active style's deliberately tuned defaults. */
    function commPal() {
      return selectedPalette() || COMMUNITY_PALS[state.styleName] || COMMUNITY_PALS.classic;
    }
    function heatColor(node) {
      const t = (node.rank || 0) / Math.max(1, raw.nodes.length - 1);
      const colors = selectedPalette() || GRAPH_HEAT;
      return colors[Math.min(colors.length - 1, Math.floor(t * colors.length))];
    }
    function nodeColor(node) {
      if (node.authority === 'codegraph' && state.themeColors.material_code) return state.themeColors.material_code;
      if (node.authority === 'codegraph' && node.properties?.recordKind === 'file') return '#8d61ff';
      if (state.colorBy === 'community') { const p = commPal(); return p[(node.community || 0) % p.length]; }
      if (state.colorBy === 'connections') return heatColor(node);
      return etypeColor(node.etype);
    }
    function layerColor(layer) {
      const layers = STYLE_LAYERS[state.styleName] || STYLE_LAYERS.classic;
      return (hasOwn(layers, layer) && layers[layer]) || '#8c83e8';
    }

    function born(item) { return temporalValue(item, 'valid_from', -Infinity); }
    function closed(item) { return temporalValue(item, 'valid_to', null); }
    function aliveAt(item, date) {
      const start = born(item), end = closed(item);
      return start <= date && (end === null || end > date);
    }

    function collapsedData(nodes, links) {
      const groups = new Map();
      nodes.forEach(n => {
        const c = communityKey(n);
        if (!groups.has(c)) groups.set(c, {
          id: 'cluster-' + c, cluster: true, community: n.community || 0,
          community_id: c, name: (n.topic || 'Cluster ' + (Number(n.community || 0) + 1)),
          etype: n.etype, members: 0, degree: 0, betweenness: 0,
          gravity_mass: 0, visual_radius: 0, x: 0, y: 0,
          _position_mass: 0, _fallback_x: 0, _fallback_y: 0, _fallback_count: 0,
          _live_members: 0, anchor_role: null
        });
        const group = groups.get(c);
        if (n.anchor_role === 'global') group.anchor_role = 'global';
        else if (n.anchor_role === 'community' && group.anchor_role !== 'global') {
          group.anchor_role = 'community';
        }
        group.members++;
        if (!n.ghost) group._live_members++;
        group.degree += n.degree || 0;
        const mass = n.ghost ? 0 : finitePositive(n.gravity_mass, 1, 1000);
        group.gravity_mass += mass;
        if (Number.isFinite(n.x) && Number.isFinite(n.y)) {
          if (mass) {
            group.x += n.x * mass;
            group.y += n.y * mass;
            group._position_mass += mass;
          } else {
            group._fallback_x += n.x;
            group._fallback_y += n.y;
            group._fallback_count++;
          }
        }
        group.betweenness = Math.max(group.betweenness, n.betweenness || 0);
      });
      const cnodes = [...groups.values()];
      cnodes.forEach(node => {
        node.ghost = node._live_members === 0;
        node.visual_radius = node.ghost ? 0 : radiusFromGravityMass(node.gravity_mass);
        if (node._position_mass) {
          node.x /= node._position_mass;
          node.y /= node._position_mass;
        } else if (node._fallback_count) {
          node.x = node._fallback_x / node._fallback_count;
          node.y = node._fallback_y / node._fallback_count;
        } else {
          node.x = undefined;
          node.y = undefined;
        }
        delete node._position_mass;
        delete node._fallback_x;
        delete node._fallback_y;
        delete node._fallback_count;
        delete node._live_members;
      });
      const seen = Object.create(null);
      const clinks = [];
      // Indexed lookup, not Array#find per endpoint: auto-collapse fires on every zoom-out,
      // and the scan made that O(nodes x links) — a visible freeze on a real store.
      const byId = new Map(raw.nodes.map(n => [n.id, n]));
      links.forEach(l => {
        const s = byId.get(linkEndpoint(l, 'source'));
        const t = byId.get(linkEndpoint(l, 'target'));
        if (!s || !t) return;
        const a = 'cluster-' + communityKey(s), b = 'cluster-' + communityKey(t);
        if (a === b) return;
        const key = a < b ? a + '|' + b : b + '|' + a;
        if (seen[key]) { seen[key].weight++; return; }
        const link = { source: a, target: b, layer: l.layer, weight: 1, aggregate: true };
        seen[key] = link;
        clinks.push(link);
      });
      return { nodes: cnodes, links: clinks };
    }

    function visible() {
      const keepLayer = l => {
        const layers = state.layers;
        return !layers || !hasOwn(layers, l.layer) || layers[l.layer] !== false;
      };
      let nodes = raw.nodes.filter(n => (n.degree > 0 && n.degree >= state.minDegree)
        || (state.showUnlinked && n.degree === 0));
      if (state.repo) {
        nodes = nodes.filter(n => [n.repo, n.topic, nodeName(n)]
          .filter(Boolean)
          .join(' ')
          .toLowerCase()
          .includes(state.repo));
      }
      if (state.asOf !== null) {
        const live = nodes.filter(n => aliveAt(n, state.asOf) && !n._historyGhost);
        const ghosts = state.ghost ? nodes.filter(n => (n._historyGhost || !aliveAt(n, state.asOf)) && born(n) <= state.asOf).map(n => Object.assign(n, { ghost: true })) : [];
        live.forEach(n => { n.ghost = false; });
        nodes = live.concat(ghosts);
      } else {
        nodes.forEach(n => { n.ghost = n._historyGhost === true; });
        if (!state.ghost) nodes = nodes.filter(n => !n.ghost);
      }
      const ids = new Set(nodes.map(n => n.id));
      let links = raw.links.filter(l => keepLayer(l) && ids.has(linkEndpoint(l, 'source')) && ids.has(linkEndpoint(l, 'target')));
      if (state.asOf !== null) {
        links.forEach(l => { l.ghost = l._historyGhost === true || !aliveAt(l, state.asOf); });
        if (!state.ghost) links = links.filter(l => !l.ghost);
        links = links.filter(l => born(l) <= state.asOf);
      } else {
        links.forEach(l => { l.ghost = l._historyGhost === true; });
        if (!state.ghost) links = links.filter(l => !l.ghost);
      }
      if (state.suggestions && raw.suggestions) {
        raw.suggestions.forEach(s => {
          const source = linkEndpoint(s, 'source'), target = linkEndpoint(s, 'target');
          if (ids.has(source) && ids.has(target)) links = links.concat([Object.assign({}, s, { source, target, layer: 'semantic', suggested: true })]);
        });
      }
      if (collapsed && state.renderMode !== 'full') return collapsedData(nodes, links.filter(l => !l.suggested));
      return { nodes, links };
    }

    function applyForces() {
      /* Extremely large complete snapshots use the deterministic fallback, but a normal
         full graph remains a live layout. The previous `renderMode === 'full'` guard removed
         every force and pinned every node, which is why the gravity slider could read 98
         while the canvas stayed on a wide ring. */
      if (staticFullLayout) {

        fg.d3Force('charge', null);
        fg.d3Force('link', null);
        fg.d3Force('x', null);
        fg.d3Force('y', null);
        fg.d3Force('radial', null);
        fg.d3Force('collide', null);
        fg.d3Force('velocityGuard', null);
        fg.d3Force('codeCategories', null);
        return;
      }
      const s = state.settings, mode = s.mode || 'compact';
      let link = fg.d3Force('link');
      if (!link && typeof d3 !== 'undefined' && d3.forceLink) {
        link = d3.forceLink().id(node => node.id);
        fg.d3Force('link', link);
      }
      fg.d3Force('radial', null);
      const layoutNodes = fg.graphData().nodes || [];
      const layoutById = new Map(layoutNodes.map(node => [node.id, node]));
      const magneticLayout = layoutNodes.some(node => node.layout_anchor?.curveRadius != null);

      let charge = fg.d3Force('charge');
      if (!charge && typeof d3 !== 'undefined' && d3.forceManyBody) {
        charge = d3.forceManyBody();
        fg.d3Force('charge', charge);
      }
      const baseRepel = mode === 'communities' ? Math.max(10, s.repel * 0.68) : s.repel;
      // Repulsion uses the saved control directly; pane width never retunes it.
      if (charge && charge.strength) charge.strength(-baseRepel);
      if (link && link.distance) link.distance(edge => {
        const distance = semanticRelationshipDistance(edge, s.link, (PRESETS[mode] || PRESETS.compact).link);
        if (!magneticLayout || edge.ghost || edge.suggested) return distance;
        const from = layoutById.get(linkEndpoint(edge, 'source'))?.community_id;
        const to = layoutById.get(linkEndpoint(edge, 'target'))?.community_id;
        return from != null && to != null && from !== to ? distance * 1.17 : distance;
      });
      if (link && link.strength) link.strength(edge => relationshipSpring(edge, layoutById));
      if (fg.d3VelocityDecay) fg.d3VelocityDecay(large ? 0.45 : 0.38);
      if (typeof d3 === 'undefined') {
        installVelocityGuard();
        return;
      }
      /* The layout buttons are arrangements, not just five nearby slider presets. Keep the
         ordinary force settings as the local texture, then give each named mode its own
         geometry so switching modes is visible even when the graph has only one component.
         Centering must stay gentle and origin-based: a function target at a distant grid
         slot would fight an explicit drag, and a released node must stay where the user
         dropped it (the e2e drag-release contract). */
      if (mode === 'communities') {
        const communityKeys = [], seenCommunities = new Set();
        layoutNodes.forEach(node => {
          const key = Number.isFinite(node.community) ? node.community : 0;
          if (!seenCommunities.has(key)) { seenCommunities.add(key); communityKeys.push(key); }
        });
        communityKeys.sort((a, b) => a - b);
        const columns = Math.max(1, Math.ceil(Math.sqrt(communityKeys.length)));
        const rows = Math.max(1, Math.ceil(communityKeys.length / columns));
        const gap = Math.max(180, (Number(s.link) || 16) * 10);
        const targets = new Map();
        communityKeys.forEach((key, index) => {
          const column = index % columns, row = Math.floor(index / columns);
          targets.set(key, {
            x: (column - (columns - 1) / 2) * gap,
            y: (row - (rows - 1) / 2) * gap * 0.72,
          });
        });

        const centering = Math.max(0.04, (Number(s.gravity) || 0) / 100)
         ;
        fg.d3Force('x', d3.forceX(0).strength(centering));
        fg.d3Force('y', d3.forceY(0).strength(centering));
      } else if (mode === 'radial' && d3.forceRadial) {
        const outerRadius = Math.max(180, Math.min(360, Math.sqrt(Math.max(1, layoutNodes.length)) * 18 + (Number(s.link) || 16) * 4));
        const degreeScale = Math.max(1, maxOf(layoutNodes.map(node => node.degree || 0), 1));
        const centering = Math.max(0.05, (Number(s.gravity) || 0) / 500)
         ;
        fg.d3Force('x', d3.forceX(0).strength(centering));
        fg.d3Force('y', d3.forceY(0).strength(centering));
        fg.d3Force('radial', d3.forceRadial(node => {
          const hubness = Math.max(0, Math.min(1, (node.degree || 0) / degreeScale));
          return 34 + (outerRadius - 34) * (1 - hubness);
        }).strength(0.72));
      } else if (mode === 'constellation') {
        const positions = new Map(), total = Math.max(1, layoutNodes.length - 1);
        const reach = Math.max(160, Math.min(330, 80 + Math.sqrt(Math.max(1, layoutNodes.length)) * 10));
        layoutNodes.forEach((node, index) => {
          const rank = Number.isFinite(node.rank) ? node.rank : index;
          const fraction = Math.max(0, Math.min(1, rank / total));
          const angle = index * 2.399963229728653;
          const radius = 48 + fraction * reach;
          positions.set(node.id, { x: Math.cos(angle) * radius * 1.18, y: Math.sin(angle) * radius * 0.76 });
        });
        const target = node => positions.get(node.id) || { x: 0, y: 0 };

        const targetStrength = 0.18;
        fg.d3Force('x', d3.forceX(node => target(node).x).strength(targetStrength));
        fg.d3Force('y', d3.forceY(node => target(node).y).strength(targetStrength));
      } else {
        const baseCentering = mode === 'compact'
          ? Math.max(0.24, (Number(s.gravity) || 0) / 100)
          : Math.max(0.06, (Number(s.gravity) || 0) / 100);

        const centering = baseCentering;
        fg.d3Force('x', d3.forceX(0).strength(centering));
        fg.d3Force('y', d3.forceY(0).strength(centering));
      }
      /* One collision pass on a large graph, two otherwise — the classic path's
         `.iterations(GPERF.large?1:2)`. The second pass costs another full quadtree traversal
         per node on every tick, and a large store pays that on the initial layout and on every
         reheat, which is exactly where it is least affordable. */
      if (d3.forceCollide) fg.d3Force('collide', d3.forceCollide(n => (n.layout_anchor?.collisionRadius ?? n.layout_anchor?.radius ?? n.radius) + 1.5).iterations(large ? 1 : 2));
      fg.d3Force('codeCategories', codeCategoryForce(layoutNodes));
      /* D3 applies forces in insertion order. Register the guard after every motion force so
         it is the final velocity boundary. A drag then removes it with every other global force. */
      installVelocityGuard();
    }

    function clearPinnedPositions(data) {
      data.nodes.forEach(node => {
        node.x = undefined;
        node.y = undefined;
        node.vx = undefined;
        node.vy = undefined;
        node.fx = undefined;
        node.fy = undefined;
      });
    }

    function pinLayoutAnchors(nodes) {
      for (const node of nodes) {
        const anchor = node.layout_anchor;
        if (!anchor) continue;
        node.x = node.fx = anchor.x;
        node.y = node.fy = anchor.y;
      }
    }

    function releasePinnedPositions(data) {
      data.nodes.forEach(node => {
        node.fx = undefined;
        node.fy = undefined;
        node.vx = Number.isFinite(node.vx) ? node.vx : 0;
        node.vy = Number.isFinite(node.vy) ? node.vy : 0;
      });
    }

    function pinFullGraphLayout(data) {
      /* The rare fallback above the live-force ceiling is deterministic and bounded, but it
         must still answer the tuning controls. A centred grid avoids the old empty-core ring;
         higher gravity compacts it, while repel/link/node-size determine local spacing. */
      const groups = new Map();
      data.nodes.forEach(node => {
        const key = `${node.community || 0}:${node.etype || 'entity'}`;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(node);
      });
      const ordered = [...groups.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
      const s = state.settings;
      const repel = Math.max(0, Number(s.repel) || 0);
      const link = Math.max(4, Number(s.link) || 4);
      const nodeSize = Math.max(1, Number(s.size) || 5);
      const gravity = Number(s.gravity);
      const normalizedGravity = Number.isFinite(gravity) ? Math.max(0, Math.min(1, gravity / 400)) : 0;
      const compactness = 1.75 - (1.75 - 0.18) * normalizedGravity;
      const localGap = (4 + nodeSize * 1.6 + Math.sqrt(repel) * 0.8 + link * 0.16)
        * compactness;
      const columns = Math.max(1, Math.ceil(Math.sqrt(ordered.length)));
      const largestGroup = ordered.reduce((largest, [, nodes]) => Math.max(largest, nodes.length), 1);
      const cell = Math.max(90, Math.sqrt(largestGroup) * localGap * 2.4 + link * 3)
        * compactness;
      ordered.forEach(([, nodes], groupIndex) => {
        nodes.sort((a, b) => (b.degree || 0) - (a.degree || 0) || String(a.id).localeCompare(String(b.id)));
        const column = groupIndex % columns;
        const row = Math.floor(groupIndex / columns);
        const centerX = (column - (columns - 1) / 2) * cell;
        const centerY = (row - (Math.ceil(ordered.length / columns) - 1) / 2) * cell * 0.72;
        const nodeColumns = Math.max(1, Math.ceil(Math.sqrt(nodes.length)));
        const nodeRows = Math.ceil(nodes.length / nodeColumns);
        nodes.forEach((node, index) => {
          /* A spiral makes a large single community read as an empty-core ring. Pack the
             deterministic fallback around its group centre instead, preserving every node
             while keeping the complete graph visually centred and bounded. */
          const x = centerX + ((index % nodeColumns) - (nodeColumns - 1) / 2) * localGap;
          const y = centerY + (Math.floor(index / nodeColumns) - (nodeRows - 1) / 2) * localGap;
          node.x = x;
          node.y = y;
          node.vx = 0;
          node.vy = 0;
          node.fx = x;
          node.fy = y;
        });
      });
    }

    function styleBackground(ctx, scale) {
      if (state.styleName === 'galaxy') {
        /* Matches the classic path's `if(GPERF.large)return`. Paired with the `large` term in
           needsContinuousFrames(), this is what lets a big galaxy graph settle: the starfield
           is the only paint force-graph cannot see, so once it is skipped there is nothing
           left that requires a frame the vendor would not have scheduled itself. */
        if (large) return;
        const t = performance.now() / 1000;
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        for (let i = 0; i < STARS.length; i++) {
          const s = STARS[i], al = s.a * (0.5 + 0.5 * Math.sin(t * s.tw + s.ph));
          if (al <= 0.02) continue;
          ctx.globalAlpha = al;
          ctx.beginPath();
          ctx.arc(s.x, s.y, s.r, 0, 6.2832);
          ctx.fillStyle = s.c;
          ctx.fill();
        }
        ctx.restore();
      } else if (state.styleName === 'solar') {
        ctx.save();
        const g = ctx.createRadialGradient(0, 0, 2, 0, 0, 130);
        g.addColorStop(0, 'rgba(255,192,112,.20)');
        g.addColorStop(0.6, 'rgba(255,150,80,.05)');
        g.addColorStop(1, 'rgba(255,150,80,0)');
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(0, 0, 130, 0, 6.2832);
        ctx.fill();
        ctx.strokeStyle = 'rgba(255,190,120,.10)';
        ctx.lineWidth = 1 / scale;
        [72, 132, 200, 286, 384].forEach(r => { ctx.beginPath(); ctx.ellipse(0, 0, r, r * 0.66, 0, 0, 6.2832); ctx.stroke(); });
        ctx.restore();
      }
    }

    function nodePaintRadius(node) {
      const radius = Number(node && node.radius);
      if (!Number.isFinite(radius)) return 0;
      return radius;
    }

    function styleNode(node, ctx, scale) {
      if (node.layout_anchor || !Number.isFinite(node.x) || !Number.isFinite(node.y)) return;
      const focus = hoverSet && hoverSet.size > 1, neighbor = focus && hoverSet.has(node.id), dim = focus && !neighbor;
      let r = nodePaintRadius(node);
      const col = node.color;
      ctx.globalAlpha = (node.ghost ? 0.22 : (dim ? 0.12 : 1)) * nodeOpacity(node.id);
      if (node.ghost) {
        ctx.lineWidth = 1.1 / scale;
        ctx.strokeStyle = col;
        ctx.beginPath(); ctx.arc(node.x, node.y, r, 0, 6.2832); ctx.stroke();
        ctx.globalAlpha = 1;
        return;
      }
      if (node.cluster) {
        const g = ctx.createRadialGradient(node.x, node.y, r * 0.2, node.x, node.y, r * 1.5);
        g.addColorStop(0, alpha(col, 0.9));
        g.addColorStop(0.7, alpha(col, 0.35));
        g.addColorStop(1, alpha(col, 0));
        ctx.fillStyle = g;
        ctx.beginPath(); ctx.arc(node.x, node.y, r * 1.5, 0, 6.2832); ctx.fill();
        ctx.fillStyle = contrastOn(col);
        ctx.font = '600 ' + Math.max(3, r * 0.55) + 'px system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(String(node.members), node.x, node.y);
        pendingLabels.push({ x: node.x, y: node.y + r * 1.5 + r * 0.5, text: nodeName(node), cluster: true, scale, r });
        ctx.textAlign = 'left';
        ctx.globalAlpha = 1;
        return;
      }
      if (state.bridges && node.betweenness > 0.35) {
        ctx.save();
        ctx.strokeStyle = alpha('#ff5c7a', 0.75);
        ctx.lineWidth = 1.2 / scale;
        ctx.setLineDash([2 / scale, 2 / scale]);
        ctx.beginPath(); ctx.arc(node.x, node.y, r + 3 / scale, 0, 6.2832); ctx.stroke();
        ctx.restore();
      }
      /* Material gradients, grain, and halos live in the bounded sprite cache. The direct
         fallback preserves them when detached canvases are unavailable, while a large graph
         forces the gradient-free signature tier. */
      let nodeMaterial;
      const currentTurnHeat = turnHeatIntensity(node);
      const solarpunkMaterial = solarpunkMaterialRecipe(node, state.themeColors, col);

      if (solarpunkMaterial) {
        nodeMaterial = solarpunkMaterial;
        paintMaterialSurface(ctx, node.x, node.y, r, scale, nodeMaterial,
          materialLow, false);
      } else if (state.styleName === 'galaxy') {
        nodeMaterial = materialRecipe('galaxy', state.themeColors, state.palette, col);
        paintMaterialSurface(ctx, node.x, node.y, r, scale, nodeMaterial,
          materialLow, false);
      } else if (state.styleName === 'solar') {
        const sun = node.rank === 0;
        nodeMaterial = materialRecipe(
          'solar', state.themeColors, state.palette,
          sun ? mixColours(col, '#d38b43', 0.46) : col
        );
        paintMaterialSurface(ctx, node.x, node.y, r, scale, nodeMaterial,
          materialLow, false);
      } else if (state.styleName === 'cyber') {
        /* Cyberpunk owns a broad, fixed cyan→violet→magenta PVD face. Palette colour is kept
           out of that film and appears only in the slim identity ring. */
        nodeMaterial = materialRecipe('cyber', state.themeColors, state.palette, col, node);
        paintMaterialSurface(ctx, node.x, node.y, r, scale, nodeMaterial,
          materialLow, false);
      } else {
        nodeMaterial = materialRecipe('classic', state.themeColors, state.palette, col);
        paintMaterialSurface(ctx, node.x, node.y, r, scale, nodeMaterial,
          materialLow, false);
        if (node.hub) { ctx.lineWidth = 0.8 / scale; ctx.strokeStyle = node.stroke; ctx.stroke(); }
      }

      if (currentTurnHeat > 0) {
        ctx.save();
        ctx.globalAlpha *= currentTurnHeat;
        ctx.lineWidth = 1.7 / scale;
        ctx.strokeStyle = alpha('#b8a6ff', 0.92);
        ctx.beginPath(); ctx.arc(node.x, node.y, r + 3.4 / scale, 0, 6.2832); ctx.stroke();
        ctx.lineWidth = 0.75 / scale;
        ctx.strokeStyle = alpha('#b8a6ff', 0.48);
        ctx.beginPath(); ctx.arc(node.x, node.y, r + 5.8 / scale, 0, 6.2832); ctx.stroke();
        ctx.restore();
      }
      if (node.id === selectedNodeId) {
        strokeCircle(ctx, node.x, node.y, r + 3 / scale, '#c296ff', 2 / scale);
      } else if (node.id === hilite) {
        // Hover leaves both source colors and the selection marker distinct.
        fillCircle(ctx, node.x, node.y, r * 0.76, alpha('#ffffff', 0.065));
        ctx.lineWidth = 1.15 / scale;
        ctx.strokeStyle = alpha(nodeMaterial.sheen, 0.98);
        ctx.beginPath(); ctx.arc(node.x, node.y, r + 1.35 / scale, 0, 6.2832); ctx.stroke();
        ctx.lineWidth = 0.55 / scale;
        ctx.strokeStyle = alpha(nodeMaterial.identity, 0.92);
        ctx.beginPath(); ctx.arc(node.x, node.y, r + 2.45 / scale, 0, 6.2832); ctx.stroke();
      }
      // Labels are deferred to onRenderFramePost so they always render above
      // every node body regardless of iteration order.

      ctx.globalAlpha = 1;
    }

    function paintNodeLabel(node, ctx, scale) {
      if (node.layout_anchor || !Number.isFinite(node.x) || !Number.isFinite(node.y)) return;
      const opacity = nodeOpacity(node.id);
      if (!opacity) return;
      const focus = hoverSet && hoverSet.size > 1, neighbor = focus && hoverSet.has(node.id);
      const r = node.radius;
      const focused = selectedNodeId !== null;
      const showLabel = node.id === hilite || neighbor || (!focused && state.settings.labels && labelRanks.has(node.id));
      if (showLabel && (scale > 0.35 || focused)) {
        pendingLabels.push({
          x: node.x + r + 1.6, y: node.y, r, text: nodeName(node),
          isHilite: node.id === hilite, focused,
          opacity: focused ? 1 : opacity * (!opts.originalLabelPlacement?.() && focus && !neighbor ? 0.24 : 1),
          rank: labelRanks.get(node.id) ?? Infinity,
          fitLabel: ['thinkgraph', 'knowgraph', 'joined', 'engraphis', 'codegraph'].includes(node.authority),
        });
      }
      ctx.globalAlpha = 1;
    }

    function applyChrome() {
      // Keep the asset compatible with `style-src-attr 'none'`: the CSP-safe dashboard
      // stylesheet owns the visual backgrounds, while the canvas owns the data-driven paint.
      el.setAttribute('data-graph-style', state.styleName);
    }

    /* force-graph parks its redraw loop as soon as the simulation settles and no particle is in
       flight (`autoPauseRedraw`), and it has no way to know that `hilite`/`hoverSet` — plain
       closure state read by the paint callbacks — changed. Re-setting an accessor to its own
       value is the vendor's own invalidation hook, so highlight changes still paint with
       reduced motion on, flow off, or a settled graph. */
    function invalidate() {
      if (destroyed) return;

      const currentZoom = typeof fg.zoom === 'function' ? fg.zoom() : NaN;
      if (Number.isFinite(currentZoom) && typeof fg.zoom === 'function') {
        fg.zoom(currentZoom);
      } else if (typeof fg.nodeCanvasObject === 'function') {
        fg.nodeCanvasObject(fg.nodeCanvasObject());
      }
    }

    function refreshColors() {
      const nodes = fg.graphData().nodes || [];
      nodes.forEach(n => { n.color = nodeColor(n); n.stroke = contrastOn(n.color); });
      invalidate();
    }

    /* The dashboard's **Labels** checkbox turns on *both* label layers on the classic path:
       entity names (painted by styleNode) and relation names (a `linkCanvasObject`, drawn
       'after' the line so it sits on top of it). Without this second half the checkbox silently
       did half its job under `?graph-engine=next` and a relation name could only be read by
       hovering one edge at a time. Same gates as classic graphRender(): zoomed in past
       LINK_LABEL_MIN_SCALE, the relation carries a meaningful label (implicit co-occurrences
       are graph structure, not canvas text), and — on a dense graph — only while something is
       highlighted, so thousands of overlapping strings are never
       painted at once. Canvas text is not an HTML sink, so the raw label is drawn here; the
       escaped copy is for `linkLabel`, whose tooltip *is* one. */
    function applyLinkLabels() {
      if (!fg.linkCanvasObject || !fg.linkCanvasObjectMode) return;
      if (!state.settings.labels) { fg.linkCanvasObjectMode(() => undefined); return; }
      fg.linkCanvasObjectMode(() => 'after').linkCanvasObject((link, ctx, scale) => {
        if (!link || !showRelationLabel(link.label)) return;
        const requestedScale = Number(link.label_min_scale);
        const minimumScale = Number.isFinite(requestedScale)
          ? Math.max(0.01, requestedScale)
          : LINK_LABEL_MIN_SCALE;
        if (scale < minimumScale) return;
        if (dense && !hilite) return;
        const source = link.source, target = link.target;
        if (!source || !target || typeof source !== 'object' || typeof target !== 'object') return;
        if (!Number.isFinite(source.x) || !Number.isFinite(source.y)) return;
        if (!Number.isFinite(target.x) || !Number.isFinite(target.y)) return;
        if (link.ghost) return;
        ctx.font = ((state.settings.font || 12) * 0.82) / scale + 'px system-ui, sans-serif';
        ctx.fillStyle = state.themeColors.relation_label || '#7e8795';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(String(link.label), (source.x + target.x) / 2, (source.y + target.y) / 2);
        ctx.textAlign = 'left';
      });
    }

    /* Does this render show the same entities and relations as the one force-graph is already
       holding? Compared by identity of the *view*, not of the payload: `visible()` allocates
       fresh arrays every call (and `collapsedData` fresh cluster nodes), so an object compare
       would report a change for Style, Color by, Labels and Flow — none of which move a node. */
    function sameData(previous, next) {
      if (!previous) return false;
      if (previous.nodes.length !== next.nodes.length) return false;
      if (previous.links.length !== next.links.length) return false;
      for (let i = 0; i < next.nodes.length; i++) {
        if (previous.nodes[i].id !== next.nodes[i].id) return false;
      }
      for (let i = 0; i < next.links.length; i++) {
        const a = previous.links[i], b = next.links[i];
        if (linkEndpoint(a, 'source') !== linkEndpoint(b, 'source')) return false;
        if (linkEndpoint(a, 'target') !== linkEndpoint(b, 'target')) return false;
        if ((a.layer || '') !== (b.layer || '')) return false;
        if (!a.suggested !== !b.suggested) return false;
        if (!a.ghost !== !b.ghost) return false;
      }
      return true;
    }

    /* Large graphs settle harder, exactly as the classic path does (`GPERF.large?.055:.035`).
       Shared so reheat() and freeze() cannot drift back to the small-graph constant. */
    function alphaDecay() { return large ? 0.055 : 0.035; }

    function autoCollapseEligible() {
      return raw.nodes.length > 500;
    }

    // Rendering while frozen deliberately gives force-graph a one-tick budget. Keep the
    // matching live values in one place so unfreezing after a style, scope, or data render
    // cannot reheat against that stale one-tick budget.
    function setSimulationBudget(live, fullyStopped = false) {
      const simulate = live && !staticFullLayout;
      if (fg.cooldownTime) fg.cooldownTime(simulate ? (large ? 1100 : 2200) : 0);
      if (fg.cooldownTicks) fg.cooldownTicks(
        simulate ? (large ? 80 : 160) : (fullyStopped ? 0 : 1)
      );
      if (fg.warmupTicks) fg.warmupTicks(simulate ? (large ? 18 : 40) : 0);
    }
    function prepareReheat() {
      const nodes = fg.graphData().nodes || [];
      nodes.forEach(node => {
        if (node === activeDragNode || node.fx !== undefined || node.fy !== undefined) {
          node.vx = 0;
          node.vy = 0;
          return;
        }
        node.vx = Number.isFinite(node.vx) ? node.vx * 0.25 : 0;
        node.vy = Number.isFinite(node.vy) ? node.vy * 0.25 : 0;
      });
    }

    function supportsSoftAlpha() {
      return typeof d3 !== 'undefined'
        && typeof fg.d3AlphaTarget === 'function'
        && typeof fg.resetCountdown === 'function';
    }

    function releaseSoftAlpha() {
      clearTimeout(softAlphaTimer);
      softAlphaTimer = 0;
      if (!supportsSoftAlpha()) return;
      fg.d3AlphaTarget(0);
      fg.resetCountdown();
    }

    function softReheat() {
      if (!supportsSoftAlpha()) {
        /* Keep the dependency-light Node harness and older vendor bundles working. The real
           browser bundle takes the bounded alpha-target path above. */
        if (fg.d3ReheatSimulation) fg.d3ReheatSimulation();
        return;
      }
      clearTimeout(softAlphaTimer);
      softAlphaTimer = 0;
      fg.d3AlphaTarget(SETTINGS_ALPHA_TARGET);
      fg.resetCountdown();
      softAlphaTimer = setTimeout(() => {
        softAlphaTimer = 0;
        if (!destroyed && !activeDragNode) releaseSoftAlpha();
      }, ALPHA_TARGET_HOLD_MS);
    }

    function cancelSoftAlphaForDrag() {
      if (!softAlphaTimer) return;
      clearTimeout(softAlphaTimer);
      softAlphaTimer = 0;
      /* Lowering an already-active target cannot wake the simulation and needs no countdown
         reset. Without this cancellation, a 180 ms settings timer can fire just after pointer
         release and make an otherwise localized drag appear to reheat the whole galaxy. */
      if (typeof fg.d3AlphaTarget === 'function') fg.d3AlphaTarget(0);
    }

    function schedulePhysicsUpdate() {
      cancelAutoFit();
      physicsReheatPending = true;
      if (suspended || physicsFrame || destroyed) return;
      /* The dependency-light Node harness has no browser frame clock. Keep its public
         behaviour synchronous while browsers coalesce a burst of range-input events. */
      if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
        physicsReheatPending = false;
        render(false, true);
        return;
      }

      physicsFrame = requestFrame(() => {
        physicsFrame = 0;
        if (destroyed || suspended || !physicsReheatPending) return;
        physicsReheatPending = false;

        render(false, true);
      });
    }

    function render(fit, reheat, dragging = false, preservePositions = false) {
      if (destroyed) return;
      if (suspended) {
        pendingRender = pendingRender
          ? [pendingRender[0] || fit, pendingRender[1] || reheat, pendingRender[2] || dragging,
            pendingRender[3] || preservePositions]
          : [fit, reheat, dragging, preservePositions];
        return;
      }
      const motion = !state.settings.frozen;

      const reducedMotion = reduced();
      const next = visible();
      /* Reuse the arrays force-graph already holds when the view is unchanged: the sizing and
         colouring pass below must write onto the objects the vendor is painting from, and the
         collapsed view hands out freshly built cluster nodes on every call. */
      const reused = sameData(seeded, next);
      const data = reused ? seeded : next;
      const fullGraph = state.renderMode === 'full';
      const wasStatic = staticFullLayout;
      const overFullForceLimit = data.nodes.length > FULL_FORCE_NODE_LIMIT
        || data.links.length > FULL_FORCE_LINK_LIMIT;
      staticFullLayout = fullGraph && overFullForceLimit;
      materialLow = data.nodes.length > LARGE_NODE_LIMIT || data.links.length > LARGE_LINK_LIMIT;
      large = fullGraph || data.nodes.length > LARGE_NODE_LIMIT || data.links.length > LARGE_LINK_LIMIT;
      dense = data.links.length > DENSE_LINK_LIMIT;
      const sizeMetric = n => state.sizeBy === 'betweenness' ? (n.betweenness || 0) : ((n.degree || 0) / Math.max(1, maxDeg));
      data.nodes.forEach(n => {
        const base = (state.settings.size || 5);
        n.radius = graphNodeRadius(n, base, sizeMetric(n));
        n.color = nodeColor(n);
        n.stroke = contrastOn(n.color);
      });
      updateLabelRanks(data.nodes);
      applyChrome();

      if (!reused) {
        if (staticFullLayout) {
          pinFullGraphLayout(data);
          fullLayoutDirty = false;
        } else if (wasStatic) releasePinnedPositions(data);
        else if (!preservePositions) clearPinnedPositions(data);

        pinLayoutAnchors(data.nodes);
        fg.graphData(data);
        updateZoomFloor(fg.getGraphBbox());
        seeded = data;
      } else if (staticFullLayout && fullLayoutDirty) {
        pinFullGraphLayout(data);
        fullLayoutDirty = false;
      } else if (wasStatic && !staticFullLayout) {
        releasePinnedPositions(data);
      }
      if (reused) pinLayoutAnchors(data.nodes);

      applyForces();
      fg.autoPauseRedraw(!needsContinuousFrames());
      /* Bound the simulation the way the classic path does. Without these force-graph keeps its
         15-second default window, so every load and every reheat of a large store runs the
         layout — and repaints every node and link — for more than ten seconds longer. */
      setSimulationBudget(motion);

      if (fg.d3AlphaDecay) fg.d3AlphaDecay(staticFullLayout ? 1 : alphaDecay());
      if (fg.linkCurvature) {
        const curve = dense ? 0 : ((PRESETS[state.settings.mode] || PRESETS.compact).curve || 0);
        const anchor = data.nodes.find(node => node.layout_anchor?.curveRadius != null)?.layout_anchor;
        const rivers = anchor ? relationshipRiverGuides(data.nodes, data.links) : null;
        fg.linkCurvature(anchor && opts.linkCurvature ? link => {
          const bypass = opts.linkCurvature(link.source, link.target, { x: anchor.x, y: anchor.y, radius: anchor.curveRadius });
          if (bypass !== undefined) return bypass;
          if (hilite === linkEndpoint(link, 'source') || hilite === linkEndpoint(link, 'target')
              || selectedLinkId === String(link.id)) return curve;
          return relationshipRiverCurvature(link, rivers.get(String(link.id))) ?? curve;
        } : curve);
      }
      fg.linkDirectionalArrowLength(link => {
        if (dense) return 0;
        const requested = Number(link && link.directional_arrow_length);
        return Number.isFinite(requested) ? Math.max(0, requested) : 0.625;
      }).linkDirectionalArrowRelPos(link => {
        const requested = Number(link && link.directional_arrow_rel_pos);
        return Number.isFinite(requested)
          ? Math.max(0, Math.min(1, requested))
          : 1;
      });
      applyLinkLabels();
      if (fg.linkDirectionalParticles) {
        const rawFlowSpeed = Number(state.settings.flowSpeed);
        /* flowSpeed=0 means "stop" — particles must not render at all. The every-node engine
           already enforces this via a `moving = speed > 0` check; the compat engine must do
           the same. Otherwise the slider visibly does nothing at the low end (particles keep
           crawling at the residual 0.002 floor). When a standalone caller omits flowSpeed
           (Number(undefined) → NaN), fall back to the historical default of 45 so the
           speed formula below stays finite and the active check stays meaningful. */
        const flowSpeed = Number.isFinite(rawFlowSpeed) ? rawFlowSpeed : 45;
        const flowActive = flowSpeed > 0;
        const flowing = !fullGraph
          && state.settings.flow !== false
          && motion
          && !reducedMotion
          && flowActive
          && data.links.length <= PARTICLE_LINK_LIMIT;
        const particles = !flowing
          ? 0
          : (state.styleName === 'cyber' ? 3 : ((PRESETS[state.settings.mode] || {}).particles || 2));
        fg.linkDirectionalParticles(l => l.suggested || l.ghost ? 0 : particles)
          .linkDirectionalParticleWidth(1)
          .linkDirectionalParticleCanvasObject(paintFlowArrow)
          .linkDirectionalParticleColor(l => alpha(layerColor(l.layer), 0.95))
          /* Widened from `0.002 + (flowSpeed/100)*0.008` (a 5x range, 0.002..0.01) to
             `0.0005 + (flowSpeed/100)*0.025` (a ~34x range, 0.00075..0.0255) so the slider
             is visibly responsive end-to-end. */
          .linkDirectionalParticleSpeed(l => flowActive ? (0.0005 + (flowSpeed / 100) * 0.025) : 0);
      }
      if (reheat && motion && !staticFullLayout && !state.settings.frozen) {
        prepareReheat();
        softReheat();
      }
      if ((staticFullLayout || state.settings.frozen || !motion)
        && fg.d3AlphaDecay) { /* keep painting, stop layout */ fg.d3AlphaDecay(1); }
      /* Nothing was reseeded, so force-graph's own change detection saw no reason to repaint —
         but Style, Color by and Labels all just changed how the *same* data must be drawn. */
      if (reused) invalidate();
      if (fit) {
        const animateFit = motion && !reducedMotion;
        cancelAutoFit();
        fitTimer = setTimeout(() => { if (!destroyed) autoFit(animateFit ? 600 : 0, 40); }, animateFit ? 320 : 0);
      }
      if (opts.onStats) opts.onStats({ nodes: data.nodes.length, links: data.links.length, total: raw.nodes.length, totalLinks: raw.links.length, preset: (PRESETS[state.settings.mode] || PRESETS.compact).label, collapsed: collapsed, ghosts: data.nodes.filter(n => n.ghost).length, bridges: data.links.filter(l => l.bridge).length, suggested: data.links.filter(l => l.suggested).length });
    }

    function cancelPendingNodeClick() {
      nodeClickArbiter.cancel();
    }

    function handleNodeClick(node) {
      if (suppressNodeClickAfterDrag) {
        suppressNodeClickAfterDrag = false;
        return;
      }
      if (node.cluster) {
        collapsed = false;
        state.collapse = false;
        render(false, true);
        clearTimeout(clusterExpandTimer);
        clusterExpandTimer = setTimeout(() => { clusterExpandTimer = 0; const d = reduced() ? 0 : 500; fg.centerAt(node.x, node.y, d); fg.zoom(1.6, d); }, 60);
        if (opts.onCollapseChange) opts.onCollapseChange(false);
        return;
      }
      nodeClickArbiter.click(node);
    }

    function dragNodeEligible(node) {
      return !!node && !node.ghost && !node._historyGhost
        && node.static !== true && node.frozen !== true;
    }

    function beginNodeDrag(node) {
      if (destroyed || state.settings.frozen || staticFullLayout || !dragNodeEligible(node)) return false;
      if (activeDragNode) return activeDragNode.id === node.id;
      setActiveDragNode(node);

      cancelSoftAlphaForDrag();
      node.vx = 0;
      node.vy = 0;

      return true;
    }

    function finishNodeDrag(node) {
      if (!node || !activeDragNode || activeDragNode.id !== node.id) return;
      const retainAnchor = state.settings.frozen || staticFullLayout;
      if (!retainAnchor) {
        node.fx = undefined;
        node.fy = undefined;
      }
      setActiveDragNode(null);
      node.vx = 0;
      node.vy = 0;

    }

    fg.backgroundColor('rgba(0,0,0,0)').nodeRelSize(1)
      .enableNodeDrag(false).autoPauseRedraw(true).linkHoverPrecision(12)
      .nodeVisibility(node => nodeOpacity(node.id) > 0)
      .linkVisibility(link => linkOpacity(link.id) > 0)
      /* force-graph's default `nodeLabel`/`linkLabel` is the literal accessor "name", and its
         tooltip renders a string label with innerHTML. Node names here are entity labels
         extracted from ingested memories — untrusted input — so both accessors are set
         explicitly and escaped rather than left on the vendor default. */
      .nodeLabel(node => esc(nodeName(node)))
      .linkLabel(link => esc(link && (link.hover_label || link.label)
        ? (link.hover_label || link.label) : ''))
      .onRenderFramePre((ctx, scale) => {
        try {
          styleBackground(ctx, scale);
          paintVisualAttention(ctx, scale);
        } catch (e) { /* background adornment must never break the render loop */ }
      })
      .onRenderFramePost((ctx, scale) => {
        try {
          const currentData = fg.graphData() || {};
          if (Array.isArray(currentData.nodes)) {
            for (const node of currentData.nodes) paintNodeLabel(node, ctx, scale);
          }
        } catch (e) { /* label pass must never break the render loop */ }
        const batch = pendingLabels;
        pendingLabels = [];
        if (!batch.length) return;
        ctx.save();
        ctx.textBaseline = 'middle';
        const size = Math.max(2, state.settings.font / scale);
        const font = '500 ' + size + 'px system-ui, sans-serif';
        ctx.font = font;
        const reserved = (fg.graphData().nodes || []).flatMap(node => {
          if (!node.layout_anchor) return [];
          const point = fg.graph2ScreenCoords(node.x, node.y);
          const radius = node.layout_anchor.radius * scale;
          const halfWidth = Math.max(radius, ctx.measureText(nodeName(node)).width * scale / 2 + 4);
          return [{ left: point.x - halfWidth, right: point.x + halfWidth,
            top: point.y - radius, bottom: point.y + radius + size * scale }];
        });
        const entityLabels = fitEntityLabels(
          batch.filter(label => label.fitLabel),
          (x, y) => fg.graph2ScreenCoords(x, y),
          text => ctx.measureText(text).width * scale,
          fg.width(), fg.height(), size * scale, scale, reserved, opts.originalLabelPlacement?.(),
        );
        for (const label of [...batch.filter(label => !label.fitLabel), ...entityLabels]) {
          ctx.globalAlpha = label.opacity ?? 1;
          if (label.arc) {
            ctx.font = font;
            ctx.fillStyle = '#edf7f8';
            paintCurvedName(ctx, label, scale);
          } else if (label.cluster) {
            ctx.font = '500 ' + Math.max(2.6, label.r * 0.4) + 'px system-ui, sans-serif';
            ctx.textAlign = 'center';
            ctx.fillStyle = state.themeColors.label || '#e7e9ee';
            ctx.fillText(label.text, label.x, label.y);
            ctx.textAlign = 'left';
          } else {
            ctx.font = font;
            ctx.textAlign = 'left';
            ctx.fillStyle = 'rgba(0,0,0,.5)';
            ctx.fillText(label.text, label.x + 0.3, label.y + 0.3);
            ctx.fillStyle = state.themeColors.label || (label.isHilite ? '#ffffff' : 'rgba(232,236,245,.86)');
            ctx.fillText(label.text, label.x, label.y);
          }
        }
        ctx.restore();
      })
      .nodeCanvasObject((node, ctx, scale) => styleNode(node, ctx, scale))
      .nodePointerAreaPaint((node, color, ctx) => {
        if (node.layout_anchor || !Number.isFinite(node.x) || !Number.isFinite(node.y)
          || !Number.isFinite(node.radius)) return;
        ctx.fillStyle = color; ctx.beginPath();
        ctx.arc(node.x, node.y, nodePaintRadius(node) + 2, 0, 6.2832); ctx.fill();
      })
      .linkColor(l => {
        if (selectedLinkId !== null && String(l.id) === selectedLinkId) {
          return dimLink(alpha('#eff7f7', 0.96), l);
        }
        const focus = hoverSet && hoverSet.size > 1;
        const s = linkEndpoint(l, 'source'), t = linkEndpoint(l, 'target');
        const active = !focus || s === hilite || t === hilite;
        const solarpunkColour = solarpunkLinkColour(l, active, focus);
        if (solarpunkColour) return dimLink(solarpunkColour, l);
        if (l.suggested) return dimLink(alpha('#ffffff', active ? 0.34 : 0.1), l);
        if (l.ghost) return dimLink(alpha(layerColor(l.layer), 0.12), l);
        if (state.bridges && l.bridge) return dimLink(alpha('#ff5c7a', active ? 0.95 : 0.5), l);
        /* The reference boards use one coherent lighting system per visual style. Relation
           layers still affect behaviour and particles, but should not turn Galaxy green or
           Solar pink simply because the source relation has that semantic layer. */
        let base = layerColor(l.layer);
        if (state.styleName === 'galaxy') base = l.layer === 'causal' ? '#c58bff' : '#91a8ff';
        else if (state.styleName === 'solar') base = l.layer === 'causal' ? '#ffc06d' : '#ef913e';
        else if (state.styleName === 'cyber') base = l.layer === 'causal' ? '#ec71d2' : '#6edce6';
        else if (state.styleName === 'classic') base = l.layer === 'causal' ? '#b9c8da' : '#86c7d1';
        return dimLink(active ? alpha(base, focus ? 0.85 : 0.4) : alpha(base, 0.06), l);
      })
      .linkLineDash(l => l.suggested ? [2, 2] : (l.ghost ? [1, 3]
        : l.layer === 'codegraph' && l.predicate === 'IMPORTS' ? [4, 3] : null))
      .linkWidth(l => {
        const w = state.settings.linkw || 1;
        const focus = hoverSet && hoverSet.size > 1;
        const s = linkEndpoint(l, 'source'), t = linkEndpoint(l, 'target');
        if (l.aggregate) return Math.min(6, 0.6 + Math.log2(1 + (l.weight || 1)) * 1.4) * w;
        if (state.bridges && l.bridge) return 2.6 * w;
        const semanticWidth = semanticRelationshipWidth(
          l, w, focus, s === hilite || t === hilite
        );
        const width = semanticWidth ?? (!focus ? 0.82 * w : (s === hilite || t === hilite) ? 2.4 * w : 0.4 * w);
        return selectedLinkId !== null && String(l.id) === selectedLinkId ? Math.max(2, width * 1.6) : width;
      })
      .onNodeHover(node => {
        el.classList.toggle('engraphis-graph-node-hover', !!node);
        if (selectedNodeId !== null) return;
        hilite = node ? node.id : null;
        hoverSet = node ? new Set([node.id].concat(adj[node.id] || [])) : null;
        invalidate();
      })
      .onNodeClick(handleNodeClick)
      .onLinkClick(link => {
        cancelPendingNodeClick();
        if (opts.onLinkClick) opts.onLinkClick(link);
      })
      .onBackgroundClick(() => {
        cancelPendingNodeClick();
        if (opts.onBackgroundClick) opts.onBackgroundClick();
      })
      .onZoom(z => {
        zoom = z.k || 1;
        if (state.collapse !== 'auto') return;
        /* Layout presets can legitimately occupy more of the canvas than the compact default.
           Keep auto-collapse for true zoom-out, but do not hide a freshly selected arrangement
           merely because its fit scale is below the old, overly eager threshold. */
        const collapseThreshold = state.settings.mode === 'communities' ? 0.22 : 0.42;
        const canAutoCollapse = autoCollapseEligible();
        const next = canAutoCollapse && zoom < collapseThreshold;
        if (next !== collapsed) {
          collapsed = next;
          render(false, true);
          if (opts.onCollapseChange) opts.onCollapseChange(collapsed);
        }
      });

    /* Older force-graph bundles do not expose a drag-start accessor. Manual pointer capture
       remains the primary controller, but register vendor callbacks when available. */
    if (typeof fg.onNodeDragStart === 'function') {
      fg.onNodeDragStart(node => {
        beginNodeDrag(node);
      });
    }
    if (typeof fg.onNodeDragEnd === 'function') {
      fg.onNodeDragEnd(node => finishNodeDrag(node));
    }

    /* force-graph's built-in drag always reheats the entire simulation. The scoped controller
       instead turns one node into a moving gravity source while the existing solver stays live.
       Capturing pointer-down prevents the vendor's alpha kick from seeing node gestures while
       preserving its background pan/zoom path. */
    let detachManualDrag = null;
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function'
      && typeof el.addEventListener === 'function' && typeof el.querySelector === 'function') {
      let manualDrag = null;
      const graphPoint = event => {
        const canvas = el.querySelector('canvas');
        if (!canvas || !canvas.getBoundingClientRect || !fg.screen2GraphCoords) return null;
        const box = canvas.getBoundingClientRect();
        return fg.screen2GraphCoords(event.clientX - box.left, event.clientY - box.top);
      };
      const endManualDrag = event => {
        if (!manualDrag || (event.pointerId != null && event.pointerId !== manualDrag.pointerId)) return;
        const current = manualDrag;
        manualDrag = null;
        window.removeEventListener('pointermove', moveManualDrag, true);
        window.removeEventListener('pointerup', endManualDrag, true);
        window.removeEventListener('pointercancel', endManualDrag, true);
        if (current.dragged) {
          finishNodeDrag(current.node);
          // The manual controller owns this gesture. Prevent force-graph's pointer-up handler
          // from applying a second release/reheat after the node has been placed exactly at the
          // pointer, which is especially visible when reduced motion disables camera settling.
          event.preventDefault();
          event.stopPropagation();
          suppressNodeClick();
        } else if (event.type !== 'pointercancel') {
          // Our capture listener owns the direct click. Suppress force-graph's
          // later pointer-up callback only after dispatching this click ourselves.
          handleNodeClick(current.node);
          suppressNodeClick();
        }
      };
      const moveManualDrag = event => {
        if (!manualDrag || event.pointerId !== manualDrag.pointerId) return;
        const point = graphPoint(event);
        if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return;
        const dx = event.clientX - manualDrag.startClientX;
        const dy = event.clientY - manualDrag.startClientY;
        let started = false;
        if (!manualDrag.dragged) {
          if (Math.hypot(dx, dy) < 3) {
            event.preventDefault();
            event.stopPropagation();
            return;
          }
          manualDrag.dragged = true;
          started = true;
        }
        if (started && !beginNodeDrag(manualDrag.node)) {
          manualDrag.dragged = false;
          return;
        }
        const node = manualDrag.node;
        node.x = node.fx = point.x + manualDrag.offsetX;
        node.y = node.fy = point.y + manualDrag.offsetY;
        invalidate();
        event.preventDefault();
        event.stopPropagation();
      };
      const beginManualDrag = event => {
        if (event.button !== 0 || event.isPrimary === false) return;
        const point = graphPoint(event);
        if (!point) return;
        let candidate = null;
        let distance = Infinity;
        (fg.graphData().nodes || []).forEach(node => {
          if (node.layout_anchor || nodeOpacity(node.id) <= 0 || !Number.isFinite(node.x) || !Number.isFinite(node.y)) return;
          const d = Math.hypot(node.x - point.x, node.y - point.y);
          const hitRadius = (node.radius || 1) + 5 / Math.max(zoom, 0.1);
          if (d <= hitRadius && d < distance) { candidate = node; distance = d; }
        });
        if (!dragNodeEligible(candidate)) return;
        cancelAutoFit();
        manualDrag = {
          node: candidate, pointerId: event.pointerId, startClientX: event.clientX,
          startClientY: event.clientY, offsetX: candidate.x - point.x,
          offsetY: candidate.y - point.y, dragged: false,
          lastSample: { x: candidate.x, y: candidate.y,
            time: Number.isFinite(event.timeStamp) ? event.timeStamp : Date.now() },
        };
        window.addEventListener('pointermove', moveManualDrag, true);
        window.addEventListener('pointerup', endManualDrag, true);
        window.addEventListener('pointercancel', endManualDrag, true);
        event.preventDefault();
        event.stopPropagation();
      };
      el.addEventListener('pointerdown', beginManualDrag, true);
      detachManualDrag = () => {
        manualDrag = null;
        el.removeEventListener('pointerdown', beginManualDrag, true);
        window.removeEventListener('pointermove', moveManualDrag, true);
        window.removeEventListener('pointerup', endManualDrag, true);
        window.removeEventListener('pointercancel', endManualDrag, true);
      };
    }
    api.captureView = () => ({
      center: { ...fg.centerAt() }, zoom: fg.zoom(),
      positions: raw.nodes.map(({ id, x, y, vx, vy, fx, fy, radius, layout_anchor }) =>
        ({ id, x, y, vx, vy, fx, fy, radius: layout_anchor?.radius ?? radius }))
    });
    api.setKnowledgePresentation = presentation => {
      knowledgePresentation = presentation;
      updateLabelRanks(fg.graphData().nodes);
      el.dataset.attentionEdges = String(presentation.attention?.links.size ?? 0);
      el.dataset.attentionEntities = String(presentation.attention?.nodes.size ?? 0);
      invalidate();
    };
    api.captureDepthScene = ({ nodes, links }, overrides) => {
      const preset = PRESETS.constellation;
      const settings = { ...preset, linkw: 1, ...overrides };
      const byId = new Map(nodes.map(node => [node.id, node]));
      const degree = new Map();
      for (const link of links) {
        const source = byId.get(link.source), target = byId.get(link.target);
        if (!source || !target || link.layer === 'agentgraph' || source.layout_anchor || target.layout_anchor) continue;
        degree.set(source.id, (degree.get(source.id) || 0) + 1);
        degree.set(target.id, (degree.get(target.id) || 0) + 1);
      }
      const maximum = Math.max(1, ...degree.values());
      const ranked = nodes.map(node => {
        const count = degree.get(node.id) || 0;
        return { ...node, degree: count, radius: node.layout_anchor?.radius ?? graphNodeRadius(node, settings.size, count / maximum) };
      });
      const rankedById = new Map(ranked.map(node => [node.id, node]));
      return { nodes: ranked, repel: settings.repel, velocityLimit: graphVelocityLimit(settings.link), links: links.map(link => ({ ...link,
        layout_bend: Number(link.curvature ?? PRESETS.custom.curve),
        visual_width: semanticRelationshipWidth(link, settings.linkw) ?? 0.82 * settings.linkw,
        rest_length: semanticRelationshipDistance(link, settings.link, preset.link),
        spring_strength: relationshipSpring(link, rankedById),
      })) };
    };
    api.setData = (data, restoredView, paintOnly = false) => {
      if (destroyed) return;
      if (paintOnly && !restoredView) {
        const nodes = new Map((data.nodes || []).map(node => [node.id, node]));
        const links = new Map((data.links || data.edges || []).map(link => [link.id, link]));
        for (const [records, byId] of [[raw.nodes, nodes], [raw.links, links]]) {
          for (const record of records) {
            const incoming = byId.get(record.id);
            if (!incoming) continue;
            for (const key of Object.keys(record)) if (key.startsWith('material_')) delete record[key];
            for (const key of Object.keys(incoming)) if (key.startsWith('material_')) record[key] = incoming[key];
          }
        }
        clearMaterialCache();
        render(false, false);
        return;
      }
      const previousNodes = new Map((restoredView ? restoredView.positions : raw.nodes)
        .map(node => [node.id, node]));
      const preserveViewport = previousNodes.size > 0;
      const inputNodes = Array.isArray(data && data.nodes) ? data.nodes : [];
      const nodes = [], nodeIds = new Set();
      inputNodes.forEach(node => {
        if (!node || (typeof node !== 'object' && typeof node !== 'function')
          || !validNodeId(node.id) || nodeIds.has(node.id)) return;
        nodeIds.add(node.id);
        const copy = preserveRefreshPosition(previousNodes.get(node.id),
          Object.assign({}, node, { name: nodeName(node) }));
        Object.defineProperty(copy, '_historyGhost', {
          value: node.ghost === true, writable: true, configurable: true, enumerable: false
        });
        nodes.push(copy);
      });
      const linkInput = Array.isArray(data && data.links)
        ? data.links
        : (Array.isArray(data && data.edges) ? data.edges : []);
      const links = linkInput
        .filter(link => link && (typeof link === 'object' || typeof link === 'function'))
        .map(link => {
          const source = linkEndpoint(link, 'source'), target = linkEndpoint(link, 'target');
          const copy = Object.assign({}, link, { source, target });
          Object.defineProperty(copy, '_historyGhost', {
            value: link.ghost === true, writable: true, configurable: true, enumerable: false
          });
          return copy;
        })
        .filter(link => link.source != null && link.target != null
          && nodeIds.has(link.source) && nodeIds.has(link.target));
      const suggestions = (Array.isArray(data && data.suggestions) ? data.suggestions : [])
        .filter(link => link && (typeof link === 'object' || typeof link === 'function'))
        .map(link => Object.assign({}, link, {
          source: linkEndpoint(link, 'source'), target: linkEndpoint(link, 'target')
        }))
        .filter(link => link.source != null && link.target != null);
      const sceneCommunities = (Array.isArray(data && data.communities) ? data.communities : [])
        .filter(community => community && typeof community === 'object')
        .map(community => ({ ...community }));
      const declaredCommunityIds = [];
      const extraCommunityIds = [];
      const seenCommunityIds = new Set();
      sceneCommunities.forEach(community => {
        if (community.id === undefined || community.id === null) return;
        const key = String(community.id);
        if (!seenCommunityIds.has(key)) {
          seenCommunityIds.add(key);
          declaredCommunityIds.push(key);
        }
      });
      nodes.forEach(node => {
        const supplied = node.community_id !== undefined && node.community_id !== null
          ? node.community_id
          : (typeof node.community === 'string' ? node.community : null);
        if (supplied === null) return;
        const key = String(supplied);
        node.community_id = key;
        if (!seenCommunityIds.has(key)) {
          seenCommunityIds.add(key);
          extraCommunityIds.push(key);
        }
      });
      /* Scene order is stable and meaningful (mass-ranked). Unknown compatibility IDs are
         appended deterministically so node colour and grouping never depend on payload order. */
      const communityOrder = declaredCommunityIds.concat(extraCommunityIds.sort());
      const communityIndex = new Map(communityOrder.map((id, index) => [id, index]));
      nodes.forEach(node => {
        if (node.community_id !== undefined && communityIndex.has(String(node.community_id))) {
          node.community = communityIndex.get(String(node.community_id));
        }
      });
      const sceneMetaSource = data && (data.meta || data.metadata);
      const sceneMeta = sceneMetaSource && typeof sceneMetaSource === 'object'
        ? { ...sceneMetaSource } : {};
      if (sceneMeta.layout_seed === undefined && data && data.layout_seed !== undefined) {
        sceneMeta.layout_seed = data.layout_seed;
      }
      const suppliedBridges = Array.isArray(data && data.community_bridges)
        ? data.community_bridges
        : (Array.isArray(data && data.communityBridges) ? data.communityBridges : []);
      let communityBridges = suppliedBridges
        .filter(bridge => bridge && typeof bridge === 'object')
        .map(bridge => ({ ...bridge }));
      /* A fresh payload means fresh node objects, so the cached seed is stale even when the
         ids are identical — force-graph must be re-pointed at the new objects or the render
         below would style ones nobody is painting from. */
      seeded = null;
      fullLayoutDirty = true;
      raw = {
        nodes, links, suggestions, communities: sceneCommunities,
        community_bridges: communityBridges, meta: sceneMeta
      };
      adj = communities(raw.nodes, raw.links);
      const deg = Object.create(null);
      raw.links.forEach(l => {
        if (l.ghost) return;
        const s = linkEndpoint(l, 'source'), t = linkEndpoint(l, 'target');
        deg[s] = (deg[s] || 0) + 1;
        deg[t] = (deg[t] || 0) + 1;
      });
      raw.nodes.forEach(n => { n.degree = deg[n.id] || 0; n.betweenness = 0; });
      maxDeg = maxOf(raw.nodes.map(n => n.degree), 1);
      sanitizeEvidenceMetrics(raw.nodes, maxDeg);
      if (!communityBridges.length) {
        communityBridges = fallbackCommunityBridges(raw.nodes, raw.links);
        raw.community_bridges = communityBridges;
      }
      const ranked = [...raw.nodes].sort((a, b) => b.degree - a.degree);
      ranked.forEach((n, i) => { n.rank = i; n.hub = i < 6; });
      // A refresh can replace the workspace while a prior focus/highlight still names an old id.
      // Drop those references before visible() so the next render cannot isolate an empty view or
      // paint a stale hover neighbourhood.
      if (hilite != null && !nodeIds.has(hilite)) hilite = selectedNodeId = null;
      hoverSet = hilite == null ? null : new Set([hilite].concat(adj[hilite] || []));
      // Bridge *edges* are cheap (linear) and feed the stats readout, so they stay eager.
      const liveLinks = raw.links.filter(link => !link.ghost);
      // Build adjacency from live links only — ghost links would create false alternative
      // paths in the DFS, causing real bridges to be missed.
      liveAdj = Object.create(null);
      raw.nodes.forEach(n => { liveAdj[n.id] = []; });
      liveLinks.forEach(l => {
        const s = linkEndpoint(l, 'source'), t = linkEndpoint(l, 'target');
        if (liveAdj[s]) liveAdj[s].push(t);
        if (liveAdj[t]) liveAdj[t].push(s);
      });
      findBridges(raw.nodes, liveLinks, liveAdj);
      raw.links.filter(link => link.ghost)
        .forEach(link => { link.bridge = false; });
      betweennessReady = false;
      if (state.bridges || state.sizeBy === 'betweenness') ensureBetweenness();
      if ((state.bridges || state.sizeBy === 'betweenness') && opts.onMetrics) {
        opts.onMetrics(api.metrics());
      }
      /* A graph revision is an in-place knowledge update. Retain established coordinates and
         the current camera; new/changed edges then pull only their local neighborhood through
         the existing force engine instead of refitting the mature galaxy on every turn. */
      if (restoredView) {
        cancelAutoFit();
        clearTimeout(softAlphaTimer);
        softAlphaTimer = 0;
        if (fg.d3AlphaTarget) fg.d3AlphaTarget(0);
        setSimulationBudget(false, true);
      }
      render(!preserveViewport && !restoredView, !restoredView, false, preserveViewport);
      if (restoredView) {
        // Returning to a view restores its layout; it is not a new force-layout request.
        setSimulationBudget(false, true);
        fg.centerAt(restoredView.center.x, restoredView.center.y, 0);
        fg.zoom(restoredView.zoom, 0);
      }
    };
    /* Which of these settings changes the *layout* rather than just the paint, matching the
       classic path's `key==='repel'||key==='link'||key==='gravity'||key==='size'` in
       dashboard.js::graphSet — `size` counts because it feeds d3.forceCollide, and `mode`
       swaps the whole force arrangement. applyForces() only writes the new charge / link /
       forceX-forceY / collide values into the simulation force-graph is already running, and a
       settled graph sits at alpha~0, so without the reheat those sliders install a force that
       moves nothing. The paint-only settings must keep the arrangement the user is reading.
       render() applies the reduced-motion exemption (`if(layout&&!prefersReducedMotion())`). */
    const LAYOUT_KEYS = ['mode', 'repel', 'link', 'gravity', 'size'];
    const PAINT_KEYS = ['font', 'linkw', 'labelDensity'];
    api.setSettings = patch => {
      const next = {};
      if (patch && typeof patch === 'object') {
        [...LAYOUT_KEYS, ...PAINT_KEYS, 'labels', 'flow', 'flowSpeed', 'frozen'].forEach(key => {
          if (patch[key] !== undefined) next[key] = patch[key];
        });
      }
      if (next.mode !== undefined && !Object.prototype.hasOwnProperty.call(PRESETS, next.mode)) delete next.mode;
      const isUnfreezing = state.settings.frozen === true && next.frozen === false;
      const layoutChanged = LAYOUT_KEYS.some(key => next[key] !== undefined);
      if (layoutChanged) {
        fullLayoutDirty = true;
        cancelAutoFit();
      }
      Object.assign(state.settings, next);
      if (isUnfreezing) {
        api.freeze(false);
        return;
      }
      if (PAINT_KEYS.some(key => next[key] !== undefined)) clearMaterialCache();
      render(false, false);
      if (layoutChanged) schedulePhysicsUpdate();
    };
    api.setPreset = name => {
      const p = PRESETS[name] || PRESETS.compact;
      state.settings.mode = PRESETS[name] ? name : 'compact';

      ['repel', 'link', 'gravity', 'font', 'size', 'linkw', 'labelDensity'].forEach(k => { if (p[k] !== undefined) state.settings[k] = p[k]; });
      fullLayoutDirty = true;
      render(true, true);
      return { ...state.settings };
    };
    api.setStyle = name => {
      state.styleName = ['classic', 'galaxy', 'solar', 'cyber'].indexOf(name) < 0 ? 'cyber' : name;
      clearMaterialCache();
      render(false, false);
    };
    api.setRenderMode = mode => {
      const next = mode === 'full' || mode === 'all' ? 'full' : 'overview';
      if (state.renderMode === next) return;
      state.renderMode = next;
      if (next === 'full') {
        state.collapse = false;
        collapsed = false;
      }
      seeded = null;
      fullLayoutDirty = true;
      render(true, true);
    };
    api.setColorBy = name => {
      state.colorBy = name;
      clearMaterialCache();
      refreshColors();
      render(false, false);
    };
    api.setPalette = name => {
      state.palette = typeof name === 'string' ? name : 'theme';
      state.overrides = Object.create(null);
      if (hasOwn(PALETTES, state.palette)) Object.assign(state.overrides, PALETTES[state.palette]);
      clearMaterialCache();
      refreshColors();
    };
    api.setTypeColor = (type, color) => {
      if (type == null || typeof color !== 'string') return;
      state.overrides[String(type)] = color;
      state.palette = 'custom';
      clearMaterialCache();
      refreshColors();
    };
    /* Rehydrating saved overrides is not a user edit, so it must not flip the palette
       selector to "custom" behind the user's back the way setTypeColor deliberately does. */
    api.setTypeColors = map => {
      const next = map && typeof map === 'object' ? map : {};
      Object.keys(next).forEach(type => {
        if (typeof next[type] === 'string') state.overrides[type] = next[type];
      });
      clearMaterialCache();
      refreshColors();
    };
    /* The active theme's resolved `--entity-*` values. Replaced wholesale rather than merged:
       a theme switch must not leave the previous theme's colour for a type the new one omits. */
    api.setThemeColors = map => {
      const next = Object.create(null);
      if (map && typeof map === 'object') {
        Object.keys(map).forEach(key => {
          if (typeof map[key] === 'string') next[key] = map[key];
        });
      }
      state.themeColors = next;
      clearMaterialCache();
      refreshColors();
    };
    /* One render for a whole batch of setters — see `batch`. */
    api.apply = (fn, fit, reheat) => { batch(typeof fn === 'function' ? fn : () => {}, fit, reheat); };
    api.setHighlight = (id, edgeId = null) => {
      hilite = selectedNodeId = id == null ? null : id;
      hoverSet = id == null ? null : new Set([id].concat(adj[id] || []));
      selectedLinkId = edgeId == null ? null : String(edgeId);
      const selected = selectedLinkId === null ? undefined : fg.graphData().links.find(link => String(link.id) === selectedLinkId);
      if (selected) {
        const force = fg.d3Force('link');
        el.dataset.relationshipMetrics = JSON.stringify({
          id: selected.id, weight: semanticRelationshipStrength(selected),
          distance: force?.distance?.()?.(selected), spring: force?.strength?.()?.(selected),
          baseWidth: semanticRelationshipWidth(selected, state.settings.linkw || 1),
          paintedWidth: fg.linkWidth()(selected), arrowLength: fg.linkDirectionalArrowLength()(selected),
          arrowPosition: fg.linkDirectionalArrowRelPos()(selected), arrowAspect: 1.6,
        });
      } else delete el.dataset.relationshipMetrics;
      invalidate();
    };
    api.setScope = patch => {
      if (!patch || typeof patch !== 'object') return;
      Object.assign(state, patch);
      if (typeof state.repo === 'string') state.repo = state.repo.trim().toLowerCase();
      if (!state.layers || typeof state.layers !== 'object') state.layers = {};
      render(false, true);
    };
    api.setLayers = layers => {
      state.layers = layers && typeof layers === 'object' ? { ...layers } : {};
      render(false, false);
    };

    /* Export the graph the person is actually looking at, not the unfiltered response
       retained for later scope changes. Strip force-graph's transient coordinates and turn
       endpoint objects back into stable ids so the resulting JSON is portable. */
    api.exportData = () => {
      const data = visible();
      return {
        meta: { ...raw.meta },
        communities: raw.communities.map(community => ({ ...community })),
        community_bridges: raw.community_bridges.map(bridge => ({ ...bridge })),
        nodes: data.nodes.map(node => {
          const { x, y, vx, vy, fx, fy, color, stroke, radius, ...stable } = node;
          return stable;
        }),
        links: data.links.map(link => ({
          ...link,
          source: linkEndpoint(link, 'source'),
          target: linkEndpoint(link, 'target'),
        })),
      };
    };
    api.fit = () => { if (!destroyed) autoFit(reduced() ? 0 : 500, 40); };
    api.graphToScreen = (x, y) => {
      if (!fg.graph2ScreenCoords) return { x: Number(x) || 0, y: Number(y) || 0 };
      const point = fg.graph2ScreenCoords(Number(x) || 0, Number(y) || 0);
      return { x: point.x, y: point.y };
    };
    api.reheat = () => {
      if (destroyed || state.settings.frozen
        || (staticFullLayout)) return;
      cancelAutoFit();
      if (!staticFullLayout) raw.nodes.forEach(n => { n.fx = undefined; n.fy = undefined; });

      prepareReheat();
      if (fg.d3AlphaDecay) fg.d3AlphaDecay(alphaDecay());
      softReheat();
    };
    api.freeze = on => {
      state.settings.frozen = on === true;

      if (state.settings.frozen) {
        const charge = fg.d3Force('charge');
        if (charge && charge.strength) charge.strength(0);
        setSimulationBudget(true);
        fg.d3AlphaDecay(1);
        return;
      }
      // Dragging pins a node with fx/fy. Unfreezing is a request to resume the layout, not
      // merely the unpinned subset, so release those anchors before the simulation reheats.
      if (staticFullLayout) return;
      raw.nodes.forEach(n => { n.fx = undefined; n.fy = undefined; });
      applyForces();
      prepareReheat();
      setSimulationBudget(true);
      // A frozen render removes relation-flow particles. Reapply the live paint settings
      // before reheating so the enabled flow switch immediately becomes visible again.
      render(false, false);
      fg.d3AlphaDecay(alphaDecay());
      softReheat();
    };
    function renderedNode(id) {
      return ((fg.graphData() || {}).nodes || []).find(node => node && node.id === id) || null;
    }

    function centerRenderedNode(id) {
      const node = renderedNode(id);
      if (!node || !Number.isFinite(node.x) || !Number.isFinite(node.y)) return false;
      // A pending fit comes from an earlier layout action. Cancelling it makes one selection
      // correspond to exactly one camera target instead of letting a delayed whole-graph fit
      // override `centerAt` midway through its animation.
      clearTimeout(fitTimer);
      fitTimer = 0;
      const duration = reduced() ? 0 : 500;
      fg.centerAt(node.x, node.y, duration);
      fg.zoom(3, duration);
      return true;
    }

    /* Returning `false` is not a failure: it is the signal the dashboard's graphFocus() uses to
       run its recovery path ("show unlinked", then retry, then say so). Reporting success for an
       entity that is not on the canvas is therefore worse than reporting failure — the user gets
       a camera move to nothing and no explanation. Two ways that happened: the auto-collapsed
       view paints only `cluster-*` bubbles, and any filtered-out node keeps the x/y force-graph
       left on it from an earlier render, so "found in `raw.nodes` with finite coordinates" was
       never evidence of visibility. Expand a collapsed view first — focusing a named entity is
       an explicit request to see it — then confirm against the data force-graph is holding. */
    api.zoomToNode = id => {
      if (destroyed) return false;
      if (!raw.nodes.some(node => node.id === id)) return false;
      clearTimeout(fitTimer);
      fitTimer = 0;
      if (collapsed) {
        collapsed = false;
        state.collapse = false;
        render(false, false);
        if (opts.onCollapseChange) opts.onCollapseChange(false);
      }
      return centerRenderedNode(id);
    };
    /* Graph facts and search results are reveal actions, not requests to restart or isolate the
       layout. Keep the current graph stable, expand a collapsed view when needed, highlight the
       exact rendered entity, and centre it without a competing fit animation. */
    api.reveal = id => {
      if (destroyed || !raw.nodes.some(node => node.id === id)) return false;
      clearTimeout(fitTimer);
      fitTimer = 0;
      let changedView = false;

      if (collapsed) {
        collapsed = false;
        state.collapse = false;
        changedView = true;
        if (opts.onCollapseChange) opts.onCollapseChange(false);
      }
      if (changedView) render(false, false);
      hilite = id;
      hoverSet = new Set([id].concat(adj[id] || []));
      invalidate();
      return centerRenderedNode(id);
    };
    api.state = () => ({ ...state, collapsed, highlight: hilite });
    // Model navigation context reads the actual painted size, not another sizing formula.
    api.nodeWeights = () => Object.fromEntries((fg.graphData().nodes || [])
      .filter(node => Number.isFinite(node.radius))
      .map(node => [node.id, node.radius]));
    /* The engine clusters its own copies of the nodes, so a caller that renders a cluster
       legend from the source data would otherwise report a single community. */
    api.communityMap = () => {
      const map = Object.create(null);
      raw.nodes.forEach(n => { map[n.id] = n.community || 0; });
      return map;
    };
    api.setGhosts = on => { state.ghost = on === true; render(false, false); };
    api.setRepoFilter = repo => {
      state.repo = typeof repo === 'string' ? repo.trim().toLowerCase() : '';
      render(false, true);
    };
    api.setAsOf = date => { state.asOf = asOfValue(date); render(false, true); };
    api.setSizeBy = metric => {
      {
        state.sizeBy = metric === 'betweenness' ? metric : 'degree';
      }
      if (state.sizeBy === 'betweenness') {
        ensureBetweenness();
        if (opts.onMetrics) opts.onMetrics(api.metrics());
      }
      render(false, false);
    };
    api.setBridges = on => {
      state.bridges = on;
      if (on) {
        ensureBetweenness();
        if (opts.onMetrics) opts.onMetrics(api.metrics());
      }
      render(false, false);
    };
    /* Forces the lazy analysis for an explicit analysis control or the Graph facts readout. */
    api.metrics = () => {
      ensureBetweenness();
      return {
        top: [...raw.nodes].sort((a, b) => b.betweenness - a.betweenness).slice(0, 5)
          .map(n => ({ id: n.id, name: nodeName(n), score: n.betweenness })),
        bridges: raw.links.filter(l => l.bridge).length
      };
    };
    api.setSuggestions = on => { state.suggestions = on; render(false, true); };
    api.setCollapse = mode => {
      state.collapse = state.renderMode === 'full' ? false : mode;
      const collapseThreshold = state.settings.mode === 'communities' ? 0.22 : 0.42;
      const canAutoCollapse = autoCollapseEligible();
      const next = state.renderMode !== 'full' && (mode === true || (mode === 'auto' && canAutoCollapse && zoom < collapseThreshold));
      collapsed = next;
      render(true, true);
    };
    api.presets = PRESETS;
    api.resize = () => { measure(); };
    /* Leaving the graph view must stop the simulation loop. force-graph keeps a rAF alive
       for as long as it is resumed, so a hidden pane would otherwise repaint forever. */
    api.pause = () => {
      if (destroyed || !running) return;
      running = false;
      if (fg.pauseAnimation) fg.pauseAnimation();
    };
    api.resume = () => {
      if (destroyed || running) return;
      running = true;
      if (fg.resumeAnimation) fg.resumeAnimation();
      measure();
    };
    api.destroyed = () => destroyed;
    api.destroy = () => {
      if (destroyed) return;
      destroyed = true;
      running = false;
      clearTimeout(fitTimer);
      fitTimer = 0;
      clearTimeout(softAlphaTimer);
      softAlphaTimer = 0;
      clearTimeout(clusterExpandTimer);
      clusterExpandTimer = 0;
      cancelPendingNodeClick();
      cancelFrame(initialFitFrame);
      initialFitFrame = 0;
      cancelFrame(dragClickFrame);
      dragClickFrame = 0;
      cancelFrame(physicsFrame);
      physicsFrame = 0;
      physicsReheatPending = false;
      pendingRender = null;
      setActiveDragNode(null);
      el.removeEventListener('wheel', softenTrackpadPinch, true);
      try {
        if (detachManualDrag) { detachManualDrag(); detachManualDrag = null; }
        if (api._ro) { api._ro.disconnect(); api._ro = null; }
        // `_destructor` pauses the rAF and drops the graph data; it does not detach the
        // canvas, so clear the container too or a re-create leaves the old one attached.
        if (fg._destructor) fg._destructor();
        el.removeAttribute('data-graph-style');
        el.classList.remove('engraphis-graph-node-hover');
        el.innerHTML = '';
      } catch (e) { /* teardown is best-effort: never let it block a view change */ }
      raw = { nodes: [], links: [], suggestions: [], communities: [], community_bridges: [], meta: {} };
      adj = Object.create(null);
      liveAdj = Object.create(null);
      seeded = null;
      hilite = null;
      hoverSet = null;
    };

    // A hidden pane measures 0x0; writing that into force-graph collapses the canvas and
    // nothing restores it, so only a real box is ever applied.
    const measure = () => {
      if (destroyed) return;
      const w = el.clientWidth, h = el.clientHeight;
      if (w > 0 && h > 0) {
        fg.width(w).height(h);
        updateZoomFloor(fg.getGraphBbox());
      }
    };
    measure();
    if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
      initialFitFrame = requestFrame(() => {
        initialFitFrame = 0;
        if (destroyed) return;
        measure();
        autoFit(reduced() ? 0 : 400, 40);
      });
    }
    if (typeof ResizeObserver !== 'undefined') {
      api._ro = new ResizeObserver(() => measure());
      api._ro.observe(el);
    }
    applyChrome();
    return api;
  }

  window.EngraphisGraph = {
    create, fitEntityLabels, paintCurvedName, paintKnowledgeMaterial, limitGraphVelocity, PRESETS, PALETTES, STYLE_LAYERS, COMMUNITY_PALS, GRAPH_HEAT, THEME_ETYPE, STYLE_PAL,
    /* Pure helpers, exported so the offline test suite can assert real behaviour (escaping,
       component labelling, bridge detection, stack safety) without a browser or a bundler.
       Nothing in the dashboard uses these; treat them as the engine's unit-test seam. */
    _internals: {
      esc, hexRgb, alpha, contrastOn, communities, betweenness, findBridges, maxOf,
      createNodeClickArbiter, fitScale, softenTrackpadPinch,
      graphNodeRadius, explicitVisualSizeWeight, linearVisualNodeRadius,
      codeCategoryForce, sanitizeEvidenceMetrics, fallbackGravityMass,
      radiusFromGravityMass,
      communityKey, communityCenters,
      semanticRelationshipStrength, semanticRelationshipWidth,
      semanticRelationshipDistance, semanticRelationshipSpring, fitEntityLabels, relationshipRiverGuides, relationshipRiverCurvature,
      turnHeatIntensity, preserveRefreshPosition,
      fallbackCommunityBridges, paintFlowArrow, solarpunkLinkColour,
      nodeName, linkEndpoint, asOfValue, materialRecipe, solarpunkMaterialRecipe, materialTier,
      paintMaterialDirect, paintMaterialSurface,
      renderMaterialSample, sampleMaterialColour,
      materialCacheStats, clearMaterialCache, setMaterialCanvasFactory
    }
  };
})();
