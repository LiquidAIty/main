// Entity: Projects
// Relationship: Builds four native Joomla module installers and a combined package from their explicit PHP and browser entry points.
const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { buildSync } = require('esbuild');
const { zipSync, unzipSync } = require('fflate');
const { SaxesParser } = require('saxes');

const modules = {
  canvas: {
    label: 'Project Canvas — React Flow',
    description: 'Use with Project articles to edit and save article frames. Blue follows reading order in a category. Orange links to a related article in a different category. Native modules may also be assigned to the source position.',
    fields: [
      '<field name="source" type="text" label="Source module position" default="project-canvas" filter="cmd" />',
      '<field name="height" type="number" label="Canvas height in pixels" min="240" max="2400" default="720" filter="integer" />',
      '<field name="positions" type="textarea" label="Initial layout by module ID (JSON)" rows="6" filter="string" description="Map each module ID to x, y and width in canvas units." />'
    ]
  },
  scene: {
    label: 'Project Model — Three.js',
    description: 'Orbit a self-contained GLB model from the local images folder. Maximum file size is 32 MiB.',
    fields: ['<field name="model" type="text" label="GLB file under images/" hint="images/models/model.glb" filter="string" />']
  },
  chart: {
    label: 'Project Chart — D3',
    description: 'Display positive and negative numeric data with an accessible table. Supply up to 100 rows.',
    fields: ['<field name="values" type="textarea" rows="10" label="JSON array of label and value pairs" filter="string" />']
  },
  connection: {
    label: 'Project Connection',
    description: 'Read a named server connection as a signed-in user. Use local-status only for the local administrator health check. Never paste credentials into this module.',
    fields: ['<field name="connection" type="text" label="Server connection alias" maxlength="48" filter="cmd" />',
      '<field name="cache" type="hidden" default="0" filter="integer" />']
  }
};
function xml(body) {
  const value = '<?xml version="1.0" encoding="utf-8"?>\n' + body;
  new SaxesParser().write(value).close();
  return Buffer.from(value);
}
function archive(entries) {
  const bytes = zipSync(entries, { mtime: new Date(2000, 0, 1), level: 9 });
  const check = unzipSync(bytes);
  for (const [key, value] of Object.entries(entries)) {
    if (!Buffer.from(value).equals(check[key])) throw new Error('ZIP readback mismatch ' + key);
  }
  return bytes;
}
function make(name, config) {
  const element = 'mod_project' + name;
  const entries = { [element + '.php']: fs.readFileSync(path.join(__dirname, name + '.php')) };
  let media = '';
  if (name !== 'connection') {
    const result = buildSync({
      absWorkingDir: __dirname, entryPoints: [name + (name === 'canvas' ? '.jsx' : '.js')],
      platform: 'browser', format: 'esm', bundle: true, write: false, minify: true, target: 'es2022', jsx: 'automatic',
      define: { 'process.env.NODE_ENV': '"production"', 'import.meta.env.MODE': '"production"',
        'import.meta.env': '{"MODE":"production"}' }, loader: { '.css': 'text' },
      legalComments: 'eof', metafile: true
    });
    for (const filename of Object.keys(result.metafile.inputs)) {
      const input = path.resolve(__dirname, filename);
      const graphic = path.relative(path.resolve(__dirname, '../../../client/src/components/graph'), input);
      if (path.dirname(input) !== __dirname && !input.split(path.sep).includes('node_modules')
        && !['GraphCanvasChrome.tsx', 'graphWorkspaceContract.ts', 'graphVisualTokens.ts'].includes(graphic))
        throw new Error('Unexpected source outside Joomla modules ' + filename);
    }
    if (result.outputFiles.length !== 1) throw new Error('Unexpected extra browser assets');
    entries['media/js/' + name + '.js'] = result.outputFiles[0].contents;
    media = '<media folder="media" destination="' + element + '"><folder>js</folder></media>';
  }
  entries[element + '.xml'] = xml([
    '<extension type="module" client="site" method="upgrade">',
    '<name>' + config.label + '</name><version>1.0.0</version>',
    '<description>' + config.description + '</description>',
    '<files><filename module="' + element + '">' + element + '.php</filename></files>', media,
    '<config><fields name="params"><fieldset name="basic">', ...config.fields,
    '</fieldset></fields></config></extension>'
  ].join('\n'));
  return archive(entries);
}
function buildModules() {
  const packed = {}, files = [];
  for (const [name, config] of Object.entries(modules)) {
    const element = 'mod_project' + name;
    packed['packages/' + element + '.zip'] = make(name, config);
    files.push('<file type="module" id="' + element + '" client="site">' + element + '.zip</file>');
  }
  const manifest = xml(['<extension type="package" method="upgrade">',
    '<name>Project canvas modules</name><packagename>projectmodules</packagename><version>1.0.0</version>',
    '<files folder="packages">', ...files, '</files></extension>'].join('\n'));
  return { ...Object.fromEntries(Object.entries(packed).map(([key, bytes]) => [path.basename(key), bytes])),
    'pkg_projectmodules.zip': archive({ 'pkg_projectmodules.xml': manifest, ...packed }) };
}
function writeModules(root) {
  const packages = buildModules();
  let output = root;
  for (const part of ['dist', 'packages', 'nx-joomla', 'modules']) {
    output = path.join(output, part);
    if (!fs.existsSync(output)) fs.mkdirSync(output);
    const info = fs.lstatSync(output);
    if (info.isSymbolicLink() || !info.isDirectory()) throw new Error('Unsafe output directory');
  }
  for (const [name, bytes] of Object.entries(packages)) {
    const dest = path.join(output, name);
    const temp = dest + '.' + process.pid + '.tmp';
    fs.writeFileSync(temp, bytes, { flag: 'wx' });
    try { fs.renameSync(temp, dest); } finally { if (fs.existsSync(temp)) fs.unlinkSync(temp); }
    console.log(name, bytes.length, createHash('sha256').update(bytes).digest('hex'));
  }
}
module.exports = async function packageModules(_options, context) {
  writeModules(context.root);
  return { success: true };
};
module.exports.buildModules = buildModules;
