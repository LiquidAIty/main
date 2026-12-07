<?php
defined('_JEXEC') or die;

use Joomla\CMS\Factory;
use Joomla\CMS\Router\Route;
use Joomla\CMS\Uri\Uri;

$app = Factory::getApplication();
$base = rtrim(Uri::root(true), '/');
$siteRoot = rtrim(Uri::root(), '/');
$escape = static fn ($value) => htmlspecialchars((string) $value, ENT_QUOTES, 'UTF-8');
$appearance = $this->params->get('appearance', 'dark');
$appearance = in_array($appearance, ['dark', 'light', 'system'], true) ? $appearance : 'dark';
$appearanceTheme = $appearance === 'system' ? 'dark' : $appearance;
$assets = $this->getWebAssetManager();
$assets->useScript('core');
$assets->registerAndUseStyle('template.projecthome.bootstrap', $siteRoot . '/media/vendor/bootstrap/css/bootstrap.min.css', ['version' => 'auto']);
$assets->registerAndUseStyle('template.projecthome', $siteRoot . '/templates/projecthome/css/template.css', ['version' => 'auto'], [], ['template.projecthome.bootstrap']);
?>
<!DOCTYPE html>
<html lang="<?php echo $escape($this->language); ?>" dir="<?php echo $escape($this->direction); ?>" data-bs-theme="<?php echo $escape($appearanceTheme); ?>">
<head>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <jdoc:include type="metas" />
    <jdoc:include type="styles" />
    <jdoc:include type="scripts" />
</head>
<body class="project-home" data-appearance="<?php echo $escape($appearance); ?>">
<a class="skip-link" href="#main-content">Skip to content</a>
<header class="site-header">
    <div class="site-header-inner">
        <a class="brand" href="<?php echo $escape(Route::_('index.php', false)); ?>">
            <span><?php echo $escape($app->get('sitename')); ?></span>
        </a>
        <?php if ($this->countModules('menu')) : ?>
            <nav class="site-nav" aria-label="Project navigation"><jdoc:include type="modules" name="menu" style="none" /></nav>
        <?php endif; ?>
        <?php if (!$app->getIdentity()->guest) : ?>
            <a class="account-link" href="<?php echo $escape(Route::_('index.php?option=com_users&view=profile', false)); ?>">Account</a>
        <?php endif; ?>
    </div>
</header>
<div class="project-layout">
    <jdoc:include type="modules" name="top" style="none" />
    <main id="main-content">
        <jdoc:include type="message" />
        <jdoc:include type="component" />
    </main>
    <jdoc:include type="modules" name="bottom" style="none" />
    <?php if ($this->countModules('footer')) : ?>
        <footer class="site-footer"><jdoc:include type="modules" name="footer" style="none" /></footer>
    <?php endif; ?>
</div>
</body>
</html>
