<?php
defined('_JEXEC') or die;
use Joomla\CMS\Factory;
use Joomla\Database\DatabaseInterface;
$app=Factory::getApplication();
$reply=static function(int $status) use ($app) {
    http_response_code($status);
    header('Cache-Control: no-store');
    header('Content-Type: application/json');
    echo json_encode(['accepted'=>$status===202]);
    $app->close();
};
if ($app->getInput()->getMethod()!=='POST' || !\Joomla\CMS\Uri\Uri::getInstance()->isSsl()) $reply(403);
$pub=dirname(JPATH_ROOT).'/keys/publisher.pub';
if (!is_file($pub)) $reply(403);
$message=file_get_contents('php://input',false,null,0,65537);
$signature=base64_decode($_SERVER['HTTP_X_PUBLICATION_SIGNATURE']??'',true);
$key=base64_decode(trim(file_get_contents($pub)),true);
if (!$message || strlen($message)>65536 || strlen((string)$signature)!==64 || strlen((string)$key)!==32
    || !sodium_crypto_sign_verify_detached($signature,$message,$key)) $reply(403);
$data=json_decode($message,true,6);
if (!is_array($data) || ($data['aud']??null)!=='workpage:article' || !is_int($data['time']??null)
    || abs(time()-$data['time'])>180 || !is_string($data['source']??null)
    || !preg_match('~^[a-zA-Z0-9_-]{1,60}:[1-9][0-9]{0,14}:[0-9]{1,12}$~D',$data['source'])
    || !is_string($data['title']??null) || trim($data['title'])==='' || mb_strlen($data['title'])>200
    || !is_string($data['body']??null) || trim($data['body'])==='' || strlen($data['body'])>48000) $reply(422);
$db=Factory::getContainer()->get(DatabaseInterface::class);
$row=(object)['source_hash'=>hash('sha256',$data['source']),'title'=>$data['title'],'body'=>$data['body']];
try { $db->insertObject('#__workpage_imports',$row); }
catch(Throwable $e) {
    $found=$db->setQuery('SELECT id FROM #__workpage_imports WHERE source_hash='.$db->quote($row->source_hash))->loadResult();
    $reply($found ? 409 : 503);
}
$reply(202);
