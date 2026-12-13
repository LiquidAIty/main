<?php
defined('_JEXEC') or die;
// Only the administrator component can request fresh content. Front-end instances never resolve credentials.
if ($app->getIdentity()->guest || !$app->getIdentity()->authorise('core.manage', 'com_workpage')) return;
$app->allowCache(false);
$app->setHeader('Cache-Control', 'private, no-store', true);
echo '<a href="' . htmlspecialchars(\Joomla\CMS\Uri\Uri::root(true) . '/administrator/index.php?option=com_workpage', ENT_QUOTES) . '">Project articles</a>';
