/**
 * Entity: Trading
 * Relationship: Builds the requested visible study-progress workbook from saved research outputs without changing forecasts, gates or application state.
 */
import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
const require=createRequire('C:/Users/jerem/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {Workbook,SpreadsheetFile}=await import(pathToFileURL(require.resolve('@oai/artifact-tool')).href);
const out=path.resolve('outputs/trader-kronos-study-2026-11-15');
const read=async p=>JSON.parse(await fs.readFile(p,'utf8'));
async function records(folder){const names=(await fs.readdir(path.join(out,folder))).filter(n=>n.endsWith('.json')).sort();return Promise.all(names.map(n=>read(path.join(out,folder,n))));}
const [trials,bolt,pattern,garch]=await Promise.all(['trials','bolt','pattern','garch'].map(records));
const workbook=Workbook.create();
const sheets={};
for(const name of ['Progress','Sensitivity','Calibration','Gate Results','Kronos Trials','Other Models','GARCH','Component Backtest'])sheets[name]=workbook.worksheets.add(name);
const column=n=>{let s='';for(n++;n;n=Math.floor((n-1)/26))s=String.fromCharCode(65+(n-1)%26)+s;return s;};
function table(name,headers,rows){
 const s=sheets[name],last=column(headers.length-1),end=rows.length+1;
 s.showGridLines=false;s.getRange(`A1:${last}${end}`).values=[headers,...rows];
 s.getRange(`A1:${last}${end}`).format.font={name:'Arial',size:10,color:'#1f2937'};
 s.getRange(`A1:${last}${end}`).format.rowHeight=20;
 s.getRange(`A1:${last}${end}`).format.columnWidth=15;
 s.getRange(`A1:${last}1`).format={fill:'#243b53',font:{name:'Arial',size:10,bold:true,color:'#ffffff'},rowHeight:34,wrapText:true,verticalAlignment:'center',horizontalAlignment:'center'};
 s.getRange(`A2:${last}${Math.max(2,end)}`).setNumberFormat('0.000');
 s.freezePanes.freezeRows(1);s.freezePanes.freezeColumns(2);
 s.tables.add(`A1:${last}${end}`,true,name.replaceAll(' ','')+'Table');
 return s;
}
const sorted=trials.sort((a,b)=>a.symbol.localeCompare(b.symbol)||a.timeframe.localeCompare(b.timeframe)||a.window.localeCompare(b.window)||a.arm.localeCompare(b.arm));
const tr=sorted.map(r=>{const m=r.metrics??{},v=m.valid??{},q=m.quality??{},c=r.configuration;return [r.symbol,r.timeframe,c.model_variant,r.split,r.arm,c.history_limit,c.horizon,c.temperature,c.top_p,c.top_k,c.sample_count,c.seed,r.status,q.status??'unavailable',q.validPaths??0,q.requestedPaths??c.sample_count,v.terminalReturnPercent??null,v.actualReturnPercent??null,v.terminalDirectionCorrect??null,v.priceMae??null,v.unchangedCloseMae??null,null,v.curveIC??null,v.priceMatchFraction??null,m.strictAccepted??false,new Date(r.cutoff),r.seconds??null,r.record?.modelExecution??'not_attempted',r.reason??q.reason??'',r.case];});
table('Kronos Trials',['Ticker','Frame','Model','Split','Arm','Input bars','Future bars','Temperature','Top-p','Top-k','Samples','Seed','Raw status','Quality status','Valid paths','Requested paths','Mean return (%)','Actual return (%)','Terminal correct','Price MAE ($)','Flat MAE ($)','MAE / flat','Curve IC','Fuzzy wick fit','Strict historical fit','Cutoff (UTC)','Wall seconds','Model execution','Reason','Case ID'],tr);
const ts=sheets['Kronos Trials'];ts.getRange(`V2:V${tr.length+1}`).formulas=tr.map((r,i)=>[`=IF(OR(T${i+2}="",U${i+2}="",U${i+2}=0),"n.a.",T${i+2}/U${i+2})`]);
ts.getRange(`F2:G${tr.length+1}`).setNumberFormat('0');ts.getRange(`J2:L${tr.length+1}`).setNumberFormat('0');ts.getRange(`O2:P${tr.length+1}`).setNumberFormat('0');ts.getRange(`X2:X${tr.length+1}`).setNumberFormat('0.0%');ts.getRange(`Z2:Z${tr.length+1}`).setNumberFormat('yyyy-mm-dd hh:mm');ts.getRange('E:E').format.columnWidth=25;ts.getRange('M:N').format.columnWidth=22;ts.getRange('Z:Z').format.columnWidth=23;ts.getRange('AB:AB').format.columnWidth=23;ts.getRange('AC:AC').format.columnWidth=70;ts.getRange('AD:AD').format.columnWidth=72;
const baseline=new Map(sorted.filter(r=>r.arm==='fixed'&&r.configuration.model_variant==='small'&&r.window.endsWith('-09')).map(r=>[r.symbol+'|'+r.timeframe,r]));
const sensitivity=sorted.filter(r=>r.arm.startsWith('parameter')).map(r=>{const base=baseline.get(r.symbol+'|'+r.timeframe),factor=r.arm.slice(10),a=base?.metrics?.valid??{},b=r.metrics?.valid??{},delta=k=>typeof a[k]==='number'&&typeof b[k]==='number'?b[k]-a[k]:null;return[r.symbol,r.timeframe,factor,base?.configuration[factor]??null,r.configuration[factor]??null,delta('terminalReturnPercent'),delta('signedBias'),delta('curveIC'),delta('priceMatchFraction'),base?.metrics?.quality?.validPaths??0,r.metrics?.quality?.validPaths??0,r.configuration.sample_count,b.terminalDirectionCorrect??null,r.metrics?.strictAccepted??false,r.configuration.history_limit,r.configuration.temperature,r.configuration.top_p,r.configuration.top_k,r.configuration.sample_count,r.configuration.seed,r.case];});
table('Sensitivity',['Ticker','Frame','Factor','Baseline value','Changed value','Return delta (pp)','Bias delta ($)','IC delta','Wick-fit delta','Baseline valid','Changed valid','Requested','Terminal correct','Strict fit','Input bars','Temperature','Top-p','Top-k','Samples','Seed','Case ID'],sensitivity);
sheets.Sensitivity.getRange('C:C').format.columnWidth=23;sheets.Sensitivity.getRange(`I2:I${sensitivity.length+1}`).setNumberFormat('0.0%');sheets.Sensitivity.getRange('U:U').format.columnWidth=72;
const other=[];
for(const [family,rows]of [['Chronos-Bolt',bolt],['Pattern',pattern]])for(const r of rows){const m=r.metrics??r;other.push([family,r.symbol,r.timeframe,r.split,r.window,r.status,m.actualDirection??null,m.predictedDirection??r.predictedDirection??null,m.terminalDirectionCorrect??null,m.priceMae??null,m.unchangedCloseMae??null,r.seconds??null,r.pointStatistic??'direction',r.reason??'']);}
table('Other Models',['Model','Ticker','Frame','Split','Window','Status','Actual direction','Predicted direction','Terminal correct','Price MAE ($)','Flat MAE ($)','Wall seconds','Point statistic','Reason'],other);
sheets['Other Models'].getRange('A:A').format.columnWidth=21;sheets['Other Models'].getRange('N:N').format.columnWidth=65;
const ga=garch.map(r=>[r.symbol,r.timeframe,r.window,r.split,r.status,r.historyReturns,r.garchScore?.QLIKE??null,r.baselineScore?.QLIKE??null,r.garchScore&&r.baselineScore?r.garchScore.QLIKE-r.baselineScore.QLIKE:null,r.garchScore?.MSE??null,r.baselineScore?.MSE??null,r.reason??'', 'Squared percent log returns / bar']);
table('GARCH',['Ticker','Frame','Window','Split','Status','History returns','GARCH QLIKE','Constant QLIKE','QLIKE delta','GARCH MSE','Constant MSE','Reason','Units'],ga);sheets.GARCH.getRange('L:L').format.columnWidth=65;sheets.GARCH.getRange('M:M').format.columnWidth=38;
const groups=new Map();
for(const r of sorted.filter(r=>r.arm==='fixed')){const key=[r.symbol,r.timeframe,r.configuration.model_variant,r.split].join('|');if(!groups.has(key))groups.set(key,[]);groups.get(key).push(r);}
const calibration=[...groups].sort().map(([key,rs])=>{const moving=rs.filter(r=>r.metrics?.actualDirection),usable=moving.filter(r=>r.metrics?.quality?.status==='available'&&r.metrics?.valid);return[...key.split('|'),rs.length,moving.length,moving.filter(r=>r.metrics?.raw?.terminalDirectionCorrect===true).length,moving.filter(r=>r.metrics?.trendBaselineCorrect===true).length,usable.length,usable.filter(r=>r.metrics.valid.terminalDirectionCorrect===true).length,null,null,rs.filter(r=>r.metrics?.strictAccepted).length];});
table('Calibration',['Ticker','Frame','Model','Split','Scheduled','Non-flat actual','Raw mean hits','Baseline hits','Usable outputs','Usable hits','Usable hit rate','Usable coverage','Strict fit passes'],calibration);
sheets.Calibration.getRange(`K2:L${calibration.length+1}`).formulas=calibration.map((_,i)=>[`=IF(I${i+2}=0,"n.a.",J${i+2}/I${i+2})`,`=IF(F${i+2}=0,"n.a.",I${i+2}/F${i+2})`]);sheets.Calibration.getRange(`K2:L${calibration.length+1}`).setNumberFormat('0.0%');
const gateCsv=await fs.readFile(path.join(out,'replay-gates.csv'),'utf8');
const temp=await Workbook.fromCSV(gateCsv,{sheetName:'Source'});const gateGrid=temp.worksheets.getItemAt(0).getUsedRange().values;
const gateRows=gateGrid.slice(1).map(r=>r.map((v,i)=>i>=5&&v!==''?Number(v):v));
table('Gate Results',gateGrid[0],gateRows);sheets['Gate Results'].getRange('F:K').format.columnWidth=22;
const backtest=await read(path.join(out,'paper-backtest-v2.json'));
table('Component Backtest',['Strategy','Risk rule','Cost bps / leg','Split','Frame','Eligible windows','Trades','Mean net return (%)','Positive windows'],backtest.summary.map(r=>[r.strategy,r.risk,r.costBps,r.split,r.timeframe,r.scheduled,r.trades,r.meanNetReturnPercent,r.positiveWindows]));
sheets['Component Backtest'].getRange('A:A').format.columnWidth=31;sheets['Component Backtest'].getRange('C:I').format.columnWidth=20;
sheets.Calibration.getRange(`E2:J${calibration.length+1}`).setNumberFormat('0');sheets.Calibration.getRange(`M2:M${calibration.length+1}`).setNumberFormat('0');
sheets['Gate Results'].getRange(`F2:J${gateRows.length+1}`).setNumberFormat('0');
const progress=sheets.Progress;progress.showGridLines=false;progress.tabColor='#243b53';
progress.getRange('A1:H31').format.font={name:'Arial',size:10,color:'#1f2937'};progress.getRange('A1:H31').format.rowHeight=22;progress.getRange('A1:H31').format.columnWidth=17;
progress.getRange('A2').values=[['FrogTrader sensitivity and calibration']];progress.getRange('A2').format.font={name:'Arial',size:15,bold:true,color:'#182d42'};
progress.getRange('A3').values=[['Saved snapshot (UTC)']];progress.getRange('C3').values=[[new Date()]];progress.getRange('C3:D3').setNumberFormat('yyyy-mm-dd hh:mm:ss');progress.getRange('C:C').format.columnWidth=23;
progress.getRange('A5:F5').values=[['Model / stage','Run budget','Saved results','Quality available','Remaining','State']];progress.getRange('A5:F5').format={fill:'#243b53',font:{name:'Arial',size:10,color:'#ffffff',bold:true},rowHeight:32,wrapText:true};
const nk=tr.length+1,no=other.length+1,ng=ga.length+1;
progress.getRange('A6:F9').values=[['Kronos total',1000,null,null,null,'Running'],['Chronos-Bolt',600,null,null,0,'Executed'],['Pattern classifier',600,null,null,0,'Executed'],['GARCH',600,null,null,0,'Executed']];
progress.getRange('C6:E6').formulas=[[`=COUNTIFS('Kronos Trials'!AB2:AB${nk},"completed")`,`=COUNTIFS('Kronos Trials'!N2:N${nk},"available")`,'=MAX(0,B6-C6)']];
progress.getRange('C7:D7').formulas=[[`=COUNTIFS('Other Models'!A2:A${no},"Chronos-Bolt")`,`=COUNTIFS('Other Models'!A2:A${no},"Chronos-Bolt",'Other Models'!F2:F${no},"available")`]];
progress.getRange('C8:D8').formulas=[[`=COUNTIFS('Other Models'!A2:A${no},"Pattern")`,`=COUNTIFS('Other Models'!A2:A${no},"Pattern",'Other Models'!F2:F${no},"available")`]];
progress.getRange('C9:D9').formulas=[[`=COUNTA('GARCH'!A2:A${ng})`,`=COUNTIFS('GARCH'!E2:E${ng},"available")`]];
progress.getRange('B6:E9').setNumberFormat('0');progress.getRange('A:A').format.columnWidth=25;progress.getRange('F:F').format.columnWidth=22;
progress.getRange('A12').values=[['What these counts mean']];progress.getRange('A12').format.font={bold:true};
for(const [row,text]of [[14,'Quality available is not proof of predictive usefulness or profitability.'],[16,'Sensitivity: paired setting changes. Calibration: fixed-window outcomes.'],[18,'Gate Results: earlier replay applied only to the next adjacent window.'],[20,'Component backtest is exploratory stock-only testing, not a Turtle/options bot.'],[22,'GARCH comparisons require identical cases; availability differs by timeframe.'],[24,'Operational model gates and real saved-Card acceptance remain unfinished.'],[26,'Snapshot workbook; refreshed from immutable saved outputs after each completed stage.']])progress.getRange(`A${row}`).values=[[text]];
progress.getRange('A29').values=[['Source: outputs/trader-kronos-study-2026-11-15; raw trial JSON and fixed comparator outputs.']];
workbook.recalculate();
console.log((await workbook.inspect({kind:'table',range:'Progress!A5:F9',include:'values,formulas',tableMaxRows:6,tableMaxCols:6,maxChars:5000})).ndjson);
console.log((await workbook.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#NUM!|#SPILL!',options:{useRegex:true,maxResults:30},maxChars:2000})).ndjson);
for(const [name,range]of [['Progress','A1:H30'],['Sensitivity','A1:I12'],['Calibration','A1:M12'],['Gate Results','A1:K12'],['Kronos Trials','A1:N12'],['Other Models','A1:I12'],['GARCH','A1:K12'],['Component Backtest','A1:I12']]){
 const blob=await workbook.render({sheetName:name,range,scale:1,format:'png'});await fs.writeFile(path.join(out,`workbook-${name.replaceAll(' ','-')}.png`),new Uint8Array(await blob.arrayBuffer()));
}
const file=await SpreadsheetFile.exportXlsx(workbook);await file.save(path.join(out,'FrogTrader_Study.xlsx'));
console.log(JSON.stringify({file:path.join(out,'FrogTrader_Study.xlsx'),kronos:tr.length,chronos:bolt.length,pattern:pattern.length,garch:garch.length,sensitivity:sensitivity.length,sheets:8}));
