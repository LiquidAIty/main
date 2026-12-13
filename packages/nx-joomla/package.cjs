// Entity: Projects
// Relationship: Packages a Joomla site's declared public template files and menu component for installation through Nx.
const fs = require('node:fs');
const path = require('node:path');
const { zipSync, unzipSync } = require('fflate');
const { SaxesParser } = require('saxes');

function check(condition, message) {
  if (!condition) throw new Error(message);
}

// Check every segment, including Windows junctions and output directories, before following it.
function resolveInside(root, relative, create = false) {
  let current = root;
  for (const part of relative.split('/')) {
    check(/^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$/.test(part), 'Unsafe package path: ' + relative);
    current = path.join(current, part);
    if (create && !fs.existsSync(current)) fs.mkdirSync(current);
    const stat = fs.lstatSync(current);
    check(!stat.isSymbolicLink() && (stat.isDirectory() || (!create && stat.isFile() && stat.nlink === 1)),
      'Unsafe link or special file: ' + current);
  }
  return current;
}

function manifest(xml, type, name) {
  const files = [], stack = [];
  const parser = new SaxesParser();
  parser.on('doctype', () => { throw new Error('Unsafe manifest doctype'); });
  parser.on('opentag', tag => {
    if (!stack.length) {
      check(tag.name === 'extension' && tag.attributes.type === type && tag.attributes.method === 'upgrade'
        && (type !== 'template' || tag.attributes.client === 'site'), 'Wrong Joomla extension type');
    }
    stack.push({ ...tag, text: '' });
  });
  parser.on('text', value => { if (stack.length) stack.at(-1).text += value; });
  const fields = {};
  parser.on('closetag', () => {
    const node = stack.pop(), parent = stack.at(-1);
    const value = node.text.trim();
    if (stack.length === 1 && ['name', 'version'].includes(node.name)) {
      check(!Object.hasOwn(fields, node.name), 'Repeated extension field');
      fields[node.name] = value;
    }
    if (['files', 'media'].includes(node.name)) {
      const folder = node.attributes.folder || '';
      const expected = type === 'template' ? '' : node.name === 'media' ? 'media'
        : parent.name === 'administration' ? 'admin' : 'site';
      check(folder === expected && (node.name !== 'media' || node.attributes.destination === name),
        'Unsafe manifest folder or media destination');
    }
    if (!['files', 'media'].includes(parent?.name)) return;
    check(['filename', 'folder'].includes(node.name) && /^[a-zA-Z0-9_-]+(?:\.[A-Za-z0-9]+)*$/.test(value),
      'Unsafe manifest entry: ' + value);
    const prefix = parent.attributes.folder ? parent.attributes.folder + '/' : '';
    files.push(prefix + value + (node.name === 'folder' ? '/' : ''));
  });
  parser.write(xml.toString('utf8')).close();
  check(fields.name === name && /^\d+\.\d+\.\d+$/.test(fields.version || ''), 'Wrong extension name or version');
  return files;
}

function archive(entries, level = 9) {
  const sorted = Object.fromEntries(Object.entries(entries).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0));
  const zip = zipSync(sorted, { level, mtime: new Date(2000, 0, 1) });
  const unpacked = unzipSync(zip);
  check(Object.keys(unpacked).length === Object.keys(sorted).length
    && Object.entries(sorted).every(([name, content]) => Buffer.from(content).equals(unpacked[name])),
  'Joomla archive failed readback');
  return zip;
}

function buildPackage({ template, assets }, context) {
  const root = context.projectsConfigurations.projects[context.projectName].root;
  check(/^[a-z][a-z0-9_]*$/.test(template), 'Invalid Joomla template name');
  const site = resolveInside(context.root, root);
  function read(dir, name) {
    const content = fs.readFileSync(resolveInside(site, dir + '/' + name));
    check(content.length, 'Empty file: ' + name);
    return content;
  }
  const templateDir = 'templates/' + template;
  const templateXml = read(templateDir, 'templateDetails.xml');
  const declared = manifest(templateXml, 'template', template);
  const roots = ['index.php', 'project.php', 'cycle.php', 'templateDetails.xml'];
  const allowed = [...roots, 'css/', 'js/', 'images/', 'html/'];
  check(declared.sort().join('|') === allowed.sort().join('|'), 'Unexpected template manifest files or folders');
  check(new Set(assets.map(name => name.toLowerCase())).size === assets.length, 'Duplicate template asset');
  for (const name of assets) {
    check(/^(?:css\/[\w-]+\.css|js\/[\w-]+\.js|images\/[\w-]+\.(?:svg|png|jpe?g|webp)|html\/[\w-]+\/[\w-]+\.php)$/.test(name),
      'Unsafe template asset: ' + name);
  }
  for (const folder of declared.filter(name => name.endsWith('/'))) {
    check(assets.some(name => name.startsWith(folder)), 'Missing template assets: ' + folder);
  }
  const templateFiles = Object.fromEntries([...roots, ...assets].map(name => [name, read(templateDir, name)]));
  const componentDir = 'extensions/com_projectapp';
  const componentXml = read(componentDir, 'projectapp.xml');
  const componentManifest = manifest(componentXml, 'component', 'com_projectapp');
  const expected = ['admin/services/', 'site/src/', 'site/tmpl/', 'media/joomla.asset.json', 'media/css/'];
  check(componentManifest.sort().join('|') === expected.sort().join('|'), 'Unexpected component manifest files or folders');
  const componentFiles = Object.fromEntries([
    'projectapp.xml', 'admin/services/provider.php', 'site/src/Controller/DisplayController.php',
    'site/tmpl/app/default.php', 'site/tmpl/app/default.xml', 'media/joomla.asset.json', 'media/css/page.css'
  ].map(name => [name, read(componentDir, name)]));
  const registry = JSON.parse(componentFiles['media/joomla.asset.json']);
  const [style] = registry.assets;
  check(registry.name === 'com_projectapp' && registry.assets.length === 1 && style.name === 'com_projectapp.page'
    && style.type === 'style' && style.uri === 'com_projectapp/page.css', 'Unexpected Joomla asset registry');

  const packageXml = [
    '<?xml version="1.0" encoding="utf-8"?>',
    '<extension type="package" method="upgrade">',
    '  <name>Project site</name><packagename>projectsite</packagename><version>1.0.0</version>',
    '  <files folder="packages">',
    '    <file type="component" id="com_projectapp">com_projectapp.zip</file>',
    '    <file type="template" id="' + template + '" client="site">tpl_' + template + '.zip</file>',
    '  </files>',
    '</extension>'
  ].join('\n');
  const zip = archive({
    'pkg_projectsite.xml': Buffer.from(packageXml),
    'packages/com_projectapp.zip': archive(componentFiles),
    ['packages/tpl_' + template + '.zip']: archive(templateFiles)
  });
  const output = resolveInside(context.root, 'dist/' + root, true);
  const destination = path.join(output, 'pkg_projectsite.zip');
  const temp = destination + '.' + process.pid + '.tmp';
  fs.writeFileSync(temp, zip, { flag: 'wx' });
  try {
    fs.renameSync(temp, destination);
  } finally {
    if (fs.existsSync(temp)) fs.unlinkSync(temp);
  }
  return destination;
}

module.exports = async function packageProject(options, context) {
  console.log('Joomla package: ' + buildPackage(options, context));
  return { success: true };
};
module.exports.archive = archive;
