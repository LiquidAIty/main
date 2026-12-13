<?php
defined('_JEXEC') or die;
use Joomla\CMS\Factory;
use Joomla\CMS\Helper\ModuleHelper;
$app = Factory::getApplication();
if ($app->getInput()->getCmd('task') === 'receive') {
    require __DIR__ . '/receive.php';
    return;
}
require_once __DIR__ . '/frames.php';
if ($app->getInput()->getCmd('task') === 'frame') {
    WorkpageFrames::write($app);
    return;
}
if ($app->getDocument()->getType() !== 'html') throw new RuntimeException('Page unavailable', 404);
$app->allowCache(false);
$app->setHeader('Cache-Control', 'private, no-store', true);
foreach (ModuleHelper::getModules('workpage') as $instance) {
    if ($instance->module !== 'mod_projectcanvas') continue;
    echo ModuleHelper::renderModule($instance, ['style' => 'none']);
    return;
}
throw new RuntimeException('Assign a Project Canvas to the workpage position.', 503);
