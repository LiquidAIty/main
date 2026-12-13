// Entity: Projects
// Relationship: Reads native Joomla template and installer manifests in memory and checks their declared files before site packaging.
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { unzipSync } = require('fflate');
const { SaxesParser } = require('saxes');

function requireValid(condition, message) {
  if (!condition) throw new Error(message);
}

function safePath(name) {
  const parts = name.replace(/\/$/, '').split('/');
  requireValid(name.length <= 1024 && parts.length <= 64 && !/[\\:\x00-\x1f]/.test(name)
    && parts.every(p => p && !/[. ]$/.test(p)), 'Unsafe archive path');
  return name;
}

// Read only the top-level extension metadata. Nested configuration field names are unrelated.
function readManifest(xml, type) {
  const data = { files: [], positions: [], plugins: [], elements: new Set() };
  const stack = [];
  const parser = new SaxesParser();
  parser.on('doctype', () => { throw new Error('Manifest DTDs are not allowed'); });
  parser.on('opentag', ({ name, attributes }) => {
    if (!stack.length) {
      requireValid(name === 'extension' && attributes.type === type, 'Unexpected Joomla extension type');
      data.client = attributes.client;
      data.group = attributes.group;
    }
    requireValid(stack.length < 64, 'Excessive manifest nesting');
    stack.push({ name, attributes, text: '' });
  });
  const append = value => { if (stack.length) stack.at(-1).text += value; };
  parser.on('text', append);
  parser.on('cdata', append);
  parser.on('closetag', () => {
    const { name, attributes, text } = stack.pop();
    const value = text.trim();
    if (stack.length === 1) {
      if (['name', 'version', 'scriptfile', 'template'].includes(name)) {
        requireValid(!Object.hasOwn(data, name), 'Repeated manifest field');
        data[name] = name === 'template' ? attributes.name : value;
      }
    }
    if (stack.length !== 2) return;
    const { name: parent, attributes: section } = stack.at(-1);
    if (parent === 'positions' && name === 'position' && value) data.positions.push(value);
    if (parent === 'plugins' && name === 'plugin') data.plugins.push(attributes);
    if (['files', 'languages', 'media'].includes(parent)) {
      requireValid(parent === 'languages' ? name === 'language' : ['filename', 'file', 'folder'].includes(name),
        'Unsupported manifest file declaration');
      if (parent === 'files' && attributes.plugin) data.elements.add(attributes.plugin);
      const prefix = section.folder ? safePath(section.folder).replace(/\/$/, '') + '/' : '';
      if (parent === 'files' && name !== 'folder' && value === 'index.php') data.entry = true;
      data.files.push(prefix + safePath(value.replace(/\/$/, '')) + (name === 'folder' ? '/' : ''));
    }
  });
  parser.write(new TextDecoder('utf-8', { fatal: true }).decode(xml)).close();
  return data;
}

function inspectTemplate(bytes, expectedHash) {
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  requireValid(expectedHash === undefined || (typeof expectedHash === 'string' &&
    sha256 === expectedHash.toLowerCase()), 'Template SHA-256 mismatch');
  const paths = new Set(), files = new Set(), folders = new Set();
  let xmlSize = 0;
  function allowXml({ originalSize, size, compression }) {
    xmlSize += originalSize;
    requireValid(compression !== 0 || size === originalSize, 'Invalid stored XML size');
    requireValid(originalSize <= 1024 * 1024 && xmlSize <= 4 * 1024 * 1024, 'Excessive XML size');
    return true;
  }
  const manifests = unzipSync(bytes, { filter(entry) {
    const { name, originalSize } = entry;
    const key = safePath(name).toLowerCase();
    requireValid(paths.size < 20000 && !paths.has(key), 'Duplicate or excessive ZIP entries');
    paths.add(key);
    if (originalSize && !name.endsWith('/')) {
      files.add(name);
      for (let i = name.indexOf('/'); i >= 0; i = name.indexOf('/', i + 1)) folders.add(name.slice(0, i + 1));
    }
    return ['templateDetails.xml', 'template/templateDetails.xml', 'installer.xml'].includes(name) && allowXml(entry);
  } });
  function read(name, type) {
    requireValid(Object.hasOwn(manifests, name), 'Missing manifest ' + name);
    const data = readManifest(manifests[name], type);
    const base = name.slice(0, name.lastIndexOf('/') + 1);
    for (const entry of data.files) {
      const target = base + entry;
      requireValid((entry.endsWith('/') ? folders : files).has(target), 'Missing declared asset ' + target);
    }
    if (data.scriptfile) requireValid(files.has(base + safePath(data.scriptfile)), 'Missing installer script');
    return data;
  }
  const wrapped = Object.hasOwn(manifests, 'template/templateDetails.xml');
  requireValid(wrapped !== Object.hasOwn(manifests, 'templateDetails.xml') &&
    wrapped === Object.hasOwn(manifests, 'installer.xml'), 'Expected one site template or a matching system installer');
  const base = wrapped ? 'template/' : '';
  const template = read(base + 'templateDetails.xml', 'template');
  requireValid(template.client === 'site' && template.name && template.version && template.entry,
    'Invalid site template identity or entry point');
  const plugins = [];
  if (wrapped) {
    const installer = read('installer.xml', 'plugin');
    requireValid(installer.group === 'system' && installer.template === template.name && installer.scriptfile,
      'Installer does not identify this template');
    const selected = new Map();
    for (const { group, plugin } of installer.plugins) {
      requireValid(group === 'system' && plugin && /^[\w-]+$/.test(plugin), 'Unsupported bundled plugin');
      const prefix = 'plugins/system/' + plugin;
      const nested = prefix + '/' + plugin + '.xml';
      const flat = prefix + '.xml';
      requireValid(!(paths.has(nested.toLowerCase()) && paths.has(flat.toLowerCase())),
        'Conflicting plugin manifests');
      const name = files.has(nested) ? nested : flat;
      requireValid(!selected.has(name), 'Repeated plugin declaration');
      selected.set(name, { group, plugin });
    }
    // The second pass only inflates manifests explicitly named by this installer.
    Object.assign(manifests, unzipSync(bytes, { filter: entry => selected.has(entry.name) && allowXml(entry) }));
    for (const [name, { group, plugin }] of selected) {
      const manifest = read(name, 'plugin');
      requireValid(manifest.group === group && manifest.elements.size === 1 && manifest.elements.has(plugin)
        && manifest.version, 'Bundled plugin identity mismatch');
      plugins.push({ group, plugin, version: manifest.version });
    }
  }
  return { name: template.name, version: template.version, positions: template.positions, plugins, sha256 };
}

module.exports = async function inspect({ archive, sha256 }, context) {
  const filename = path.resolve(context.root, archive);
  const info = fs.lstatSync(filename, { throwIfNoEntry: false });
  requireValid(/\.zip$/i.test(filename) && info?.isFile() && info.size <= 64 * 1024 * 1024,
    'Expected a local ZIP file of at most 64 MiB');
  const template = inspectTemplate(fs.readFileSync(filename), sha256);
  console.log(JSON.stringify(template, null, 2));
  return { success: true, template };
};
module.exports.inspectTemplate = inspectTemplate;
