// Entity: Builder Card
// Relationship: Gives Builder a portable read-only agent view with dated findings and selectable evidence.
import React from 'react';

type Finding = { id: string; author: string; asOf: string; observation: string; interpretation?: string };

export function AgentView({ title, findings, onInspect }: {
  title: string; findings: Finding[]; onInspect: (id: string) => void;
}) {
  return <section aria-label={title}>
    <h2>{title}</h2>
    {!findings.length && <p>No findings available.</p>}
    {findings.map(row => <article key={row.id}>
      <header>{row.author} · <time dateTime={row.asOf}>{row.asOf}</time></header>
      <p>{row.observation}</p>
      {row.interpretation && <p>Interpretation — {row.interpretation}</p>}
      <button type="button" onClick={() => onInspect(row.id)}>Inspect source</button>
    </article>)}
  </section>;
}
