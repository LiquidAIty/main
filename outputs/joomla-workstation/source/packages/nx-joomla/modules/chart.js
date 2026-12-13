// Entity: Projects
// Relationship: Adds a signed D3 bar chart to a Joomla data table while preserving its accessible values.
import { select } from 'd3-selection';

for (const table of document.querySelectorAll('table[data-project-chart]')) {
  const data = Array.from(table.rows, r => ({ label: r.cells[0].textContent, value: Number(r.cells[1].textContent) }));
  const max = Math.max(...data.map(d => Math.abs(d.value))) || 1;
  const scale = n => (n / max) * 140;
  const svg = select(table.parentNode).insert('svg:svg', () => table)
    .attr('viewBox', '0 0 640 ' + 30 * data.length).attr('width', '100%').attr('aria-hidden', 'true');
  svg.append('line').attr('x1', 390).attr('x2', 390).attr('y2', 30 * data.length)
    .attr('stroke', 'currentColor').attr('opacity', 0.45);
  const rows = svg.selectAll('g').data(data).join('g').attr('transform', (_, i) => 'translate(0 ' + (30 * i) + ')');
  rows.append('text').attr('y', 20).attr('fill', 'currentColor').text(d =>
    d.label.length > 24 ? d.label.slice(0, 23) + '…' : d.label);
  rows.append('rect').attr('x', d => 390 + Math.min(0, scale(d.value)))
    .attr('width', d => Math.abs(scale(d.value))).attr('y', 7).attr('height', 16)
    .attr('fill', d => d.value < 0 ? '#f2a64a' : '#4fa2ad');
  rows.append('text').attr('x', 636).attr('y', 20).attr('text-anchor', 'end').attr('fill', 'currentColor')
    .text(d => d.value.toLocaleString(undefined, { maximumSignificantDigits: 6 }));
  table.style.cssText = 'position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden';
}
