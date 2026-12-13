<?php
defined('_JEXEC') or die;
$assets = $this->getWebAssetManager();
$assets->registerAndUseStyle('workspacepaper.shell', 'templates/workspacepaper/shell.css');
// Only the compiled application runs on the Webapp origin. Keep optional site
// scripts, scheduler requests and Joomla session options on the CMS origin.
$entry = $assets->getAsset('script', 'com_projectapp.workspace')->getUri();
?>
<!doctype html>
<html lang="<?= htmlspecialchars($this->language, ENT_QUOTES, 'UTF-8') ?>" dir="<?= $this->direction ?>">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LiquidAIty</title>
<jdoc:include type="styles" />
<script type="module" src="<?= htmlspecialchars($entry, ENT_QUOTES, 'UTF-8') ?>"></script>
</head>
<body class="workspacepaper">
<jdoc:include type="modules" name="workspace-left" style="none" />
<jdoc:include type="component" />
<jdoc:include type="modules" name="workspace-right" style="none" />
</body>
</html>
