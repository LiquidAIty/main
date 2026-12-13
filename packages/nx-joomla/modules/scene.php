<?php
defined('_JEXEC') or die;
use Joomla\CMS\Uri\Uri;

$file = trim((string) $params->get('model', ''));
$path = realpath(JPATH_ROOT . '/' . $file);
$images = realpath(JPATH_ROOT . '/images');
if (!$images || !$path || !str_starts_with($path, $images . DIRECTORY_SEPARATOR)
    || !preg_match('~^images/(?:[\w-]+/)*[\w.-]+\.glb$~iD', $file)
    || !is_file($path) || filesize($path) > 32 * 1024 * 1024) {
    return;
}
$app->getDocument()->getWebAssetManager()->registerAndUseScript('mod_projectscene.scene',
    'mod_projectscene/scene.js', [], ['type' => 'module']);
?>
<figure data-project-scene="<?= htmlspecialchars(Uri::root(true) . '/' . $file, ENT_QUOTES, 'UTF-8') ?>">
    <figcaption><?= htmlspecialchars((string) $module->title, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8') ?></figcaption>
</figure>
