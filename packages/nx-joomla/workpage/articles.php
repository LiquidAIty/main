<?php
defined('_JEXEC') or die;
use Joomla\CMS\Factory;
use Joomla\CMS\Session\Session;
use Joomla\CMS\Router\Route;
use Joomla\Database\DatabaseInterface;

$app = Factory::getApplication();
$user = $app->getIdentity();
if (!$user->authorise('core.manage','com_workpage') || !$user->authorise('core.create','com_content')) {
    throw new RuntimeException('Access denied', 403);
}
$db=Factory::getContainer()->get(DatabaseInterface::class);
$app->allowCache(false);
$app->setHeader('Cache-Control','private, no-store',true);
$escape=static fn($s)=>htmlspecialchars((string)$s,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');
if ($app->getInput()->getMethod()==='POST') {
    if (!Session::checkToken('post')) throw new RuntimeException('Invalid session',403);
    $id=$app->getInput()->post->getUint('record');
    $cat=$app->getInput()->post->getUint('category');
    if (!$cat || !$user->authorise('core.create','com_content.category.'.$cat)) throw new RuntimeException('Access denied',403);
    $category=$db->setQuery("SELECT id FROM #__categories WHERE extension='com_content' AND published=1 AND id=".(int)$cat)->loadResult();
    if (!$category) throw new RuntimeException('Category unavailable',400);
    $db->transactionStart();
    try {
        $entry=$db->setQuery('SELECT * FROM #__workpage_imports WHERE article_id IS NULL AND id='.(int)$id.' FOR UPDATE')->loadObject();
        if (!$entry) throw new RuntimeException('This submission is no longer pending.',409);
        $model=$app->bootComponent('com_content')->getMVCFactory()->createModel('Article','Administrator',['ignore_request'=>true]);
        $article=['id'=>0,'title'=>$entry->title,'alias'=>'work-'.substr($entry->source_hash,0,24),
            'articletext'=>'<p>'.nl2br($escape($entry->body)).'</p>', 'state'=>0,'catid'=>$cat,'language'=>'*','access'=>1,
            'created_by'=>(int)$user->id,'featured'=>0,'metadesc'=>'','metakey'=>'','images'=>[],'urls'=>[],'attribs'=>[],'metadata'=>[]];
        // A third-party content event can commit the article before the queue row is linked.
        // Recover only this exact, unchanged, unlinked draft from the same editor.
        $prior=$db->setQuery('SELECT id, title, introtext, state, created_by, catid FROM #__content WHERE alias='.
            $db->quote($article['alias']).' AND catid='.(int)$cat.' FOR UPDATE')->loadObject();
        if ($prior) {
            if ((int)$prior->state !== 0 || (int)$prior->created_by !== (int)$user->id ||
                $prior->title !== $entry->title ||
                trim(html_entity_decode(strip_tags($prior->introtext),ENT_QUOTES|ENT_HTML5,'UTF-8')) !== trim($entry->body) ||
                $db->setQuery('SELECT id FROM #__workpage_imports WHERE article_id='.(int)$prior->id)->loadResult()) {
                throw new RuntimeException('A different article is already using this source reference.',409);
            }
            $article['id']=(int)$prior->id;
        }
        if (!$model->save($article)) throw new RuntimeException('Joomla could not save the draft.');
        $articleId=(int)$model->getState('article.id');
        if (!$articleId || (int)$db->setQuery('SELECT state FROM #__content WHERE id='.$articleId)->loadResult()!==0) {
            throw new RuntimeException('Draft verification failed.');
        }
        $db->setQuery('UPDATE #__workpage_imports SET article_id='.$articleId.' WHERE id='.(int)$id)->execute();
        $db->transactionCommit();
        $app->redirect(Route::_('index.php?option=com_content&task=article.edit&id='.$articleId,false));
        return;
    } catch (Throwable $e) {
        $db->transactionRollback();
        error_log('Draft creation failed in '.basename($e->getFile()).' at '.$e->getLine().' ('.get_class($e).')');
        throw $e;
    }
}
$records=$db->setQuery('SELECT * FROM #__workpage_imports WHERE article_id IS NULL ORDER BY id DESC',0,50)->loadObjectList();
$categories=$db->setQuery("SELECT id,title FROM #__categories WHERE extension='com_content' AND published=1 ORDER BY lft")->loadObjectList();
echo '<h1>Project articles</h1>';
if (!$records) echo '<p>No articles awaiting review.</p>';
foreach($records as $entry) : ?>
<article class="mb-5">
 <h2><?= $escape($entry->title) ?></h2>
 <p><?= nl2br($escape($entry->body)) ?></p>
 <form method="post" action="index.php?option=com_workpage">
 <input type="hidden" name="record" value="<?= (int)$entry->id ?>">
 <label>Category <select name="category" required>
 <?php foreach ($categories as $cat) : if (!$user->authorise('core.create','com_content.category.'.$cat->id)) continue; ?>
 <option value="<?= (int)$cat->id ?>"><?= $escape($cat->title) ?></option>
 <?php endforeach; ?></select></label>
 <?= \Joomla\CMS\HTML\HTMLHelper::_('form.token') ?>
 <button class="btn btn-primary" type="submit">Create unpublished draft</button>
 </form>
</article>
<?php endforeach;
