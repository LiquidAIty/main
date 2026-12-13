// Entity: Projects
// Relationship: Tests offline Joomla template inspection, installer identity checks and isolated Nx packaging.
const assert = require('node:assert/strict');
const test = require('node:test');
const { zipSync } = require('fflate');
const { inspectTemplate } = require('./inspect-template.cjs');

const template = '<extension type="template" client="site"><name>sample</name><version>1.2.3</version>' +
  '<positions><position>logo</position><position>right</position></positions>' +
  '<files><filename>index.php</filename><folder>css/</folder></files></extension>';
const basic = { 'templateDetails.xml': template, 'index.php': 'index', 'css/site.css': 'body{}' };
const wrapped = {
  'installer.xml': '<extension type="plugin" group="system"><scriptfile>installer.php</scriptfile>' +
    '<plugins><plugin plugin="layout" group="system"/></plugins><template name="sample"/></extension>',
  'installer.php': '<?php throw new Exception();',
  'plugins/system/layout.xml': '<extension type="plugin" group="system"><version>2.0</version>' +
    '<files><filename plugin="layout">layout.php</filename></files></extension>',
  'plugins/system/layout.php': 'plugin',
  ...Object.fromEntries(Object.entries(basic).map(([name, content]) => ['template/' + name, content]))
};

function archive(files) {
  return zipSync(Object.fromEntries(Object.entries(files)
    .filter(([, value]) => value !== null)
    .map(([key, value]) => [key, Buffer.from(value)])));
}

test('reads a native site template and can pin its exact source bytes', () => {
  const bytes = archive(basic);
  const result = inspectTemplate(bytes);
  assert.equal(result.name, 'sample');
  assert.equal(result.version, '1.2.3');
  assert.deepEqual(result.positions, ['logo', 'right']);
  assert.deepEqual(result.plugins, []);
  assert.deepEqual(inspectTemplate(bytes, result.sha256), result);
  assert.throws(() => inspectTemplate(bytes, '0'.repeat(64)), /SHA-256/);
});

test('identifies a system installer and its bundled plugin without executing PHP', () => {
  assert.deepEqual(inspectTemplate(archive(wrapped)).plugins,
    [{ group: 'system', plugin: 'layout', version: '2.0' }]);
  for (const [name, value] of Object.entries(wrapped)) {
    for (const missing of [null, '']) {
      assert.throws(() => inspectTemplate(archive({ ...wrapped, [name]: missing })), name);
    }
    if (name === 'installer.xml' || name === 'plugins/system/layout.xml') {
      const invalid = name === 'installer.xml'
        ? value.replace('name="sample"', 'name="other"')
        : value.replace('plugin="layout"', 'plugin="other"');
      assert.throws(() => inspectTemplate(archive({ ...wrapped, [name]: invalid })), /identity|identify/);
    }
  }
  const other = wrapped['installer.xml'].replace('plugin="layout"', 'plugin="other"');
  assert.throws(() => inspectTemplate(archive({ ...wrapped, 'installer.xml': other })),
    /Missing manifest plugins\/system\/other\.xml/);
});

test('rejects mixed, malformed, unsafe, non-site and ambiguous input', () => {
  for (const patch of [
    { 'installer.xml': wrapped['installer.xml'], 'installer.php': wrapped['installer.php'] },
    { ...wrapped }, { '../file': 'bad' }, { 'CSS/SITE.CSS': 'duplicate' },
    { 'templateDetails.xml': '<!DOCTYPE x>' + template },
    { 'templateDetails.xml': template.replace('site', 'administrator') },
    { 'templateDetails.xml': template.replace('index.php', '../index.php') },
    { 'templateDetails.xml': template.repeat(5000) },
    { 'templateDetails.xml': template.replace('</extension>', '') },
  ]) assert.throws(() => inspectTemplate(archive({ ...basic, ...patch })));
});

test('checks media and language paths relative to their own source folders', () => {
  const files = {
    ...basic,
    'templateDetails.xml': template.replace('</extension>',
      '<media folder="media"><folder>images</folder></media>' +
      '<languages folder="lang"><language tag="en-GB">site.ini</language></languages></extension>'),
    'media/images/logo.svg': 'image',
    'lang/site.ini': 'label'
  };
  assert.equal(inspectTemplate(archive(files)).name, 'sample');
  for (const name of ['media/images/logo.svg', 'lang/site.ini']) {
    assert.throws(() => inspectTemplate(archive({ ...files, [name]: null })), /Missing declared asset/);
  }
});

test('uses a single declared plugin manifest and ignores unrelated configuration XML', () => {
  const nested = {
    ...wrapped,
    'plugins/system/layout/layout.xml': wrapped['plugins/system/layout.xml'],
    'plugins/system/layout/layout.php': 'plugin',
    'plugins/system/layout/fields.xml': 'x'.repeat(1024 * 1024 + 1)
  };
  assert.throws(() => inspectTemplate(archive(nested)), /Conflicting plugin/);
  delete nested['plugins/system/layout.xml'];
  delete nested['plugins/system/layout.php'];
  assert.deepEqual(inspectTemplate(archive(nested)).plugins,
    [{ group: 'system', plugin: 'layout', version: '2.0' }]);
  nested['installer.xml'] = wrapped['installer.xml'].replace('</plugins>',
    '<plugin group="system" plugin="layout"/></plugins>');
  assert.throws(() => inspectTemplate(archive(nested)), /Repeated plugin/);
});

test('Nx plugin targets are independent of the site and application builds', () => {
  const { targets } = require('./project.json');
  const pkg = require('./package.json');
  const { executors } = require('./executors.json');
  assert.equal(targets['inspect-template'].executor, './packages/nx-joomla:inspect-template');
  assert.equal(targets.pack.executor, 'nx:run-commands');
  assert.equal(targets.pack.options.commands.length, 2);
  assert.match(targets.pack.options.commands[1], /^npm pack \.\/packages\/nx-joomla --ignore-scripts /);
  assert.doesNotMatch(JSON.stringify([targets, pkg.dependencies]), /vite|client\/|project-site|:build/iu);
  for (const entry of Object.values(executors)) {
    for (const file of [entry.implementation, entry.schema]) assert.ok(pkg.files.includes(file.slice(2)));
  }
});
