<?php
defined('_JEXEC') or die;
$assets = $this->getWebAssetManager();
$assets->registerAndUseStyle('workspacepaper.shell', 'templates/workspacepaper/shell.css');
// Only the compiled application runs on the Webapp origin. Keep optional site
// scripts, scheduler requests and Joomla session options on the CMS origin.
$entry = $assets->getAsset('script', 'com_projectapp.workspace')->getUri();
// Public presentation defaults only. Personal preferences stay in the active
// owner's browser. Never add a Project list or account identity to the shell.
$filmSettings = static function ($name, $tint, $light): array {
    return [
        'preset' => in_array($name, ['approved','clear','black','aqua','amethyst','solar','custom'], true) ? $name : 'approved',
        'tint' => is_string($tint) && preg_match('/^#[a-f0-9]{6}$/iD', $tint) ? $tint : '#498da6',
        'transmission' => is_numeric($light) ? max(30, min(90, (int) $light)) : 70,
    ];
};
$film = $filmSettings($this->params->get('film'), $this->params->get('film_tint'), $this->params->get('transmission'));
$projectFilms = [];
foreach ((array) $this->params->get('project_films', []) as $row) {
    $row = (array) $row;
    $project = trim((string) ($row['project_id'] ?? ''));
    if (preg_match('/^[a-zA-Z0-9_-]{1,128}$/D', $project)) {
        $projectFilms[hash('sha256', $project)] = $filmSettings($row['film'] ?? null, $row['film_tint'] ?? null, $row['transmission'] ?? null);
    }
}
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
<body class="workspacepaper" data-film="<?= $film['preset'] ?>" data-film-tint="<?= $film['tint'] ?>"
      data-film-transmission="<?= $film['transmission'] ?>"
      data-project-films="<?= htmlspecialchars(json_encode((object) $projectFilms), ENT_QUOTES, 'UTF-8') ?>">
<jdoc:include type="modules" name="workspace-left" style="none" />
<jdoc:include type="component" />
<jdoc:include type="modules" name="workspace-right" style="none" />
</body>
</html>
