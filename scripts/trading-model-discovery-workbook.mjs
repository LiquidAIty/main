/**
 * Entity: Trading
 * Relationship: Presents measured offline model-discovery coverage and task comparisons in a verifiable progress workbook without changing the app.
 */
import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const require=createRequire('C:/Users/jerem/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {Workbook,SpreadsheetFile}=await import(pathToFileURL(require.resolve('@oai/artifact-tool')).href);
const out=path.resolve('outputs/trader-kronos-study-2026-11-15/broad-discovery-2026-11-16');
const dirs=(await fs.readdir(path.join(out,'reports'),{withFileTypes:true})).filter(x=>x.isDirectory()).map(x=>x.name).sort();
const report=path.join(out,'reports',dirs.at(-1));
const read=async name=>JSON.parse(await fs.readFile(path.join(report,name),'utf8'));
const [rows,counts,manifest,ranking]=await Promise.all(['task-tables.json','counts.json','manifest.json','native-ranking.json'].map(read));
const wb=Workbook.create();
function table(name,headers,values){
 const sheet=wb.worksheets.add(name);sheet.showGridLines=false;
 const last=String.fromCharCode(64+headers.length),end=values.length+6;
 sheet.getRange(`A1:${last}${end}`).format={font:{name:'Arial',size:10,color:'#233547'},columnWidth:13,rowHeight:24};
 sheet.getRange('A1').values=[[name==='Results'?'Offline model comparison':name==='Coverage'?'Execution coverage':name==='Ranking'?'Cross-sectional ranking':'Candidate definitions']];
 sheet.getRange('A1').format.font={name:'Arial',size:16,bold:true,color:'#183447'};
 sheet.getRange('A3').values=[[`Snapshot ${dirs.at(-1)} — development only`]];
 sheet.getRange('A4').values=[['Compare within the same task and timeframe. Positive improvement means lower loss.']];
 sheet.getRange(`A6:${last}${end}`).values=[headers,...values];
 sheet.getRange(`A6:${last}6`).format={fill:'#243b53',font:{name:'Arial',size:10,bold:true,color:'#ffffff'},rowHeight:36,wrapText:true};
 sheet.tables.add(`A6:${last}${end}`,true,name+'Data');sheet.freezePanes.freezeRows(6);sheet.freezePanes.freezeColumns(1);
 sheet.getRange('A:A').format.columnWidth=47;
 return sheet;
}
rows.sort((a,b)=>Number(b.outputs===b.scheduled)-Number(a.outputs===a.scheduled)||a.task.localeCompare(b.task)||a.candidate.localeCompare(b.candidate)||a.timeframe.localeCompare(b.timeframe));
const grid=rows.map(r=>[r.candidate,r.task,r.timeframe,r.horizon,r.marketDateClusters,r.outputs,r.scheduled,null,r.baselineLoss,r.meanLoss,null,r.stage]);
const result=table('Results',['Candidate','Task','Timeframe','H bars','Date clusters','Outputs','Scheduled','Coverage','Baseline loss','Model loss','Loss reduction','Stage'],grid);
result.getRange(`H7:H${grid.length+6}`).formulas=grid.map((_,i)=>[`=F${i+7}/G${i+7}`]);
result.getRange(`K7:K${grid.length+6}`).formulas=grid.map((r,i)=>[r[8]===null||r[9]===null?'="n.a."':`=I${i+7}-J${i+7}`]);
result.getRange(`H7:H${grid.length+6}`).setNumberFormat('0.0%');result.getRange(`I7:K${grid.length+6}`).setNumberFormat('0.00000');
result.getRange(`A7:A${grid.length+6}`).format.wrapText=true;result.getRange(`A7:L${grid.length+6}`).format.rowHeight=32;
const coverage=table('Coverage',['Measure','Count','Meaning'],[
 ['Candidate specifications',counts.candidateSpecifications,'Not all have completed the common screen'],
 ['Additional direct-ranking specification',counts.additionalDirectRankingSpecifications,'Separate whole-cross-section scoring'],
 ['Candidates with receipts',counts.candidatesWithReceipts,'Includes failures and unavailable targets'],
 ['Candidates with outputs',counts.successfulCandidates,'Technical output, not confirmed predictive value'],
 ['Saved evaluation receipts',counts.receiptCount,'Not independent market events'],
 ['Successful outputs',counts.statuses.ok??0,'Actual measured or explicitly cached outputs'],
 ['Failed / unavailable',counts.statuses.failed??0,'Retained; not discarded from coverage'],
 ['Planned main evaluations',counts.scheduledMainOpportunities,'100 specifications x 5 timeframes x 4 dates x 6 symbols'],
 ['Not attempted at review checkpoint',counts.notAttemptedMainOpportunities,'Stopped for owner review; not labelled failed models'],
 ['Symbol / timeframe / windows',counts.uniqueScheduledSymbolWindows,'Same market date can affect multiple symbols'],
 ['Timeframe / date windows',counts.uniqueTimeframeDateWindows,'Timeframes can overlap'],
 ['Cached forecast evaluations',counts.cachedEvaluations,'No new model inference'],
 ['Seed values used',counts.seeds.length,counts.seeds.join(', ')],
 ['Untouched temporal confirmation',0,'Not available in previously inspected dates']]);
coverage.getRange('C:C').format.columnWidth=70;coverage.getRange('B7:B20').setNumberFormat('0');
coverage.getRange('A23').values=[['Source: '+report]];coverage.getRange('A23:C25').merge();coverage.getRange('A23:C25').format.wrapText=true;
const methods=table('Methods',['Candidate','Group','Target','Inputs','Training policy','Baseline'],manifest.candidates.map(c=>[c.id,c.group,c.task,c.inputs,c.training,c.baseline]));
methods.getRange('B:D').format.columnWidth=22;methods.getRange('E:F').format.columnWidth=65;methods.getRange('A7:F106').format.wrapText=true;methods.getRange('A7:F106').format.rowHeight=62;
ranking.sort((a,b)=>a.window.localeCompare(b.window)||Number(a.blockShift)-Number(b.blockShift)||a.seed-b.seed);
const ranks=table('Ranking',['Timeframe','Window','Seed','Shift control','Rank IC','Momentum IC','Top','Bottom','Top-bottom log return'],ranking.map(r=>[r.timeframe,r.window,r.seed,r.blockShift,r.rankIC,r.baselineRankIC,r.top,r.bottom,r.topMinusBottomLogReturn]));
ranks.getRange('A:A').format.columnWidth=16;ranks.getRange('A4').values=[['Four market-date groups. Seed repeats are not independent evidence. No untouched confirmation.']];ranks.getRange(`E7:F${ranking.length+6}`).setNumberFormat('0.000');ranks.getRange(`I7:I${ranking.length+6}`).setNumberFormat('0.00000');
wb.recalculate();
console.log((await wb.inspect({kind:'table',range:'Coverage!A6:C20',include:'values,formulas',tableMaxRows:15,tableMaxCols:3,maxChars:5000})).ndjson);
console.log((await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#NUM!|#SPILL!',options:{useRegex:true,maxResults:20},maxChars:1500})).ndjson);
for(const [sheet,range] of [['Results','A1:L15'],['Coverage','A1:C25'],['Methods','A1:F10'],['Ranking','A1:I14']]){
 const blob=await wb.render({sheetName:sheet,range,scale:1,format:'png'});
 await fs.writeFile(path.join(out,`models-${sheet}.png`),new Uint8Array(await blob.arrayBuffer()));
}
const file=await SpreadsheetFile.exportXlsx(wb);await file.save(path.join(out,'Model_Discovery.xlsx'));
console.log(JSON.stringify({file:path.join(out,'Model_Discovery.xlsx'),rows:rows.length,snapshot:dirs.at(-1)}));
