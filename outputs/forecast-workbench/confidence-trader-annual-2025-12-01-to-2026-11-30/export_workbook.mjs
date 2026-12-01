// Entity: Trading
// Relationship: Publishes indexed annual research evidence in a filterable Excel workbook.
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {createRequire} from 'node:module';
import {fileURLToPath, pathToFileURL} from 'node:url';

const study = path.dirname(fileURLToPath(import.meta.url));
const loader = createRequire(path.join(path.dirname(path.dirname(process.execPath)), 'runtime.cjs'));
const {Workbook, SpreadsheetFile} = await import(pathToFileURL(loader.resolve('@oai/artifact-tool')).href);
const snapshot = JSON.parse(await fs.readFile(path.join(study, 'workbook-snapshot.json'), 'utf8'));
const wb = Workbook.create();
function col(n) {
  return n < 26 ? String.fromCharCode(65+n) : col(Math.floor(n/26)-1) + col(n%26);
}
for (const [name, matrix] of Object.entries(snapshot)) {
  const sh = wb.worksheets.add(name);
  sh.showGridLines = false;
  const [labels,...rows] = matrix;
  const last = col(labels.length-1);
  const end = 4+Math.max(1,rows.length);
  const heading = sh.getRange('A1');
  heading.values = [[name.slice(3)]];
  heading.format.font = {name:'Arial', size:15, bold:true, color:'#114143'};
  sh.getRange('A2').values = [['Annual historical simulation · SPY, GLD and USO']];
  sh.getRange('A2').format.font = {name:'Arial', size:10, italic:true, color:'#4A6466'};
  const data = [labels,...(rows.length?rows:[labels.map(()=>null)])];
  const range = sh.getRange(`A4:${last}${end}`);
  range.values = data;
  const table = sh.tables.add(range, true);
  table.name = 'Research' + name.slice(0,2);
  table.style = 'TableStyleMedium2';
  table.showFilterButton = true;
  sh.getRange(`A4:${last}4`).format = {fill:'#145C60',font:{name:'Arial',size:10,bold:true,color:'#FFFFFF'},rowHeight:24};
  sh.freezePanes.freezeRows(4);
  sh.tabColor = name.startsWith('01') || name.startsWith('09') || name.startsWith('19') ? '#145C60' : '#86ABAA';
  for (let i=0;i<labels.length;i++) {
    const label = labels[i];
    const sampledLength = rows.slice(0,70).reduce((n,r)=>Math.max(n,String(r[i]??'').length),label.length);
    const column = sh.getRange(`${col(i)}4:${col(i)}${end}`);
    column.format.columnWidth = Math.min(70,Math.max(14,label.length+4,Math.min(48,sampledLength+2)));
    const values = sh.getRange(`${col(i)}5:${col(i)}${end}`);
    if (/Accuracy$|Win rate|Drawdown|Return on deployed|Account return|Return per dollar/i.test(label)) values.setNumberFormat('0.00%;(0.00%);0.00%');
    else if (/P&L|equity|deployed|fees|exposure|capital USD|realized|profit USD/i.test(label)) values.setNumberFormat('"$"#,##0.00;("$"#,##0.00);"$"0.00');
    else if (/seconds/i.test(label)) values.setNumberFormat('0.000');
  }
}
wb.recalculate();
const output = path.join(study,'confidence-trader-research.xlsx');
const working = await fs.mkdtemp(path.join(os.tmpdir(),'annual-research-export-'));
const temp = path.join(working,'export.xlsx');
try {
  await (await SpreadsheetFile.exportXlsx(wb)).save(temp);
  const pending=path.join(study,'confidence-trader-research.next.xlsx');
  await fs.copyFile(temp,pending);
  await fs.rename(pending,output);
} finally {
  await fs.rm(temp,{force:true});
  await fs.rm(temp+'.inspect.ndjson',{force:true});
  await fs.rmdir(working).catch(()=>{});
}
if (process.env.RESEARCH_PREVIEW_DIR) {
  await fs.mkdir(process.env.RESEARCH_PREVIEW_DIR,{recursive:true});
  for (const [name,matrix] of Object.entries(snapshot)) {
    const preview = await wb.render({sheetName:name,range:`A1:${col(Math.min(matrix[0].length,4)-1)}9`,scale:1,format:'png'});
    await fs.writeFile(path.join(process.env.RESEARCH_PREVIEW_DIR,name.slice(0,2)+'.png'),new Uint8Array(await preview.arrayBuffer()));
  }
}
console.log(`${Object.keys(snapshot).length} sheets exported to ${output}`);
