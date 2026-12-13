<?php
if (PHP_SAPI !== 'cli') exit;
$base = str_replace('\\','/',__DIR__).'/.local';
chdir($base.'/www');
$private = json_decode(file_get_contents($base.'/keys/local.json'),true,flags:JSON_THROW_ON_ERROR);
$argv=['cli/joomla.php','user:add','--username=canvas-editor','--name=Canvas Editor',
    '--password='.$private['editor'],'--email=editor@workstation.invalid','--usergroup=Editor','--no-interaction'];
$_SERVER['argv']=$argv;
$argc=$_SERVER['argc']=count($argv);
$_SERVER['SCRIPT_FILENAME']=$base.'/www/cli/joomla.php';
$_SERVER['PHP_SELF']='cli/joomla.php';
require 'cli/joomla.php';
