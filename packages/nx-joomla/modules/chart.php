<?php
defined('_JEXEC') or die;
$values = json_decode((string) $params->get('values', ''), true, 5);
if (!is_array($values) || !$values || count($values) > 100 || !array_is_list($values)) {
    return;
}
foreach ($values as $row) {
    if (!is_array($row) || !is_string($row['label'] ?? null) || strlen($row['label']) > 120
        || !is_numeric($row['value'] ?? null) || !is_finite((float) $row['value'])) {
        return;
    }
}
$app->getDocument()->getWebAssetManager()->registerAndUseScript('mod_projectchart.chart',
    'mod_projectchart/chart.js', [], ['type' => 'module']);
?>
<table data-project-chart>
    <caption><?= htmlspecialchars((string) $module->title, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8') ?></caption>
    <tbody>
    <?php foreach ($values as $row) : ?>
        <tr><th scope="row"><?= htmlspecialchars($row['label'], ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8') ?></th>
            <td><?= htmlspecialchars((string) $row['value'], ENT_QUOTES, 'UTF-8') ?></td></tr>
    <?php endforeach; ?>
    </tbody>
</table>
