// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies miniature forecast marks preserve the meaning of native result types and align realized comparison points.
 */
import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { ForecastMiniVisual } from './ForecastMiniVisual';
import type { ComponentResult } from './ForecastWorkbench';

const origin = {timestamp:'2026-11-10T00:00:00Z',close:100,open:100,high:101,low:99,volume:100};
const first = '2026-11-11T00:00:00Z';
const last = '2026-11-12T00:00:00Z';
function result(task: string, native: Partial<NonNullable<ComponentResult['native']>>, normalized?: ComponentResult['normalized']): ComponentResult {
  return {
    task, component:task, family:'Fixture', use:task, phase:'backtest', status:'complete', cutoff:origin.timestamp, origin,
    targets:[first,last], actual:[], history:[origin], seconds:1, normalized,
    native:{label:task,value:0,detail:{},lines:[],bands:[],levels:[],...native},
  };
}
afterEach(cleanup);

it('aligns the realized closes by timestamp on the same scale as the returned path', () => {
  const value = result('return',{lines:[[{timestamp:first,value:99},{timestamp:last,value:101}]]});
  value.actual=[{...origin,timestamp:'2026-11-11T00:00:00+00:00',close:95},{...origin,timestamp:last,close:103}];
  render(<ForecastMiniVisual result={value} task={value.task} color="#79cbd1" />);
  const image=screen.getByRole('img',{name:'Forecast path and realized closes'});
  expect(image.querySelector('polyline')?.getAttribute('points')).toBe('3,10 61,6.5');
  expect(image.querySelector('path')?.getAttribute('d')).toBe('M3,17 L61,3');
});

it.each([
  [result('return',{levels:[95]},{predictedReturn:-0.05}), 'Forecast endpoint'],
  [result('direction',{value:0},{direction:'SELL'}), 'Direction SELL'],
  [result('variance',{}, {variance:0.0004}), 'Predicted variance'],
  [result('range',{value:0.05}), 'Predicted range width'],
  [result('mfe',{levels:[110]}), 'Favorable excursion extent'],
  [result('barrier',{value:[0.2,0.5,0.3],levels:[90,110]}), 'Upper and lower barriers, Upper'],
] as const)('avoids inventing a path for %o', (value,name) => {
  render(<ForecastMiniVisual result={value} task={value.task} color="#79cbd1" />);
  expect(screen.getByRole('img',{name}).querySelector('polyline')).toBeNull();
});

it('draws a volatility trajectory only from supplied variance steps', () => {
  const value=result('variance',{detail:{stepVariance:[0.0004,0.0009]}},{variance:0.00065});
  render(<ForecastMiniVisual result={value} task={value.task} color="#b49edb" />);
  expect(screen.getByRole('img',{name:'Predicted volatility by bar'}).querySelector('polyline')?.getAttribute('points')).toBe('3,17 61,3');
});

it('shows a neutral glyph when no forecast has been returned', () => {
  render(<ForecastMiniVisual task="sequence" color="#79cbd1" />);
  expect(screen.getByRole('img',{name:'sequence output'}).querySelector('polyline')).toBeNull();
});
