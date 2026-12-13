<?php
defined('_JEXEC') or die;

use Joomla\CMS\Factory;
use Joomla\CMS\Session\Session;
use Joomla\CMS\Uri\Uri;
use Joomla\Database\DatabaseInterface;

// Article content, versions, publication and ACLs belong to com_content.
// Only placement, drawings and editorial connections live in this component.
final class WorkpageFrames
{
    private static function menu($app): int
    {
        $menu = $app->getMenu()->getActive();
        if (!$menu || ($menu->query['option'] ?? '') !== 'com_workpage' ||
            !in_array((int)$menu->access, array_map('intval',$app->getIdentity()->getAuthorisedViewLevels()), true)) {
            throw new RuntimeException('Canvas unavailable', 404);
        }
        return (int)$menu->id;
    }

    private static function editable($user, $article): bool
    {
        if ($user->guest || ((int)$article->checked_out && (int)$article->checked_out !== (int)$user->id)) return false;
        $asset = 'com_content.article.' . (int)$article->id;
        return $user->authorise('core.edit', $asset) ||
            ((int)$user->id === (int)$article->created_by && $user->authorise('core.edit.own', $asset));
    }

    private static function visible($app, int $menu): array
    {
        $db=Factory::getContainer()->get(DatabaseInterface::class);
        $user=$app->getIdentity();
        $levels=array_map('intval',$user->getAuthorisedViewLevels());
        if (!$levels) return [];
        $access=implode(',',$levels);
        $date=$db->quote(Factory::getDate()->toSql());
        $language=$db->quote($app->getLanguage()->getTag());
        $sql="SELECT a.id,a.title,a.created,a.introtext,a.fulltext,a.version,a.state,a.checked_out,a.created_by,a.catid,c.title AS category,
            f.layout,f.revision FROM #__content a
            JOIN #__categories c ON c.id=a.catid AND c.extension='com_content'
            LEFT JOIN #__workpage_frames f ON f.article_id=a.id AND f.menu_id=$menu
            WHERE (f.article_id IS NOT NULL OR (NOT EXISTS (SELECT 1 FROM #__workpage_frames other WHERE other.article_id=a.id)
              AND EXISTS (SELECT 1 FROM #__workpage_imports i WHERE i.article_id=a.id)))
            AND a.access IN ($access) AND a.language IN ('*',$language) AND c.language IN ('*',$language)
            AND a.state IN (0,1) AND c.published=1 AND c.access IN ($access)
            AND NOT EXISTS (SELECT 1 FROM #__categories ancestor WHERE ancestor.lft<c.lft AND ancestor.rgt>c.rgt
              AND ancestor.id<>1 AND (ancestor.published<>1 OR ancestor.access NOT IN ($access)))
            AND (a.publish_up IS NULL OR a.publish_up<=$date) AND (a.publish_down IS NULL OR a.publish_down>$date)
            ORDER BY a.id";
        $result=[];
        foreach($db->setQuery($sql)->loadObjectList() as $a) {
            $can=self::editable($user,$a);
            if ((int)$a->state!==1 && !$can) continue;
            $layout=json_decode($a->layout ?: '{}',true) ?: [];
            // Private working notes never travel with the public article.
            if (!$can) unset($layout['margin']);
            $html=$a->introtext."\n".$a->fulltext;
            $body=trim(html_entity_decode(strip_tags(preg_replace('~<(?:br\s*/?|/p|/h[1-6]|/li)>[ \t]*\r?\n?~i',"\n",$html)), ENT_QUOTES|ENT_HTML5,'UTF-8'));
            $plain=!trim((string)$a->fulltext) && !preg_match('~<(?!/?p>|br\s*/?>)~i',$html);
            $result[(int)$a->id]=['id'=>(int)$a->id,'title'=>$a->title,'text'=>$body,'date'=>substr($a->created,0,10),
                'catid'=>(int)$a->catid,'category'=>$a->category,
                'published'=>(int)$a->state===1,'editable'=>$can,'plain'=>$plain,'version'=>(int)$a->version,
                'revision'=>(int)$a->revision,'layout'=>$layout];
        }
        foreach($result as &$page) {
            $page['layout']['links']=array_values(array_filter($page['layout']['links'] ?? [],
                static fn($link)=>isset($result[$link['target']]) && $result[$link['target']]['catid']!==$page['catid']));
        }
        unset($page);
        return $result;
    }

    public static function read($app): array
    {
        $menu=self::menu($app);
        $user=$app->getIdentity();
        $items=self::visible($app,$menu);
        $categories=self::categories($app);
        $canCreate=(bool)$categories;
        $canEdit=$canCreate || in_array(true,array_column($items,'editable'),true);
        return ['articles'=>array_values($items),'menu'=>$menu,'categories'=>$categories,'root'=>Uri::root(true),
            'guest'=>(bool)$user->guest,'create'=>$canCreate,'token'=>$canEdit ? Session::getFormToken() : null];
    }

    private static function categories($app): array
    {
        $user=$app->getIdentity();
        if ($user->guest) return [];
        $levels=implode(',',array_map('intval',$user->getAuthorisedViewLevels()));
        if (!$levels) return [];
        $db=Factory::getContainer()->get(DatabaseInterface::class);
        $choices=$db->setQuery("SELECT c.id,c.title FROM #__categories c WHERE c.extension='com_content'
            AND c.published=1 AND c.access IN ($levels)
            AND c.language IN ('*',".$db->quote($app->getLanguage()->getTag()).")
            AND NOT EXISTS (SELECT 1 FROM #__categories p WHERE p.id<>1 AND p.lft<c.lft AND p.rgt>c.rgt
                AND (p.published<>1 OR p.access NOT IN ($levels))) ORDER BY c.lft")->loadObjectList();
        $out=[];
        foreach ($choices as $cat) {
            $asset='com_content.category.'.(int)$cat->id;
            if ($user->authorise('core.create',$asset) && $user->authorise('core.edit',$asset)) {
                $out[]=['id'=>(int)$cat->id,'title'=>$cat->title];
            }
        }
        return $out;
    }

    private static function requireValue(bool $ok): void
    {
        if (!$ok) throw new InvalidArgumentException('Invalid frame data');
    }

    private static function line($s,int $limit): string
    {
        self::requireValue(is_string($s) && mb_strlen($s)<=$limit);
        return trim($s);
    }

    public static function layout(array $v,int $id,array $allowed): array
    {
        $out=[];
        foreach(['x'=>[-1000000,1000000],'y'=>[-1000000,1000000],'width'=>[320,1800],
                 'height'=>[260,2400],'angle'=>[-180,180],'order'=>[0,10000000]] as $key=>[$min,$max]) {
            $val=$v[$key]??null;
            self::requireValue((is_float($val)||is_int($val)) && is_finite($val) && $val>=$min && $val<=$max);
            $out[$key]=round($val,3);
        }
        foreach(['agent'=>60,'margin'=>1600,'reference'=>900] as $key=>$max) $out[$key]=self::line($v[$key]??'', $max);
        if ($out['reference']!=='') {
            $url=parse_url($out['reference']);
            self::requireValue(filter_var($out['reference'],FILTER_VALIDATE_URL)!==false && ($url['scheme']??'')==='https'
                && !isset($url['user']) && !isset($url['pass']));
        }
        $out['links']=[];
        self::requireValue(is_array($v['links']??null) && count($v['links'])<=60);
        foreach($v['links'] as $link) {
            $target=$link['target']??0;
            $label=self::line($link['label']??'',140);
            self::requireValue(is_int($target) && isset($allowed[$target]) && $id!==$target && $label!=='');
            $item=['target'=>$target,'label'=>$label];
            foreach(['u','v'] as $axis) {
                $n=$link[$axis]??null;
                self::requireValue((is_int($n)||is_float($n)) && $n>=0 && $n<=1);
                $item[$axis]=round($n,4);
            }
            $out['links'][]=$item;
        }
        $out['ink']=[];
        self::requireValue(is_array($v['ink']??null) && count($v['ink'])<=100);
        foreach($v['ink'] as $stroke) {
            self::requireValue(is_string($stroke) && strlen($stroke)<=12000 &&
                preg_match('/^M[0-9]{1,4},[0-9]{1,4}(?:[ML][0-9]{1,4},[0-9]{1,4})+$/D',$stroke)===1);
            $out['ink'][]=$stroke;
        }
        $out['image']='';
        if (!empty($v['image'])) {
            self::requireValue(is_string($v['image']) && str_starts_with($v['image'],'data:image/webp;base64,') && strlen($v['image'])<=1400000);
            $raw=base64_decode(substr($v['image'],23),true);
            $info=$raw ? @getimagesizefromstring($raw) : false;
            self::requireValue($info && $info[2]===IMAGETYPE_WEBP && $info[0]<=2400 && $info[1]<=2400);
            $out['image']='data:image/webp;base64,'.base64_encode($raw);
        }
        return $out;
    }

    public static function write($app): void
    {
        $send=static function(int $code,array $data) use ($app) {
            http_response_code($code);
            header('Content-Type: application/json; charset=utf-8');
            header('Cache-Control: private, no-store');
            echo json_encode($data,JSON_UNESCAPED_SLASHES|JSON_INVALID_UTF8_SUBSTITUTE);
            $app->close();
        };
        $user=$app->getIdentity();
        if ($user->guest || $app->getInput()->getMethod()!=='POST' || !Session::checkToken('post')) $send(403,['error'=>'Sign in again to edit.']);
        $db=Factory::getContainer()->get(DatabaseInterface::class);
        $started=false;
        try {
            $menu=self::menu($app);
            $post=$app->getInput()->post;
            $raw=$post->get('frame','','raw');
            self::requireValue(is_string($raw) && strlen($raw)<=2000000);
            $data=json_decode($raw,true,10,JSON_THROW_ON_ERROR);
            $id=$data['id']??null;
            self::requireValue(is_int($id) && $id>=0 && is_array($data['layout']??null));
            $rows=self::visible($app,$menu);
            $create=$id===0;
            $category=$create ? ($data['catid']??0) : ($rows[$id]['catid']??0);
            if ($create && !in_array($category,array_column(self::categories($app),'id'),true)) $send(403,['error'=>'Editor access required.']);
            if (!$create && empty($rows[$id]['editable'])) $send(403,['error'=>'This page cannot be edited.']);
            $layout=self::layout($data['layout'],$id,$rows);
            foreach ($layout['links'] as $link) self::requireValue($rows[$link['target']]['catid']!==$category);
            $db->transactionStart();
            $started=true;
            if ($create) {
                $title=self::line($data['title']??'',160);
                $body=self::line($data['text']??'',30000);
                self::requireValue($title!=='');
                $model=$app->bootComponent('com_content')->getMVCFactory()->createModel('Form','Site',['ignore_request'=>true]);
                $article=['id'=>0,'title'=>$title,'alias'=>'frame-'.bin2hex(random_bytes(12)),'catid'=>$category,
                    'articletext'=>'<p>'.nl2br(htmlspecialchars($body,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8')).'</p>',
                    'state'=>0,'access'=>1,'language'=>'*','created_by'=>(int)$user->id,'featured'=>0,
                    'images'=>[],'urls'=>[],'attribs'=>[],'metadata'=>[],'metadesc'=>'','metakey'=>''];
                if (!$model->save($article)) throw new RuntimeException('Draft save failed');
                $id=(int)$model->getState($model->getName().'.id');
                if (!$id || (int)$db->setQuery('SELECT state FROM #__content WHERE id='.$id)->loadResult()!==0) throw new RuntimeException('Draft verification failed');
            } else {
                $locked=$db->setQuery('SELECT version,checked_out FROM #__content WHERE id='.$id.' FOR UPDATE')->loadObject();
                if (!$locked || (int)$locked->version!==($data['version']??null) || ((int)$locked->checked_out && (int)$locked->checked_out!==(int)$user->id)) {
                    throw new RuntimeException('Conflict',409);
                }
            }
            $old=$db->setQuery("SELECT revision,layout FROM #__workpage_frames WHERE menu_id=$menu AND article_id=$id FOR UPDATE")->loadObject();
            if ((int)($old->revision??0)!==($data['revision']??null)) throw new RuntimeException('Conflict',409);
            if (!$create && isset($data['title'], $data['text']) &&
                ($rows[$id]['title']!==$data['title'] || $rows[$id]['text']!==$data['text'])) {
                self::requireValue($rows[$id]['plain'] && !$rows[$id]['published']);
                $title=self::line($data['title'],160);
                $body=self::line($data['text'],30000);
                self::requireValue($title!=='');
                $model=$app->bootComponent('com_content')->getMVCFactory()->createModel('Form','Site',['ignore_request'=>true]);
                $item=$model->getItem($id);
                if (!$item || (int)$item->state!==0) throw new RuntimeException('Conflict',409);
                $values=['id'=>$id,'catid'=>(int)$item->catid,'title'=>$title,'alias'=>$item->alias,
                    'articletext'=>'<p>'.nl2br(htmlspecialchars($body,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8')).'</p>','state'=>0];
                if (!$model->save($values)) throw new RuntimeException('Article save failed');
            }
            // Preserve relationships that the current editor cannot see.
            $prior=json_decode($old->layout??'{}',true);
            foreach ($prior['links']??[] as $link) if (!isset($rows[$link['target']])) $layout['links'][]=$link;
            $record=(object)['menu_id'=>$menu,'article_id'=>$id,'revision'=>(int)($old->revision??0)+1,
                'layout'=>json_encode($layout,JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR)];
            if ($old) $db->updateObject('#__workpage_frames',$record,['menu_id','article_id']);
            else $db->insertObject('#__workpage_frames',$record);
            $db->transactionCommit();
            $started=false;
            $send(200,['id'=>$id,'revision'=>$record->revision,'version'=>(int)$db->setQuery('SELECT version FROM #__content WHERE id='.$id)->loadResult()]);
        } catch (Throwable $e) {
            if ($started) $db->transactionRollback();
            $conflict=$e->getCode()===409;
            if (!$conflict) {
                $origin=$e->getTrace()[0]??[];
                error_log('Frame save: '.get_class($e).' '.basename($e->getFile()).':'.$e->getLine().' caller '.
                    basename($origin['file']??'').':'.(int)($origin['line']??0));
            }
            $send($conflict?409:400,['error'=>$conflict?'This page changed elsewhere. Refresh before saving.':'Could not save the frame. Check the article, image and links.']);
        }
    }
}
