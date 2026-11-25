/**
 * Entity: Trading
 * Relationship: Displays the Workbench's model review, proposed working set, and retained forecast evidence.
 */
import { Fragment, useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';

type Observation = {
  phase: string;
  symbol: string | null;
  timeframe: string | null;
  horizon: number | null;
  cutoff: string;
  seconds: number | null;
};
type Receipt = Observation & {
  forecast_id: string;
  label: string;
  native_value: unknown;
  normalized: unknown;
  measurements: unknown;
  metrics: unknown;
  recipe: unknown;
};
type ArchivedRun = Observation & {
  source: string;
  label: string;
  result: string;
  status: string;
  reason: string | null;
};
type Study = {
  arm: string;
  report: string;
  sample: {
    source: string;
    recipeHash: string | null;
    captureStatus: string;
    symbol: string;
    timeframe: string;
    horizon: number;
    cutoff: string;
    prediction: unknown;
    actual: unknown;
    seconds: number | null;
  } | null;
  windows: {
    timeframe: string;
    horizon: number;
    attempted: number;
    outputs: number;
    scheduled: number;
    dateClusters: number;
    loss: number | null;
    baselineLoss: number | null;
  }[];
};
type AuditModel = {
  id: string;
  family: string;
  method: string;
  use: string;
  nativeOutput: string;
  units: string;
  temporal: string;
  suitability: string;
  proposedNormalization: string;
  application: string;
  disposition: string;
  tradeCountUse?: string;
  workingSetReason: string;
  implementation: string;
  sourceSha256: string;
  recipe: unknown;
  dependency: string | null;
  dependencyVersion: string | null;
  requirements: string;
  supportedFrames: string[];
  status: string;
  savedReceipts: Receipt[];
  workbenchRuns: ArchivedRun[];
  study: Study | null;
};
type Audit = {
  models: AuditModel[];
  modelCount: number;
  proposal: string[];
  archivedSources: string[];
  study: {
    receipts: number;
    successfulOutputs: number;
    cachedEvaluations: number;
    notAttempted: number;
    uniqueTimeframeDateWindows: number;
  };
};

const context = (observation: Observation) => [
  observation.symbol, observation.timeframe, observation.horizon && `${observation.horizon} bars`,
  observation.cutoff, observation.seconds != null && `${observation.seconds} s`,
].filter(Boolean).join(' · ');

function ModelEvidence({ model }: { model: AuditModel }) {
  return <div className="wb-audit-detail">
    <dl className="wb-profile">
      <dt>Model</dt><dd>{model.family} · {model.method}</dd>
      <dt>Native output</dt><dd>{model.nativeOutput}</dd>
      <dt>Units and timing</dt><dd>{model.units} · {model.temporal}</dd>
      <dt>Supported frames</dt><dd>{model.supportedFrames.join(', ') || 'Unavailable in Workbench'}</dd>
      <dt>Requirements</dt><dd>{model.requirements}</dd>
      <dt>Observed status</dt><dd>{model.status}</dd>
      <dt>Count suitability</dt><dd>{model.suitability}</dd>
      {model.tradeCountUse && <><dt>Trade Count use</dt><dd>{model.tradeCountUse}</dd></>}
      <dt>Proposed normalization</dt><dd>{model.proposedNormalization}</dd>
      <dt>Trade application</dt><dd>{model.application}</dd>
      <dt>Disposition</dt><dd>{model.disposition} · {model.workingSetReason}</dd>
    </dl>
    <details><summary>Current recipe and source</summary>
      <p>{model.implementation} · SHA-256 <code>{model.sourceSha256}</code></p>
      {model.dependency&&<p>{model.dependency} · {model.dependencyVersion || 'No installed version recorded'}</p>}
      <p>Daily reference configuration</p><pre>{JSON.stringify(model.recipe, null, 2)}</pre>
    </details>
    {model.savedReceipts.map(receipt => <details key={receipt.forecast_id}>
      <summary>Saved {receipt.phase} · {receipt.label}</summary>
      <p>{context(receipt)} · <code>{receipt.forecast_id}</code></p>
      <pre>{JSON.stringify({ nativeValue: receipt.native_value, measurements: receipt.measurements, normalized: receipt.normalized,
        metrics: receipt.metrics, recipe: receipt.recipe }, null, 2)}</pre>
    </details>)}
    {model.workbenchRuns.length > 0 && <details><summary>Recorded runtimes</summary>
      <ul>{model.workbenchRuns.map(run => <li key={run.source}>
        {run.label} · {run.phase} · {run.status} · {context(run)}
        {run.result && <p>{run.result}</p>}{run.reason && <p>{run.reason}</p>}
        <code>{run.source}</code>
      </li>)}</ul>
    </details>}
    {model.study && <details><summary>Related November 16 study arm</summary>
      <p><code>{model.study.arm}</code> · <code>{model.study.report}</code></p>
      {model.study.windows.length > 0 && <table className="wb-audit-table"><thead><tr>
        <th scope="col">Frame</th><th scope="col">Bars</th><th scope="col">Outputs / attempts / planned</th>
        <th scope="col">Dates</th><th scope="col">Loss / baseline</th>
      </tr></thead><tbody>{model.study.windows.map(window => <tr key={window.timeframe}>
        <td>{window.timeframe}</td><td>{window.horizon}</td>
        <td>{window.outputs} / {window.attempted} / {window.scheduled}</td><td>{window.dateClusters}</td>
        <td>{window.loss?.toPrecision(4) ?? '—'} / {window.baselineLoss?.toPrecision(4) ?? '—'}</td>
      </tr>)}</tbody></table>}
      {model.study.sample && <>
        <p>{model.study.sample.symbol} · {model.study.sample.timeframe} · {model.study.sample.horizon} bars ·
          {' '}{model.study.sample.cutoff} · {model.study.sample.captureStatus}
          {model.study.sample.seconds != null && ` · ${model.study.sample.seconds} s recorded`}</p>
        <pre>{JSON.stringify({ prediction: model.study.sample.prediction, actual: model.study.sample.actual }, null, 2)}</pre>
        <p><code>{model.study.sample.source}</code></p>
        {model.study.sample.recipeHash && <p>Archived recipe <code>{model.study.sample.recipeHash}</code></p>}
      </>}
    </details>}
    {!model.savedReceipts.length && !model.workbenchRuns.length && !model.study && <p>Model output evidence is unavailable.</p>}
  </div>;
}

export function ForecastModelAudit({ scope }: { scope: string }) {
  const [open, setOpen] = useState(false);
  const [audit, setAudit] = useState<Audit | null>(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    if (!open || audit) return;
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await applicationFetch(`/api/trading/forecast/models?${scope}&audit=true`, {
          signal: controller.signal,
        });
        const data = await response.json();
        if (!response.ok || !Array.isArray(data.models)) throw new Error(data.error || 'Model audit unavailable.');
        if (!controller.signal.aborted) {
          setAudit(data);
          setError('');
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : 'Model audit unavailable.');
      }
    })();
    return () => controller.abort();
  }, [audit, open, scope]);

  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Model audit{audit && ` · ${audit.modelCount}`}</summary>
    {open && error && <p role="alert">{error}</p>}
    {open && !error && !audit && <p role="status">Loading forecast evidence…</p>}
    {open && audit && <>
      <details><summary>Proposed working set · {audit.proposal.length}</summary>
        <ul>{audit.models.filter(model => audit.proposal.includes(model.id)).map(model => <li key={model.id}>
          <code>{model.id}</code> · {model.workingSetReason}
        </li>)}</ul>
      </details>
      <details><summary>Study coverage</summary>
        <p>{audit.study.receipts.toLocaleString()} evaluation records · {audit.study.successfulOutputs.toLocaleString()} successful outputs ·
          {' '}{audit.study.cachedEvaluations.toLocaleString()} cached evaluations · {audit.study.notAttempted.toLocaleString()} unattempted ·
          {' '}{audit.study.uniqueTimeframeDateWindows} timeframe-date windows.</p>
        <ul>{audit.archivedSources.map(source => <li key={source}><code>{source}</code></li>)}</ul>
      </details>
      <table className="wb-audit-table"><thead><tr>
        <th scope="col">Model use</th><th scope="col">Disposition</th><th scope="col">Observed status</th>
      </tr></thead><tbody>{audit.models.map(model => <Fragment key={model.id}>
        <tr>
          <td><button type="button" aria-expanded={selected === model.id}
            onClick={() => setSelected(previous => previous === model.id ? null : model.id)}>{model.id}</button></td>
          <td>{model.disposition}</td><td>{model.status}</td>
        </tr>
        {selected === model.id && <tr><td colSpan={3}><ModelEvidence model={model}/></td></tr>}
      </Fragment>)}</tbody></table>
    </>}
  </details>;
}
