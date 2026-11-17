/**
 * Entity: Trading
 * Relationship: Refreshes the study workbook's corrected component-return snapshot while preserving the displayed sensitivity and calibration evidence.
 */
import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const require=createRequire('C:/Users/jerem/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/package.json');
const {Workbook,SpreadsheetFile,FileBlob}=await import(pathToFileURL(require.resolve('@oai/artifact-tool')).href);
const out=path.resolve('outputs/trader-kronos-study-2026-11-15');const file=path.join(out,'FrogTrader_Study.xlsx');
const wb=await SpreadsheetFile.importXlsx(await FileBlob.load(file));
const result=JSON.parse(await fs.readFile(path.join(out,'paper-backtest-v2.json'),'utf8'));
const rows=result.summary.map(r=>[r.strategy,r.risk,r.costBps,r.split,r.timeframe,r.scheduled,r.trades,r.meanNetReturnPercent,r.positiveWindows]);
wb.worksheets.getItem('Component Backtest').getRange(`A2:I${rows.length+1}`).values=rows;
wb.worksheets.getItem('Component Backtest').getRange(`C2:C${rows.length+1}`).setNumberFormat('0');
wb.worksheets.getItem('Component Backtest').getRange(`F2:G${rows.length+1}`).setNumberFormat('0');
wb.worksheets.getItem('Component Backtest').getRange(`I2:I${rows.length+1}`).setNumberFormat('0');
wb.worksheets.getItem('Progress').getRange('A20').values=[['Component returns use corrected V2 cash/share accounting. Not a Turtle/options backtest.']];
const cal=wb.worksheets.getItem('Calibration');const nr=cal.getUsedRange().values.length;cal.getRange(`E2:J${nr}`).setNumberFormat('0');cal.getRange(`M2:M${nr}`).setNumberFormat('0');
const gates=wb.worksheets.getItem('Gate Results');gates.getRange(`F2:J${gates.getUsedRange().values.length}`).setNumberFormat('0');
wb.recalculate();
console.log((await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#NUM!|#SPILL!',options:{useRegex:true,maxResults:10},maxChars:1000})).ndjson);
for(const [sheetName,range]of [['Progress','A1:H30'],['Component Backtest','A1:I12']]){const b=await wb.render({sheetName,range,scale:1,format:'png'});await fs.writeFile(path.join(out,`workbook-${sheetName.replaceAll(' ','-')}.png`),new Uint8Array(await b.arrayBuffer()));}
const xlsx=await SpreadsheetFile.exportXlsx(wb);await xlsx.save(file);console.log(JSON.stringify({file,componentVersion:result.protocol.version,rows:rows.length}));
