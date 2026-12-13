<?php
defined('_JEXEC') or die;
$escape = static fn($text) => htmlspecialchars((string) $text, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
?>
<section id="project-app" data-project="<?= $escape($projectId) ?>" data-item="<?= $menuId ?>"
    data-workspace="<?= $escape($workspace) ?>" data-card-id="<?= $escape($cardId) ?>">
    <h1><?= $escape($title) ?></h1>
    <a class="button" rel="noreferrer" href="<?= $escape($href) ?>">Open <?= $escape($title) ?> in the signed-in application</a>
</section>
