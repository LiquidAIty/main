<?php
defined('_JEXEC') or die;
use HelixUltimate\Framework\Core\HelixUltimate;
use HelixUltimate\Framework\Platform\Helper;
use Joomla\CMS\Factory;

$app = Factory::getApplication();
$input = $app->getInput();
$canvas = $input->getCmd('option') === 'com_workpage';
if (!$canvas && !in_array($input->getCmd('option'), ['com_users','com_content'], true)) {
    require __DIR__ . '/quinto.php';
    return;
}
require_once JPATH_PLUGINS . '/system/helixultimate/bootstrap.php';
$theme = new HelixUltimate();
$this->params = Helper::loadTemplateData()->params;
$this->setHtml5(true);
?>
<!DOCTYPE html>
<html lang="<?= htmlspecialchars($this->language, ENT_QUOTES) ?>" dir="<?= htmlspecialchars($this->direction, ENT_QUOTES) ?>">
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <jdoc:include type="metas" />
  <jdoc:include type="styles" />
  <jdoc:include type="scripts" />
  <style>
  <?php if ($canvas) : ?>
  html,body,main,[data-project-canvas]{width:100%;height:100%;margin:0;overflow:hidden}
  body{background:#0b0e12;color:#f5f7fa}
  main{height:100dvh}
  <?php else : ?>
  html{color-scheme:dark}
  body{margin:0;background:#0b0e12;color:#f5f7fa;font:1rem/1.55 system-ui,sans-serif}
  main{max-width:64rem;margin:0 auto;padding:clamp(1rem,4vw,4rem)}
  a{color:#7ecbd4} input,textarea,select,button{font:inherit;max-width:100%}
  textarea{width:100%;min-height:14rem} .control-group{margin-bottom:1rem}
  button{cursor:pointer} fieldset{border:0;padding:0}
  <?php endif; ?>
  </style>
</head>
<body><main<?= $canvas ? ' data-canvas-home' : '' ?>>
  <?php if (!$canvas) : ?><jdoc:include type="message" /><?php endif; ?>
  <jdoc:include type="component" />
</main></body></html>
