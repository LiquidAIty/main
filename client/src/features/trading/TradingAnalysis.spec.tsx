// @vitest-environment jsdom

/**
 * Entity: Trading
 * Relationship: Verifies the shared chart, grid and Inspector use the same record selection after filtering and sorting.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { TradingAnalysis } from './TradingAnalysis';

afterEach(cleanup);

it('keeps chart, row and detail aligned without a setup action', () => {
  const rows=[{id:'a',label:'Gold',value:8},{id:'b',label:'Oil',value:3}];
  render(<TradingAnalysis rows={rows} label="Research" pinChartSelection
    columns={[{label:'Record',value:row=>row.label},{label:'Value',value:row=>row.value}]}
    chart={(visible,selected,select)=><div>
      <output aria-label="Plotted record">{selected.label}</output>
      {visible.map(row=><button key={row.id} onClick={()=>select(row.id)}>{'Plot '+row.label}</button>)}
    </div>} details={row=><p>{'Evidence for '+row.label}</p>}/>);
  const grid=screen.getByRole('table',{name:'Research'});
  expect(screen.getByRole('separator',{name:'Resize research chart and spreadsheet'})).toBeTruthy();
  const inspector=screen.getByTestId('research-context-inspector');
  expect(inspector.getAttribute('data-open')).toBe('false');
  fireEvent.click(screen.getByRole('button',{name:'Open research Inspector'}));
  expect(within(screen.getByRole('complementary',{name:'Gold'})).getByText('Evidence for Gold')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Plot Oil'}));
  expect(inspector.getAttribute('data-open')).toBe('false');
  expect(within(grid).getByRole('row',{name:'Oil 3'}).getAttribute('aria-selected')).toBe('true');
  expect(within(grid).getAllByRole('row')[1].textContent).toBe('Oil3');
  fireEvent.click(within(grid).getByRole('button',{name:'Gold'}));
  expect(screen.getByLabelText('Plotted record').textContent).toBe('Gold');
  fireEvent.click(within(grid).getByRole('button',{name:'Value'}));
  fireEvent.change(screen.getByLabelText('Filter rows'),{target:{value:'Oil'}});
  fireEvent.click(screen.getByRole('button',{name:'Open research Inspector'}));
  expect(within(screen.getByRole('complementary',{name:'Oil'})).getByText('Evidence for Oil')).toBeTruthy();
  fireEvent.keyDown(within(inspector).getByRole('button',{name:'Move panel'}),{key:'Escape'});
  expect(inspector.getAttribute('data-open')).toBe('false');
});
