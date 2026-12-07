<?php
defined('_JEXEC') or die;

use Joomla\CMS\Factory;
use Joomla\CMS\Uri\Uri;

$app = Factory::getApplication();
$base = rtrim(Uri::root(true), '/');
$active = $app->getMenu()->getActive();
$home = (bool) ($active->home ?? false) || ($active->alias ?? '') === 'archive';
$companyFrontDoor = (bool) $this->params->get('company_front_door', false);
$blankArticle = $home ? (int) $active->getParams()->get('blank_theme_article_id', 0) : 0;
$blankHome = $blankArticle > 0
    && $app->getInput()->getCmd('option') === 'com_content'
    && $app->getInput()->getCmd('view') === 'article'
    && $app->getInput()->getInt('id') === $blankArticle;

$this->setMetaData('robots', 'noindex, nofollow');
$assets = $this->getWebAssetManager();
$assets->useScript('core');
$assets->registerAndUseStyle('template.cannarefined', 'templates/cannarefined/css/template.css', ['version' => 'auto']);
if (!$blankHome) {
    $assets->registerAndUseStyle(
        'template.cannarefined.platform',
        rtrim(Uri::root(), '/') . '/templates/cannarefined/css/platform.css',
        ['version' => 'auto'],
        [],
        ['template.cannarefined']
    );
    if (!$companyFrontDoor) {
        $assets->registerAndUseStyle(
            'template.cannarefined.trading',
            rtrim(Uri::root(), '/') . '/templates/cannarefined/css/trading.css',
            ['version' => 'auto'],
            [],
            ['template.cannarefined']
        );
        if ($active?->getParams()->get('portfolio_charts')) {
            $assets->registerAndUseScript(
                'template.cannarefined.trading-charts',
                rtrim(Uri::root(), '/') . '/templates/cannarefined/js/trading.js',
                ['version' => 'auto'],
                ['defer' => true]
            );
        }
    }
}
?>
<!DOCTYPE html>
<html lang="<?php echo $this->language; ?>" dir="<?php echo $this->direction; ?>">
<head>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <jdoc:include type="metas" />
    <jdoc:include type="styles" />
    <jdoc:include type="scripts" />
</head>
<body class="cannarefined<?php echo $home ? ' is-home' : ''; ?><?php echo $companyFrontDoor ? ' company-front-door' : ''; ?>">
<?php if (!$blankHome) : ?>
<a class="skip-link" href="#main-content">Skip to content</a>
<header class="site-header">
    <div class="site-header-inner">
        <a class="brand" href="<?php echo $base; ?>/">
            <?php if ($companyFrontDoor && !$home) : ?>
                <img src="<?php echo $base; ?>/images/liquidaity/logo.jpg" class="company-brand-image" width="67" height="57" alt="LiquidAIty">
            <?php else : ?>
                <span><?php echo htmlspecialchars((string) $app->get('sitename'), ENT_QUOTES, 'UTF-8'); ?></span>
            <?php endif; ?>
        </a>
        <nav class="site-nav" aria-label="Main navigation">
            <jdoc:include type="modules" name="menu" style="none" />
        </nav>
    </div>
</header>
<jdoc:include type="modules" name="top" style="none" />
<?php endif; ?>
<main id="main-content">
    <jdoc:include type="message" />
    <jdoc:include type="component" />
</main>
<?php if (!$blankHome) : ?>
<jdoc:include type="modules" name="bottom" style="none" />
<?php if ($this->countModules('footer')) : ?>
<footer class="site-footer">
    <div class="site-footer-inner"><jdoc:include type="modules" name="footer" style="none" /></div>
</footer>
<?php endif; ?>
<?php endif; ?>
</body>
</html>
