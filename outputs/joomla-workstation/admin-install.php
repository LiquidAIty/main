<?php
// Local recovery for publishers whose installer requires Joomla's administrator application.
if (PHP_SAPI !== 'cli') exit;
define('_JEXEC',1);
$private=__DIR__.'/.local';
chdir($private.'/www/administrator');
$_SERVER['HTTP_HOST']='127.0.0.1:8443';
$_SERVER['REQUEST_URI']='/administrator/index.php';
$_SERVER['SCRIPT_NAME']='/administrator/index.php';
$_SERVER['REQUEST_METHOD']='GET';
$_SERVER['HTTPS']='on'; $_SERVER['SERVER_PORT']=8443;
$_SERVER['REMOTE_ADDR']='127.0.0.1';
require_once 'includes/defines.php';
require_once 'includes/framework.php';
use Joomla\CMS\Factory;
use Joomla\CMS\Application\AdministratorApplication;
use Joomla\CMS\Installer\InstallerHelper;
use Joomla\CMS\Installer\Installer;
use Joomla\Database\DatabaseInterface;
$c=Factory::getContainer();
foreach(['session.web','session','JSession',Joomla\CMS\Session\Session::class,Joomla\Session\Session::class,Joomla\Session\SessionInterface::class] as $key) $c->alias($key,'session.web.administrator');
$app=$c->get(AdministratorApplication::class);
Factory::$application=$app;
$app->createExtensionNamespaceMap();
$app->loadIdentity();
(new ReflectionMethod($app,'initialiseApp'))->invoke($app);
$app->loadDocument();
if($app->get('db')!=='workstation'||$app->get('host')!=='127.0.0.1:13316')throw new RuntimeException('Wrong instance');
$account=json_decode(file_get_contents($private.'/keys/local.json'),true,flags:JSON_THROW_ON_ERROR);
$app->login(['username'=>'workstation-admin','password'=>$account['admin']],['action'=>'core.login.admin']);
unset($account);
if(!$app->getIdentity()->authorise('core.manage','com_installer')) throw new RuntimeException('Administrator login required');
$db=$c->get(DatabaseInterface::class);
$jobs=array_slice($argv,1);
foreach ($jobs as $name) {
    if(!preg_match('/^[A-Za-z0-9_-]{1,65}$/D',$name))throw new RuntimeException('Unexpected extension ID');
    $path=$private.'/extra/'.$name.'.zip';
    $metadata=json_decode(file_get_contents($private.'/extra/'.$name.'.json'),true,flags:JSON_THROW_ON_ERROR);
    if(!$metadata['publisherDigest'] || !hash_equals($metadata['sha256'],hash_file('sha256',$path))) throw new RuntimeException('Unexpected content');
    $pack=InstallerHelper::unpack($path,true);
    if(!$pack['type'])throw new RuntimeException('Unrecognized installer');
    try {
        $installer=new Installer();
        $installer->setDatabase($db);
        $ok=$installer->install($pack['extractdir']);
        echo $name, $ok?" installed\n":" declined\n";
    } catch(Throwable $ex) {
        echo $name,' failed ',get_class($ex),' in ',basename($ex->getFile()),' at ',$ex->getLine(),PHP_EOL;
    } finally {
        InstallerHelper::cleanupInstall($app->get('tmp_path').'/'.$name.'.zip',$pack['extractdir']);
    }
}
$app->logout();
