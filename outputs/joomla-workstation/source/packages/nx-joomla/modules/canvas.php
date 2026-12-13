<?php
defined('_JEXEC') or die;

use Joomla\CMS\Helper\ModuleHelper;

// ModuleHelper selects the current menu, language, publication window and viewing levels.
$position = trim((string) $params->get('source', 'project-canvas'));
if (!preg_match('/^[a-z0-9_-]{1,64}$/D', $position) || $position === $module->position) {
    return;
}
$document = $app->getDocument();
if ($document->getType() !== 'html' || $document->getMetaData('project-canvas-mounted')) {
    return;
}
$document->setMetaData('project-canvas-mounted', '1');
$document->getWebAssetManager()->registerAndUseScript('mod_projectcanvas.canvas',
    'mod_projectcanvas/canvas.js', [], ['type' => 'module']);
$layout = json_decode((string) $params->get('positions', '{}'), true, 8);
$height = max(240, min(2400, (int) $params->get('height', 720)));
$escape = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
?>
<div data-project-canvas data-height="<?= $height ?>" data-menu="<?= (int) ($app->getMenu()->getActive()->id ?? 0) ?>"
    <?php if (class_exists('WorkpageFrames', false)) : ?>
    data-edition="<?= $escape(json_encode(WorkpageFrames::read($app), JSON_THROW_ON_ERROR | JSON_INVALID_UTF8_SUBSTITUTE)) ?>"
    <?php endif; ?>>
<?php foreach (ModuleHelper::getModules($position) as $child) :
    if (!$child->id || $child->module === 'mod_projectcanvas') {
        continue;
    }
    $body = ModuleHelper::renderModule($child, ['style' => 'none']);
    if (trim($body) === '' || preg_match('~<\s*iframe\b~i', $body)) {
        continue;
    }
    $id = (int) $child->id;
    $placement = $layout[$id] ?? [];
    ?>
    <section slot="block-<?= $id ?>" data-label="<?= $escape($child->title) ?>"
        data-placement="<?= $escape(json_encode($placement)) ?>">
        <?php if ($child->showtitle) : ?><h2><?= $escape($child->title) ?></h2><?php endif; ?>
        <?= $body ?>
    </section>
<?php endforeach; ?>
</div>
