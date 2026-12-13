// Entity: Projects
// Relationship: Builds the detached canvas site from its Quinto files, copied UI renderer and native Joomla extensions.
const fs = require('node:fs');
const path = require('node:path');
const { zipSync, unzipSync } = require('fflate');
const { SaxesParser } = require('saxes');
process.chdir(__dirname);
const read=name=>fs.readFileSync(name);
const text=name=>read(name).toString('utf8');
fs.mkdirSync('artifacts',{recursive:true});
function pack(name,files) {
  for (const [filename,bytes] of Object.entries(files)) {
    if (filename.endsWith('.xml') && !filename.includes('/')) new SaxesParser().write(Buffer.from(bytes).toString()).close();
    if(filename.split('/').some(p=>!p||p.startsWith('.')||p.includes('\\'))) throw Error('Invalid archive path');
  }
  const zip=zipSync(files,{level:7,mtime:new Date(2000,0,1)});
  const check=unzipSync(zip);
  for (const [filename,bytes] of Object.entries(files)) if (!Buffer.from(bytes).equals(check[filename])) throw Error(filename);
  fs.writeFileSync('artifacts/'+name+'.zip',zip);
  console.log(name,zip.length);
}
const template={};
for (const file of fs.readdirSync('theme',{recursive:true})) {
  const absolute=path.join('theme',file);
  const stat=fs.lstatSync(absolute);
  if(!stat.isFile()||file.split(path.sep).some(f=>f.startsWith('.')))continue;
  template[file.replaceAll('\\','/')]=read(absolute);
}
template['quinto.php']=template['index.php'];
template['index.php']=read('site/index.php');
template['templateDetails.xml']=Buffer.from(text('theme/templateDetails.xml')
 .replace('<name>wt_quinto_free</name>','<name>workspacepaper</name>')
 .replace('<files>','<files><filename>quinto.php</filename>')
 .replace('<positions>','<positions><position>workpage</position><position>project-canvas</position>'));
pack('tpl_workspacepaper',template);
pack('com_workpage',{'workpage.xml':read('site/workpage.xml'),'site/workpage.php':read('site/workpage.php'),
  'site/receive.php':read('site/receive.php'),'site/frames.php':read('site/frames.php'),
  'admin/sql/install.sql':Buffer.concat([read('site/install.sql'),Buffer.from('\n'),read('site/frames.sql')]),
  'admin/sql/updates/mysql/1.1.0.sql':read('site/frames.sql'),
  'site/tmpl/canvas/default.xml':read('site/default.xml'),'admin/workpage.php':read('site/articles.php'),'admin/access.xml':read('site/access.xml')});
const mod='./source/packages/nx-joomla/modules/';
const archives=require(mod+'build.cjs').buildModules();
for(const [file,bytes] of Object.entries(archives))fs.writeFileSync('artifacts/'+file,bytes);
const compiled=Buffer.from(unzipSync(archives['mod_projectcanvas.zip'])['media/js/canvas.js']).toString();
if(compiled.includes('<iframe') || !compiled.includes('react-flow') || !compiled.includes('#0B0E12'))throw Error('Wrong canvas bundle');
console.log('Copied renderer packaged with the module.');
