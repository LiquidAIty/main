<?php
if (PHP_SAPI !== 'cli') exit;
$root=str_replace('\\','/',__DIR__).'/.local';
chdir($root.'/www');
require 'configuration.php';
$c=new JConfig;
if ($c->db!=='workstation'||$c->host!=='127.0.0.1:13316'||$c->dbprefix!=='wpj_') throw new RuntimeException('Unexpected destination');
$db=mysqli_init();
$db->ssl_set(null,null,$root.'/keys/ca.crt',null,null);
$db->options(MYSQLI_OPT_SSL_VERIFY_SERVER_CERT,true);
$db->real_connect('127.0.0.1',$c->user,$c->password,$c->db,13316,null,MYSQLI_CLIENT_SSL);
$db->set_charset('utf8mb4');
function scalar($sql){global $db;return $db->query($sql)->fetch_row()[0]??null;}
function idFor($type,$element){$id=(int)scalar("SELECT extension_id FROM wpj_extensions WHERE type='$type' AND element='$element' AND client_id=0");if(!$id && $type==='component')$id=(int)scalar("SELECT extension_id FROM wpj_extensions WHERE type='component' AND element='$element'");if(!$id)throw new RuntimeException("Missing $element");return $id;}
if (($argv[1]??'')==='status') {
    foreach (["SHOW SESSION STATUS LIKE 'Ssl_version'","SHOW VARIABLES LIKE 'innodb_encrypt_tables'","SHOW VARIABLES LIKE 'innodb_encrypt_log'",
       "SELECT id,template,home FROM wpj_template_styles WHERE client_id=0",
       "SELECT id,link,template_style_id FROM wpj_menu WHERE home=1 AND client_id=0",
       "SELECT type,count(*) FROM wpj_extensions WHERE extension_id>(SELECT COALESCE(MAX(extension_id),0) FROM wpj_extensions WHERE protected=1 AND extension_id<250) GROUP BY type",
       "SELECT id,module,published,position FROM wpj_modules WHERE module LIKE 'mod_project%'",
       "SELECT COUNT(*) FROM wpj_workpage_imports"] as $query) {
       try {echo json_encode($db->query($query)->fetch_all()),PHP_EOL;}catch(Throwable){}
    }
    exit;
}
if (($argv[1]??'')==='catalog') {
    $rows=$db->query("SELECT extension_id,element,folder,type,client_id,enabled,manifest_cache FROM wpj_extensions ORDER BY extension_id")->fetch_all(MYSQLI_ASSOC);
    foreach($rows as &$row){$info=json_decode($row['manifest_cache'],true);$row['version']=$info['version']??'';$row['author']=$info['author']??'';unset($row['manifest_cache']);}
    echo json_encode($rows, JSON_UNESCAPED_SLASHES);
    exit;
}
$home=(int)scalar('SELECT id FROM wpj_menu WHERE home=1 AND client_id=0 AND published=1');
$style=(int)scalar("SELECT id FROM wpj_template_styles WHERE template='workspacepaper' AND client_id=0");
$component=idFor('component','com_workpage');
$canvas=(int)scalar("SELECT id FROM wpj_modules WHERE module='mod_projectcanvas' AND client_id=0 ORDER BY id LIMIT 1");
$helix=(int)scalar("SELECT extension_id FROM wpj_extensions WHERE type='plugin' AND element='helixultimate' AND folder='system'");
if (!$style || !$home || !$canvas || !$helix) throw new RuntimeException('Missing native style, menu, canvas or Helix');
$db->begin_transaction();
$db->query("UPDATE wpj_extensions SET enabled=1 WHERE extension_id=$helix");
$db->query("UPDATE wpj_template_styles a JOIN wpj_template_styles b ON b.template='wt_quinto_free' AND b.client_id=0 SET a.params=b.params WHERE a.id=$style");
$db->query("UPDATE wpj_menu SET component_id=$component, link='index.php?option=com_workpage&view=canvas', template_style_id=$style, params='{}' WHERE id=$home");
$db->query("UPDATE wpj_modules SET position='workpage', published=1, showtitle=0,access=1, params='{\"source\":\"home-blocks\",\"cache\":\"0\"}' WHERE id=$canvas");
$db->query("INSERT IGNORE INTO wpj_modules_menu(moduleid,menuid) VALUES($canvas,$home)");
$db->commit();
echo "Home menu $home, component $component, canvas $canvas, style $style\n";
$cfg=file_get_contents('configuration.php');
foreach(['sef'=>0,'sef_rewrite'=>0,'force_ssl'=>2,'mailonline'=>0,'frontediting'=>1,'debug'=>0,'editor'=>'none','caching'=>0] as $key=>$value){
    $cfg=preg_replace('/public \$'.preg_quote($key,'/').'\s*=\s*[^;]+;/', 'public $'.$key.' = '.var_export($value,true).';',$cfg);
}
if(file_put_contents('configuration.php',$cfg,LOCK_EX)===false)throw new RuntimeException('Site configuration write failed');
echo 'Site-specific editor permissions retained.'.PHP_EOL;
