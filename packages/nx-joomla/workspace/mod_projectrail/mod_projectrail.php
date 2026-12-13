<?php
defined('_JEXEC') or die;
use Joomla\CMS\Factory;
$input = Factory::getApplication()->getInput();
if ($input->getCmd('option') === 'com_projectapp' && $input->getCmd('view') === 'workspace'
    && !defined('PROJECT_RAIL_RENDERED')) {
    define('PROJECT_RAIL_RENDERED', true);
    $spacing = $params->get('spacing', 'standard');
    if (!in_array($spacing, ['compact', 'relaxed'], true)) {
        $spacing = 'standard';
    }
    // Keep Joomla's media picker, but serve only a small local raster in this shell.
    $mark = explode('#', (string) $params->get('mark', ''), 2)[0];
    $logo = '';
    $images = realpath(JPATH_ROOT . '/images');
    if ($images && preg_match('~^images/[\pL\pN._ /-]+\.(?:png|jpe?g|webp)$~iuD', $mark)) {
        $file = realpath(JPATH_ROOT . '/' . $mark);
        if ($file && str_starts_with($file, $images . DIRECTORY_SEPARATOR)
            && is_file($file) && is_readable($file) && filesize($file) <= 262144) {
            $meta = @getimagesize($file);
            if ($meta && in_array($meta['mime'], ['image/png', 'image/jpeg', 'image/webp'], true)
                && $meta[0] <= 2048 && $meta[1] <= 2048) {
                $logo = 'data:' . $meta['mime'] . ';base64,' . base64_encode(file_get_contents($file));
            }
        }
    }
    echo '<div id="project-rail" data-spacing="' . $spacing . '" data-mark="' . $logo . '"></div>';
}
