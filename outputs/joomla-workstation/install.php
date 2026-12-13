<?php
// Local installer. No root or site password is sent through a child process command line.
$base = str_replace('\\', '/', __DIR__) . '/.local';
$private = json_decode(file_get_contents($base . '/keys/local.json'), true, flags: JSON_THROW_ON_ERROR);
if (is_file($base . '/www/configuration.php')) exit("Existing site preserved.\n");
$db = mysqli_init();
$db->ssl_set(null, null, $base.'/keys/ca.crt', null, null);
$db->options(MYSQLI_OPT_SSL_VERIFY_SERVER_CERT, true);
$db->real_connect('127.0.0.1', 'root', $private['root'], null, 13316, null, MYSQLI_CLIENT_SSL);
$ssl=$db->query("SHOW STATUS LIKE 'Ssl_version'")->fetch_row()[1];
if (!in_array($ssl, ['TLSv1.2','TLSv1.3'], true)) throw new RuntimeException('Database TLS is required');
echo 'Database ' . $ssl . PHP_EOL;
$db->query("CREATE DATABASE IF NOT EXISTS workstation CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci");
$db->query("CREATE USER IF NOT EXISTS 'site'@'127.0.0.1' IDENTIFIED BY '".$db->real_escape_string($private['db'])."' REQUIRE SSL");
$db->query("GRANT ALL ON workstation.* TO 'site'@'127.0.0.1'");
$db->close();
chdir($base.'/www');
$argv = ['installation/joomla.php', 'install', '--site-name=Project Home','--admin-user=Site Administrator',
    '--admin-username=workstation-admin', '--admin-password='.$private['admin'],'--admin-email=admin@workstation.invalid',
    '--db-user=site','--db-pass='.$private['db'],'--db-name=workstation','--db-host=127.0.0.1:13316',
    '--db-type=mysqli','--db-prefix=wpj_','--db-encryption=1','--db-sslca='.$base.'/keys/ca.crt','--db-sslverifyservercert=1','--no-interaction'];
$_SERVER['argv']=$argv;
$argc=$_SERVER['argc']=count($argv);
$_SERVER['SCRIPT_FILENAME']=$base.'/www/installation/joomla.php';
$_SERVER['PHP_SELF']='installation/joomla.php';
require 'installation/joomla.php';
