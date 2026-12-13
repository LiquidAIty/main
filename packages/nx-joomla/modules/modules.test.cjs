// Entity: Projects
// Relationship: Verifies the Joomla module bundle, the native document slots and D3 rendering without an app build.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { unzipSync } = require('fflate');
const { JSDOM, VirtualConsole } = require('jsdom');
const { buildModules } = require('./build.cjs');

const built = buildModules();
function contents(name) {
  return unzipSync(built['mod_project' + name + '.zip']);
}
test('four independent extensions match the package manifest and their sources', () => {
  const pkg = unzipSync(built['pkg_projectmodules.zip']);
  const xml = Buffer.from(pkg['pkg_projectmodules.xml']).toString();
  assert.equal(Object.keys(pkg).length, 5);
  for (const name of ['canvas', 'scene', 'chart', 'connection']) {
    const id = 'mod_project' + name;
    assert.ok(xml.includes('id="' + id + '" client="site">' + id + '.zip'));
    assert.deepEqual(pkg['packages/' + id + '.zip'], built[id + '.zip']);
    const files = contents(name);
    assert.ok(Buffer.from(files[id + '.xml']).toString().includes('module="' + id + '"'));
    assert.deepEqual(Buffer.from(files[id + '.php']), fs.readFileSync(path.join(__dirname, name + '.php')));
    assert.deepEqual(Object.keys(files).sort(), [id + '.php', id + '.xml',
      ...(name === 'connection' ? [] : ['media/js/' + name + '.js'])].sort());
  }
});
test('identical source packages produce identical bytes', () => {
  for (const [name, bytes] of Object.entries(buildModules())) assert.ok(Buffer.from(bytes).equals(built[name]));
});
function browser(t, body, name) {
  const errors = [];
  const console = new VirtualConsole();
  console.on('jsdomError', error => errors.push(error.message));
  console.on('error', message => errors.push(String(message)));
  const dom = new JSDOM(body, { runScripts: 'outside-only', pretendToBeVisual: true, virtualConsole: console });
  t.after(() => { dom.window.close(); assert.deepEqual(errors, []); });
  dom.window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  dom.window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  dom.window.eval(Buffer.from(contents(name)['media/js/' + name + '.js']).toString());
  return dom.window.document;
}
test('D3 uses signed widths and text labels, and retains the underlying values', t => {
  const doc = browser(t, '<table data-project-chart><tbody><tr><th>&lt;b&gt;</th><td>-4</td></tr>' +
    '<tr><th>other</th><td>2</td></tr></tbody></table>', 'chart');
  assert.deepEqual([...doc.querySelectorAll('rect')].map(r => r.getAttribute('width')), ['140', '70']);
  assert.equal(doc.querySelector('svg text').textContent, '<b>');
  assert.equal(doc.querySelector('table').rows.length, 2);
});
test('React Flow mounts once and keeps the existing Joomla form in its own document', async t => {
  const doc = browser(t, '<div data-project-canvas data-height="600">' +
    '<section data-placement="{}" slot="block-82" data-label="Report"><input value="draft"></section></div>', 'canvas');
  const input = doc.querySelector('input');
  const shadow = doc.querySelector('[data-project-canvas]').shadowRoot;
  for (let i = 0; i < 40 && !shadow.querySelector('slot'); i++) await new Promise(resolve => setTimeout(resolve, 25));
  assert.equal(shadow.querySelectorAll('.react-flow').length, 1);
  assert.equal(shadow.querySelector('slot').assignedElements()[0].querySelector('input'), input);
  assert.equal(input.value, 'draft');
  assert.equal(shadow.querySelectorAll('iframe').length, 0);
});
