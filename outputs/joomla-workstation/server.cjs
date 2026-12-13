// Entity: Projects
// Relationship: Runs the independent Joomla site over loopback HTTPS through PHP CGI and serves public static assets.
const fs = require('node:fs');
const path = require('node:path');
const https = require('node:https');
const { spawn } = require('node:child_process');
const local = path.join(__dirname,'.local');
const root = path.join(local,'www');
const origin = 'https://127.0.0.1:8443';
const types = {js:'text/javascript',mjs:'text/javascript',css:'text/css',svg:'image/svg+xml',png:'image/png',jpg:'image/jpeg',jpeg:'image/jpeg',ico:'image/x-icon',gif:'image/gif',webp:'image/webp',avif:'image/avif',woff2:'font/woff2',woff:'font/woff',ttf:'font/ttf',otf:'font/otf',glb:'model/gltf-binary',mp4:'video/mp4',webm:'video/webm',webmanifest:'application/manifest+json'};
const options = {key:fs.readFileSync(path.join(local,'keys/site.key')), cert:fs.readFileSync(path.join(local,'keys/site.crt')), minVersion:'TLSv1.2'};
function fail(res,code) { if (!res.headersSent) res.writeHead(code,{'Content-Type':'text/plain'});res.end(https.STATUS_CODES?.[code] || 'Request unavailable'); }
function run(req,res) {
  if (!['127.0.0.1:8443','localhost:8443'].includes(req.headers.host)) return fail(res,403);
  if (!['GET','POST','HEAD'].includes(req.method)) return fail(res,405);
  if (req.method==='POST' && req.headers.origin && req.headers.origin!=='https://'+req.headers.host) return fail(res,403);
  if (!req.url.startsWith('/') || req.url.startsWith('//') || req.url.length>8192) return fail(res,400);
  const url=new URL(req.url,origin);
  const route=decodeURIComponent(url.pathname);
  if (/[\\:\x00-\x1f]/.test(route) || route.split('/').some(p=>p.startsWith('.')||/[. ]$/.test(p))) return fail(res,400);
  res.setHeader('X-Content-Type-Options','nosniff');
  res.setHeader('Referrer-Policy','same-origin');
  res.setHeader('X-Frame-Options','SAMEORIGIN');
  if (route==='/administrator') { res.writeHead(302,{Location:'/administrator/'+url.search});return res.end(); }
  const main = route==='/' || route==='/administrator/' ? route+'index.php' : route;
  const script = main.match(/^\/(?:(?:administrator|api)\/)?index\.php(?=\/|$)/)?.[0];
  if(!script) {
    if (req.method==='POST' || !/^\/(?:media|images|templates|administrator\/templates|plugins|modules|components|cache)\//.test(route)) return fail(res,404);
    const mime=types[path.extname(route).slice(1).toLowerCase()];
    if(typeof mime!=='string')return fail(res,404);
    const target=fs.realpathSync(path.join(root,route));
    if(!target.startsWith(root+path.sep) || !fs.statSync(target).isFile())return fail(res,404);
    res.writeHead(200,{'Content-Type':mime,'Cache-Control':'private, max-age=60'});
    if(req.method==='HEAD')return res.end();
    return fs.createReadStream(target).on('error',()=>res.destroy()).pipe(res);
  }
  const size=Number(req.headers['content-length']||0);
  if(!Number.isSafeInteger(size)||size<0||size>44*1024*1024||req.headers['transfer-encoding'])return fail(res,413);
  if(req.method==='POST' && /^(?:%2d|-)/i.test(url.search.slice(1)))return fail(res,400);
  const env={SystemRoot:process.env.SystemRoot, PATH:path.join(local,'php')+';'+process.env.SystemRoot+'\\System32',
    TEMP:path.join(local,'tmp'), TMP:path.join(local,'tmp'), REDIRECT_STATUS:'200', SERVER_PROTOCOL:'HTTP/1.1',
    GATEWAY_INTERFACE:'CGI/1.1',SERVER_SOFTWARE:'Node',HTTPS:'on',SERVER_PORT:'8443',SERVER_NAME:req.headers.host.split(':')[0],
    REMOTE_ADDR:'127.0.0.1',SERVER_ADDR:'127.0.0.1',HTTP_HOST:req.headers.host,
    REQUEST_URI:req.url,QUERY_STRING:url.search.slice(1),DOCUMENT_ROOT:root,SCRIPT_NAME:script,
    SCRIPT_FILENAME:path.join(root,script),PATH_INFO:main.slice(script.length),REQUEST_METHOD:req.method,
    CONTENT_TYPE:req.headers['content-type']||'',CONTENT_LENGTH:String(size)};
  for (const h of ['cookie','user-agent','accept','accept-language','referer','origin','authorization','x-requested-with','x-joomla-token','x-csrf-token','x-publication-signature']) {
    if(req.headers[h]) env['HTTP_'+h.toUpperCase().replaceAll('-','_')]=req.headers[h];
  }
  const publicPaths=[root, path.join(local,'tmp'),path.join(local,'keys/ca.crt'),path.join(local,'keys/publisher.pub')];
  const php=spawn(path.join(local,'php/php-cgi.exe'),['-d','open_basedir="'+publicPaths.join(path.delimiter)+'"',
    '-d','max_execution_time=300',
    '-d','disable_functions=exec,shell_exec,system,passthru,popen,proc_open,pcntl_exec,dl'],
    {cwd:path.dirname(env.SCRIPT_FILENAME),env,windowsHide:true,timeout:310000});
  php.stdin.on('error',()=>{});req.pipe(php.stdin);
  php.stderr.on('data',()=>{});
  php.on('error',()=>fail(res,502));
  let buf=Buffer.alloc(0);
  php.stdout.on('data',chunk=>{
    if(res.headersSent){if(!res.write(chunk))php.stdout.pause();return;}
    buf=Buffer.concat([buf,chunk]);
    const split=buf.indexOf('\r\n\r\n');
    if(split<0){if(buf.length>65536){php.kill();fail(res,502);}return;}
    let status=200;
    try {
      for(const line of buf.subarray(0,split).toString('latin1').split('\r\n')){
        const i=line.indexOf(':');if (i<1)continue;
        const key=line.slice(0,i).toLowerCase(), value=line.slice(i+1).trim();
        if(key==='status')status=parseInt(value,10);
        else if(!['connection','transfer-encoding','x-powered-by','content-length'].includes(key))res.appendHeader(key,value);
      }
      res.writeHead(status);res.write(buf.subarray(split+4));buf=null;
    } catch {php.kill();fail(res,502);}
  });
  res.on('drain',()=>php.stdout.resume());
  res.on('close',()=>{if (!res.writableEnded)php.kill();});
  php.on('close',()=>{if(!res.headersSent)return fail(res,502);res.end();});
}
const server=https.createServer(options,(req,res)=>{try{run(req,res);}catch{fail(res,404);}});
server.maxConnections=32;
server.listen(8443,'127.0.0.1',()=>console.log(origin));
