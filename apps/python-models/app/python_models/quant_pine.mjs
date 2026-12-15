// Entity: Trading
// Relationship: Executes daily long signals and optional entry permissions on one PineWASM dataset and returns position, timing and fill evidence.
import {readFileSync} from 'node:fs';
import {initSync,compile,PreparedProgram,PreparedDataset} from '@aiedge/pinewasm';

const {rows,programs,capital,feeBps}=JSON.parse(readFileSync(0,'utf8'));
if(!rows.length||rows.length>10000||!programs.length||programs.length>128||
   !Number.isFinite(capital)||capital<=0||!Number.isFinite(feeBps)||feeBps<0)throw Error('Invalid study size or costs');
const setup=performance.now();
initSync({module:readFileSync(new URL(import.meta.resolve('@aiedge/pinewasm/pinewasm_bg.wasm')))});
const columns=new Float64Array(['open','high','low','close','volume','timestamp'].flatMap(
  k=>rows.map(row=>k==='timestamp'?Date.parse(row[k]):row[k])));
if(!columns.every(Number.isFinite))throw Error('Incomplete candle');
// Historical stock opens can have sub-cent precision. Keep them intact for fill reconciliation.
const data=new PreparedDataset(columns,{open:[],high:[],low:[],close:[],volume:[],time:[],mintick:0.000001});
// Only the last completed bar can issue an intent. Pine's broker processes market orders at the next open.
const compileStart=performance.now();
const compiled=compile(`//@version=6
strategy("Daily originals", initial_capital=${capital},commission_type=strategy.commission.percent,commission_value=${feeBps/100}, margin_long=0, pyramiding=8)
enter = input.source(close,"Entry")
leave = input.source(close,"Exit")
atr = input.source(close,"Wilder N")
risk = input.float(1.0,"Risk")
allocation = input.float(100.0,"Allocation")
turtle = input.bool(false,"Turtle")
units = input.int(4,"Units")
increment = input.float(0.5,"Add N")
stopN = input.float(2.0,"Stop N")
capacity = input.source(close,"Broker fill ceiling")
permission = input.source(close,"Entry permission")
var float basis = 0.0
var float lastFill = 0.0
var float floorPrice = 0.0
held = strategy.position_size
if held > nz(held[1])
    lastFill := open
    floorPrice := math.round((open - stopN * basis)*100.0)/100.0
if held == 0
    basis := atr
    floorPrice := 0.0
int intent = 0
bool add = turtle and held > 0 and strategy.opentrades < units and close-lastFill >= increment*basis
if leave > 0 and held > 0
    strategy.cancel("stop")
    strategy.close_all()
    intent := -1
else
    if held > 0 and turtle and floorPrice > 0
        strategy.exit("stop",stop=floorPrice)
    // The first flat decision following an exit clears the outstanding exit state.
    if (held == 0 and nz(held[1]) == 0 and enter > 0) or add
        cash = strategy.equity - held * close
        available = math.min(cash,strategy.equity*allocation/100.0-held*close)
        size = math.floor(available / close)
        if risk > 0
            size := math.min(size, basis > 0 ? math.floor(strategy.equity*risk/100.0/basis) : 0)
        if size > 0
            intent := size
            if capacity > 0 and permission > 0
                strategy.entry("long",strategy.long,qty=math.min(size,capacity))
plot(strategy.position_size)
plot(strategy.equity)
plot(intent)
plot(floorPrice)
plot(strategy.closedtrades > 0 ? strategy.closedtrades.exit_price(strategy.closedtrades-1) : 0)
`);
if(!compiled.success||!compiled.program)throw Error(JSON.stringify(compiled.diagnostics));
const program=new PreparedProgram(compiled.program);
const compileMs=performance.now()-compileStart;
function run(p){
  const inputs=new Map(),externalSources=new Map();
  for(const [id,values] of [p.entry,p.exit,p.atr].entries()){
    if(values.length!==rows.length||!values.every(Number.isFinite))throw Error('Invalid signal lane');
    const source={scriptId:p.id,plotSlot:id,plotLabel:['Entry','Exit','Wilder N'][id]};
    inputs.set(id,{ExternalSource:source});
    externalSources.set(id,{source,values});
  }
  inputs.set(3,{Float:p.risk}); inputs.set(4,{Float:p.allocation});inputs.set(5,{Bool:p.turtle});
  inputs.set(6,{Int:BigInt(p.units)});inputs.set(7,{Float:p.addN});inputs.set(8,{Float:p.stopN});
  // Reconcile at the broker's opening fill only. No future observation enters a signal,
  // size request or protective rule. Reprice subsequent decisions after a partial fill.
  const source={scriptId:p.id,plotSlot:3,plotLabel:'Broker fill ceiling'};
  const values=Array(rows.length).fill(1e12),adjustments=[];
  inputs.set(9,{ExternalSource:source});
  externalSources.set(9,{source,values});
  const permission={scriptId:p.id,plotSlot:4,plotLabel:'Entry permission'};
  const allowed=p.permit??Array(rows.length).fill(1);
  if(allowed.length!==rows.length||!allowed.every(v=>v===0||v===1))throw Error('Invalid entry permissions');
  inputs.set(10,{ExternalSource:permission});
  externalSources.set(10,{source:permission,values:allowed});
  let runMs=0;
  for(let start=1;start<=rows.length;){
    const result=program.runDataset(data,{inputs,externalSources},true);
    if(!result.strategy||result.strategy.marginCalls||result.runtimeErrors.length||result.barsExecuted!==rows.length||
      result.plots.length!==5||result.plots.some(p=>p.values.length!==rows.length||!p.values.every(Number.isFinite)))
      throw Error('PineWASM execution failed for '+p.id+' '+JSON.stringify(result.runtimeErrors).slice(0,190));
    runMs+=result.runMs;
    const lanes=result.plots.map(p=>Array.from(p.values));
    const [held,equity,intents]=lanes;
    let adjusted=false;
    for(let i=start;i<rows.length;i++){
      const requested=intents[i-1];
      if(requested<=0||!allowed[i-1])continue;
      const cash=equity[i-1]-held[i-1]*rows[i-1].close;
      const unitCost=rows[i].open*(1+feeBps/10000);
      if(!(unitCost>0))throw Error('Invalid execution price');
      const affordable=Math.floor(Math.max(0,cash+1e-9)/unitCost);
      if(requested<=affordable)continue;
      values[i-1]=affordable;
      adjustments.push({bar:i,requested,executed:affordable,cash,price:rows[i].open});
      start=i+1;adjusted=true;break;
    }
    if(!adjusted)return {id:p.id,runMs,compileMs,setupMs:compileStart-setup,trades:result.strategy.trades,lanes,adjustments};
  }
  throw Error('Daily broker failed to settle '+p.id);
}
try{process.stdout.write(JSON.stringify(programs.map(run)));}finally{program.free();data.free();}
