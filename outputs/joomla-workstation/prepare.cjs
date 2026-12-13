// Entity: Projects
// Relationship: Creates isolated local certificate, PHP, and database configuration for the Joomla workstation.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { execFileSync } = require('node:child_process');
const base = path.join(__dirname, '.local').replaceAll('\\', '/');
process.chdir(base);
for (const dir of ['keys','tmp','logs','artifacts']) fs.mkdirSync(dir,{recursive:true});
function once(file,make){ if(!fs.existsSync(file)) fs.writeFileSync(file,make(),{flag:'wx',mode:0o600}); }
function key(){return crypto.randomBytes(32).toString('hex');}
const openssl = process.env.OPENSSL_EXE || 'C:/Program Files/Git/usr/bin/openssl.exe';
function ssl(...args){execFileSync(openssl,args,{stdio:['ignore','ignore','pipe'],windowsHide:true});}
if(!fs.existsSync('keys/ca.crt')) ssl('req','-x509','-newkey','rsa:3072','-nodes','-keyout','keys/ca.key','-out','keys/ca.crt','-days','730','-subj','/CN=Workstation local development CA','-addext','basicConstraints=critical,CA:TRUE','-addext','keyUsage=critical,keyCertSign,cRLSign');
for (const id of ['site','database','bridge','editor']) {
  if(fs.existsSync('keys/'+id+'.crt')) continue;
  const file='keys/'+id;
  fs.writeFileSync(file+'.ext','basicConstraints=critical,CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage='+(id==='editor'?'clientAuth':'serverAuth')+'\nsubjectAltName=IP:127.0.0.1,DNS:localhost\n');
  ssl('req','-newkey','rsa:2048','-nodes','-keyout',file+'.key','-out',file+'.csr','-subj','/CN='+id);
  ssl('x509','-req','-in',file+'.csr','-CA','keys/ca.crt','-CAkey','keys/ca.key','-CAcreateserial','-out',file+'.crt','-days','365','-extfile',file+'.ext');
}
if (!fs.existsSync('keys/accounts.dpapi')) {
  once('keys/local.json',()=>JSON.stringify({root:key().slice(0,28),db:key(),admin:key().slice(0,24)+'!Az8',editor:key().slice(0,24)+'!Az8'}));
}
once('keys/innodb.keys',()=> '1;'+key()+'\n2;'+key()+'\n');
once('keys/seal.key',key);
fs.writeFileSync('php/php.ini', [
 'extension_dir="'+base+'/php/ext"','date.timezone=America/New_York','memory_limit=512M','max_execution_time=120',
 'max_input_vars=5000','upload_max_filesize=40M','post_max_size=44M','display_errors=Off','log_errors=On',
 'error_log="'+base+'/logs/php.log"','upload_tmp_dir="'+base+'/tmp"','session.save_path="'+base+'/tmp"',
 'expose_php=Off','allow_url_include=Off','cgi.fix_pathinfo=0','session.cookie_secure=1','session.cookie_httponly=1','session.cookie_samesite=Lax',
 ...['openssl','curl','fileinfo','gd','intl','mbstring','mysqli','pdo_mysql','sodium','zip'].map(n=>'extension='+n)
].join('\n'));
fs.writeFileSync('db.ini',[
 '[mariadbd]','basedir='+base+'/maria','datadir='+base+'/data','bind-address=127.0.0.1','port=13316',
 'skip-name-resolve','skip-log-bin','local-infile=0','secure-file-priv=NULL','require-secure-transport=ON',
 'ssl-ca='+base+'/keys/ca.crt','ssl-cert='+base+'/keys/database.crt','ssl-key='+base+'/keys/database.key',
 'plugin-dir='+base+'/maria/lib/plugin','plugin-load-add=file_key_management','file-key-management-filename='+base+'/keys/innodb.keys',
 'innodb-encrypt-tables=FORCE','innodb-encrypt-log=ON','encrypt-tmp-files=ON','encrypt-tmp-disk-tables=ON','aria-encrypt-tables=ON',
 'innodb-buffer-pool-size=96M','performance-schema=OFF','innodb-file-per-table=ON','character-set-server=utf8mb4',
 'max-connections=32','log-error='+base+'/logs/database.log','pid-file='+base+'/db.pid'
].join('\n'));
console.log('Prepared private configuration in the copy.');
