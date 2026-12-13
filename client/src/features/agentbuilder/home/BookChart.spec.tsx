// @vitest-environment jsdom
// Entity: Creative Canvas
// Relationship: Tests read-only latest and pinned chart retrieval and the exact navigation reference without giving a presentation any operational tools.

import { fireEvent, cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { BookChart } from './BookChart';
import { applicationFetch } from '../../../lib/applicationApi';

vi.mock('../../../lib/applicationApi',()=>({applicationFetch:vi.fn()}));
afterEach(()=>{cleanup();vi.restoreAllMocks();vi.mocked(applicationFetch).mockReset()});

const book = (id:string) => Response.json({candidateBookId:id, candidates:[{symbol:'FSLR',
  history:[{timestamp:'2026-11-24',close:145},{timestamp:'2026-11-25',close:147.84}]}]});

it.each(['pinned',null])('opens the exact resolved Book with read-only requests for %s',async bookId=>{
  vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue(null);
  const fetch=vi.mocked(applicationFetch);
  const open=vi.fn(), id=bookId??'current';
  if (!bookId) fetch.mockResolvedValueOnce(Response.json({forecasts:[{forecastId:id}]}));
  fetch.mockResolvedValueOnce(book(id));
  render(<BookChart reader={{projectId:'local',deckId:'deck',cardId:'screener',open}}
    symbol="FSLR" bookId={bookId} interactive />);
  fireEvent.click(await screen.findByRole('button',{name:'Open FSLR in the original Book'}));
  expect(open).toHaveBeenCalledWith({symbol:'FSLR',bookId:id});
  expect(fetch.mock.calls.length).toBe(bookId ? 1 : 2);
  for(const [path,init] of fetch.mock.calls){
    expect(path).toContain('/api/trading/forecasts?projectId=local&deckId=deck&cardId=screener');
    expect(init?.method??'GET').toBe('GET');
    expect(init?.body).toBeUndefined();
  }
  expect(fetch.mock.calls.at(-1)?.[0]).toContain('forecastId='+id);
});

it('rejects a mismatched Book without drawing a chart or exposing navigation',async()=>{
  vi.mocked(applicationFetch).mockResolvedValueOnce(book('other'));
  render(<BookChart reader={{projectId:'local',deckId:'deck',cardId:'screener',open:vi.fn()}}
    symbol="FSLR" bookId="pinned" interactive />);
  expect(await screen.findByText('Price history unavailable in this Book.')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
  expect(screen.queryByRole('img')).toBeNull();
});
