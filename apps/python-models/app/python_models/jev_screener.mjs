// Entity: Trading
// Relationship: Runs the pinned upstream fundamental screener on one LiquidAIty evidence basket using the existing Jev provider.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = process.argv[2];
const fromUpstream = name => import(pathToFileURL(join(root, 'src', name + '.ts')).href);
const [edgar, observations, metrics, peers, screen] = await Promise.all(
  ['edgar', 'observation', 'metrics', 'peers', 'screen'].map(fromUpstream),
);
const { asOf, candidates, endpoint, model } = JSON.parse(readFileSync(0, 'utf8'));
const prepared = await Promise.all(candidates.map(async item => {
  if (!item.facts) return item;
  const issuer = edgar.submissionsToProfile(item.submissions);
  const market = item.history.at(-1);
  // The upstream tag resolver can collapse restatements before it builds observations.
  // Filter the raw inputs first so a future amendment cannot hide the earlier report.
  const available = new Set(item.availableAccessions);
  for (const namespace of Object.values(item.facts.facts ?? {})) {
    for (const tag of Object.values(namespace)) {
      for (const [unit, facts] of Object.entries(tag.units ?? {})) {
        tag.units[unit] = facts.filter(fact => typeof fact.filed === 'string' &&
          (fact.filed < asOf || (fact.filed === asOf && available.has(fact.accn))));
      }
    }
  }
  const material = edgar.factsToObservations(item.facts, issuer.entity);
  if (!material.length) return { ...item, reason: 'No SEC company facts at the cutoff.' };
  const slice = observations.buildSlice([...material, observations.observation({
    entity: issuer.entity, metric: observations.PRICE_METRIC, value: market.close,
    validAt: asOf, knownAt: asOf, source: 'alpaca:iex', reliability: 'market',
  })], asOf);
  const row = metrics.computeMetrics(slice, issuer.entity, issuer.sector, item.symbol);
  const filing = item.filing && item.html ? await edgar.fetchFilingText(
    { getText: async () => item.html }, issuer.entity, item.filing,
  ) : undefined;
  return { ...item, row, filing, material };
}));
const tables = peers.buildPeerTables(prepared.flatMap(item => item.row ? [item.row] : []), asOf);
const sdkTransport = projectEvidence => ({
  async systemOne({ state, questions }) {
    const response = await fetch(endpoint, {
      method: 'POST',
      redirect: 'error',
      signal: AbortSignal.timeout(20000),
      headers: { authorization: 'Bearer ' + process.env.OPENROUTER_API_KEY, 'content-type': 'application/json' },
      body: JSON.stringify({ model, state: projectEvidence.length ? { ...state, projectEvidence } : state, questions }),
    });
    if (!response.ok) throw new Error('Jev provider HTTP ' + response.status);
    const native = await response.json();
    const answers = native.answers;
    if (!Object.hasOwn(questions.verdict.criteria, answers?.verdict?.choice ?? '')
      || !Object.hasOwn(questions.sufficiency.criteria, answers?.sufficiency?.choice ?? '')
      || !Number.isFinite(answers?.attractiveness?.score)) throw new Error('Invalid upstream Jev judgment.');
    return native;
  },
});
const judged = [];
const outputs = [];
for (const item of prepared) {
  const { symbol, history, row, material, filing, filingUrl, reason, sourceUrl } = item;
  const projectEvidence = item.projectEvidence ?? [];
  const base = { symbol, history, cutoff: history.at(-1)?.availableAfter, policy: 'fundamental-research',
    marketData: { feed: 'iex' }, evidenceRefs: [sourceUrl, filingUrl].filter(Boolean) };
  if (!row || tables.universeCount < 2) {
    outputs.push({ ...base, status: 'needs_data', reason: reason || 'Insufficient comparable issuer coverage.' });
    continue;
  }
  const context = peers.peerContextFor(tables, row.sector);
  try {
    const result = await screen.askJudgment(sdkTransport(projectEvidence), row, context, filing);
    judged.push({ entity: row.entity, label: symbol, sector: row.sector, result, fromCache: false, metrics: row.metrics });
    outputs.push({ ...base, evidenceRefs: [...base.evidenceRefs, ...projectEvidence.map(know => know.id)],
      status: 'complete', cik: row.entity, sector: row.sector, native: result.answers,
      model: result.model ?? null, recentObservations: material.filter(fact => fact.knownAt >= item.recentSince),
      metrics: row.metrics, filing: filing ? { form: filing.form, filedAt: filing.filedAt, accession: filing.accession } : null,
      normalized: { outcome: result.answers.verdict.choice }, peerCount: context.universe.count });
  } catch (error) {
    outputs.push({ ...base, status: 'unavailable', reason: error.message });
  }
}
console.log(JSON.stringify({ candidates: outputs, shortlist: screen.assemble(judged).map(pick => pick.label),
  questionSet: screen.questionSetFingerprint(), peerCount: tables.universeCount }));
