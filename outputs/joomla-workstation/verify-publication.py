# Entity: Projects
# Relationship: Exercises a one-use, signed public article transfer from the local Joomla master without exporting its signing key or account credentials.
import base64, json, os, subprocess, pathlib, urllib.request, urllib.error, ssl
base = pathlib.Path(__file__).resolve().parent
keys = base/'.local/keys'
url = 'https://127.0.0.1:8443/index.php?option=com_workpage&task=receive'
ca = (keys/'ca.crt').read_text()
source = r'''
define('_JEXEC', 1);
define('JPATH_BASE',getcwd());
$_SERVER['HTTP_HOST']='127.0.0.1:8087'; $_SERVER['REQUEST_URI']='/index.php'; $_SERVER['SCRIPT_NAME']='/index.php';
$_SERVER['REQUEST_METHOD']='GET'; $_SERVER['SERVER_PORT']=8087;
require_once 'includes/defines.php'; require_once 'includes/framework.php';
$c=Joomla\CMS\Factory::getContainer();
foreach(['session.web','session','JSession',Joomla\CMS\Session\Session::class,Joomla\Session\Session::class,Joomla\Session\SessionInterface::class] as $k) $c->alias($k,'session.web.site');
$app=$c->get(Joomla\CMS\Application\SiteApplication::class);
Joomla\CMS\Factory::$application=$app;
$app->createExtensionNamespaceMap(); $app->loadIdentity();
(new ReflectionMethod($app,'initialiseApp'))->invoke($app); $app->loadDocument();
if (!$app->getIdentity()->guest) exit(2);
$model=$app->bootComponent('com_content')->getMVCFactory()->createModel('Article','Site',['ignore_request'=>true]);
$model->setState('params',Joomla\CMS\Component\ComponentHelper::getParams('com_content'));
$model->setState('filter.published',1);
$model->setState('filter.access',true);
$item=$model->getItem(5);
if(!$item || (int)$item->access!==1 || (int)$item->state!==1 || empty($item->title) || !($item->params->get('access-view'))) exit(3);
$body=trim(html_entity_decode(strip_tags($item->introtext), ENT_QUOTES|ENT_HTML5, 'UTF-8'));
$payload=json_encode(['aud'=>'workpage:article','source'=>'master:'.(int)$item->id.':'.(int)$item->version,'time'=>time(),
   'title'=>strip_tags($item->title),'body'=>$body],JSON_THROW_ON_ERROR);
$pair=sodium_crypto_sign_keypair();
$signature=base64_encode(sodium_crypto_sign_detached($payload,sodium_crypto_sign_secretkey($pair)));
echo base64_encode(sodium_crypto_sign_publickey($pair)),PHP_EOL;
flush();
$ca=base64_decode(trim(fgets(STDIN)),true);
if (!$ca) exit(4);
foreach (['invalid','once','duplicate'] as $test) {
 $ch=curl_init('https://127.0.0.1:8443/index.php?option=com_workpage&task=receive');
 curl_setopt_array($ch,[CURLOPT_CONNECT_TO=>['127.0.0.1:8443:host.docker.internal:8443'], CURLOPT_CAINFO_BLOB=>$ca,
    CURLOPT_CONNECTTIMEOUT=>8,CURLOPT_TIMEOUT=>55,CURLOPT_RETURNTRANSFER=>true,CURLOPT_FOLLOWLOCATION=>false,
    CURLOPT_HTTPHEADER=>['Content-Type: application/json','X-Publication-Signature: '.$signature],
    CURLOPT_POSTFIELDS=>$test==='invalid'?$payload.' ':$payload]);
 $out=curl_exec($ch);
 echo json_encode([$test,curl_getinfo($ch,CURLINFO_HTTP_CODE),curl_error($ch),substr($out,0,80)]),PHP_EOL;
}
'''
def main():
    pub=keys/'publisher.pub'
    if pub.exists():raise RuntimeError('An existing publisher must not be replaced')
    p=subprocess.Popen(['docker','exec','-i','main-project-site-1','php','-r',source],
        text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    first=p.stdout.readline().strip()
    if len(first)!=44 or len(base64.b64decode(first,validate=True))!=32:
        p.kill()
        print('Could not verify public source', first[:100],p.stderr.read()[:300])
        raise SystemExit(1)
    with pub.open('x') as f:f.write(first)
    try:
        out,err=p.communicate(base64.b64encode(ca.encode()).decode()+'\n',timeout=190)
        if err:print(err[:180])
        print(out[:550])
        assert p.returncode==0
        rows=[json.loads(row) for row in out.splitlines()]
        assert [r[1] for r in rows]==[403,202,409]
        print('PASS: signed import accepted once. Tampering and replay denied.')
    finally:
        if pub.read_text()==first:pub.unlink()
        if p.poll() is None:p.kill()
if __name__=='__main__':main()
