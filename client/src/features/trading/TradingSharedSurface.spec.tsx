// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies the shared split geometry, full pull-tab travel, shared result-family filtering and saved Count rows.
 */
import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {TradingPullTab, TradingSplitLayout, TradingWorkspaceSplit} from './TradingPullTab';
import {nativeCatalog, nativeRows} from './useNativeTrials';

describe('shared Trading layout and result catalog',()=>{
  it('gives every split the same three-track layout and reaches both extremes',()=>{
    const {container}=render(<TradingSplitLayout share={0}>
      <div>graph</div><div>divider</div><div>sheet</div>
    </TradingSplitLayout>);
    expect(container.firstElementChild?.getAttribute('style')).toContain('minmax(0,0fr) 20px minmax(0,1fr)');
    expect(container.firstElementChild?.className).toContain('trading-split-layout');
  });

  it('moves the shared pull tab continuously and docks at both ends',()=>{
    const onResize=vi.fn(), onRestore=vi.fn();
    render(<TradingPullTab label="Resize chart and spreadsheet" size={250} room={500}
      onResize={onResize} onRestore={onRestore}/>);
    const divider=screen.getByRole('separator',{name:'Resize chart and spreadsheet'});
    const pointer=(type:string,y:number)=>fireEvent(divider,
      Object.assign(new MouseEvent(type,{bubbles:true,button:0,clientY:y}),{isPrimary:true,pointerId:1}));
    pointer('pointerdown',100);
    pointer('pointermove',160);
    expect(onResize).toHaveBeenLastCalledWith(310,false);
    pointer('pointerup',450);
    expect(onResize).toHaveBeenLastCalledWith(500,true);
    fireEvent.keyDown(divider,{key:'ArrowUp',ctrlKey:true});
    expect(onResize).toHaveBeenLastCalledWith(0,true);
    fireEvent.keyDown(divider,{key:'ArrowDown',ctrlKey:true});
    expect(onResize).toHaveBeenLastCalledWith(500,true);
    fireEvent.keyDown(divider,{key:'Enter'});
    expect(onRestore).toHaveBeenCalledTimes(1);
  });

  it('restores the saved split after docking and reopening a workspace',()=>{
    const storageKey='test-trading-workspace-split';
    localStorage.setItem(storageKey, JSON.stringify({share:.625,split:.625}));
    const workspace=<TradingWorkspaceSplit chart={<div>Payoff</div>} sheet={<div>Contracts</div>}
      label="Resize payoff and spreadsheet" storageKey={storageKey}/>;
    const first=render(workspace);
    const divider=()=>screen.getByRole('separator',{name:'Resize payoff and spreadsheet'});
    const pane=(text:string)=>screen.getByText(text).parentElement;
    fireEvent.keyDown(divider(),{key:'ArrowDown',ctrlKey:true});
    expect(pane('Contracts')?.hasAttribute('inert')).toBe(true);
    first.unmount();
    const second=render(workspace);
    expect(pane('Contracts')?.hasAttribute('inert')).toBe(true);
    fireEvent.keyDown(divider(),{key:'Enter'});
    expect(pane('Contracts')?.hasAttribute('inert')).toBe(false);
    expect(pane('Payoff')?.hasAttribute('inert')).toBe(false);
    expect(second.container.firstElementChild?.getAttribute('style')).toContain('minmax(0,0.625fr)');
    second.unmount();
    localStorage.removeItem(storageKey);
  });

  it('includes saved Count studies and rows in the common catalog',()=>{
    const study={id:'count-study',status:'completed',definition:{name:'Exit Count study · USO · awesome_zero',
      ticker:'USO',bot:'awesome_zero',first:'2026-01-05',last:'2026-01-30',periodMode:'saved_count',
      timeframe:'1Day',budget:2}};
    const bundles=nativeCatalog([study]);
    const bundle=bundles.find(item=>item.id==='count-study')!;
    expect(bundle).toBeTruthy();
    const rows=nativeRows([{...study,candidates:[{id:'count-row',status:'completed',
      metrics:{pnl:120,drawdown:.05,count_exits:2}}]}],bundle);
    expect(rows).toHaveLength(1);
    expect(rows[0].strategyFamily).toBe('Count-enhanced bot');
  });


});
