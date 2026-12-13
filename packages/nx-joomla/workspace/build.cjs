// Entity: Projects
// Relationship: Packages the existing React build, Joomla Web Asset Manager registry and positionable workspace rail for installation.
const fs = require('node:fs');
const path = require('node:path');
const { archive } = require('../package.cjs');
const { SaxesParser } = require('saxes');
const out = path.resolve(__dirname, '../../../dist/packages/nx-joomla/workspace');
const client = path.join(out, 'client');
const manifest = JSON.parse(fs.readFileSync(path.join(client, '.vite/manifest.json')));
const entry = manifest['index.html'];
const base = 'media/com_projectapp/client/';
const version = '1.1.17';
function files(root, prefix = '') {
  const result = {};
  for (const item of fs.readdirSync(root, { withFileTypes: true })) {
    const key = prefix + item.name;
    const file = path.join(root, item.name);
    if (item.name.startsWith('.') || item.isSymbolicLink()) throw Error('Unexpected package entry ' + key);
    if (item.isDirectory()) Object.assign(result, files(file, key + '/'));
    else if (item.isFile()) result[key] = fs.readFileSync(file);
    else throw Error('Unsupported file ' + key);
  }
  return result;
}
const pkg = fs.readFileSync(path.join(__dirname, 'pkg_projectsite.xml'));
new SaxesParser().write(pkg.toString()).close();
if (!pkg.includes('<version>' + version + '</version>')) throw Error('Mismatched Joomla package version');
const extensions = {'pkg_projectsite.xml': pkg};
for (const name of ['tpl_workspacepaper','mod_projectrail','com_projectapp']) {
  const entries = files(path.join(__dirname, name));
  for (const [key, body] of Object.entries(entries)) {
    if (!key.endsWith('.xml')) continue;
    new SaxesParser().write(body.toString()).close();
    if (!key.includes('/') && !body.includes('<version>' + version + '</version>')) throw Error(key);
  }
  if (name === 'com_projectapp') {
    const mapped = {
      ...files(path.join(client,'assets'),'assets/'),
      ...files(path.join(client,base,'cesium'),'cesium/'),
      ...files(path.join(client,'worldsignals'),'worldsignals/'),
    };
    for (const key of ['project-home-active.svg','project-home-inactive.svg','favicon.ico']) {
      mapped[key] = fs.readFileSync(path.join(client,key));
    }
    for (const key of Object.keys(mapped)) {
      if (!/\.(?:js|mjs|css|png|gif|jpe?g|webp|svg|ico|woff2?|ttf|wasm|json|geojsonl?|pbf|xml)$/i.test(key)) throw Error(key);
      entries['media/client/' + key] = mapped[key];
    }
    if (!entry?.isEntry || entry.css?.length !== 1 || !mapped['cesium/Widgets/widgets.css']) throw Error('Incomplete build');
    for (const item of Object.values(manifest)) {
      for (const key of [item.file,...(item.css || []),...(item.assets || [])]) {
        if (!mapped[key]) throw Error('Missing chunk ' + key);
      }
    }
    const assets = [
      {name:'com_projectapp.page',type:'style',uri:'com_projectapp/page.css'},
      {name:'com_projectapp.cesium',type:'style',uri:base+'cesium/Widgets/widgets.css'},
      {name:'com_projectapp.workspace',type:'style',uri:base+entry.css[0]},
      {name:'com_projectapp.workspace',type:'script',uri:base+entry.file,attributes:{type:'module'}},
    ];
    entries['media/joomla.asset.json'] = Buffer.from(JSON.stringify({name,version,assets}));
  }
  extensions['packages/' + name + '.zip'] = archive(entries, 5);
}
const zip = archive(extensions, 0);
fs.writeFileSync(path.join(out,'pkg_projectsite.zip'),zip);
console.log('Project site', version, entry.file, zip.length, 'bytes, all archives verified');
