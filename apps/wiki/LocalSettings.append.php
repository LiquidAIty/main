
# PROJECT_WIKI_CANVAS_POLICY
# Project Wiki integration: keep MediaWiki as the page and revision authority.
$wgScriptPath = '/wiki';
$wgArticlePath = '/wiki/index.php/$1';
$wgUsePathInfo = true;
$wgServer = getenv( 'MEDIAWIKI_SERVER' ) ?: 'http://127.0.0.1:8081';
$wgEnableAPI = true;
$wgEnableWriteAPI = true;
$wgEnableBotPasswords = true;
$wgEnableEmail = false;
$wgEnableUploads = true;
$wgFileExtensions = array_values( array_unique( array_merge( $wgFileExtensions, [ 'png', 'jpg', 'jpeg', 'gif', 'webp', 'pdf' ] ) ) );
$wgUploadDirectory = '/var/www/wiki-state/images';
$wgUploadPath = '/wiki/images';
$wgDefaultSkin = 'vector-2022';
$wgEditPageFrameOptions = 'SAMEORIGIN';
$wgCookieSameSite = 'Lax';
$wgRawHtml = false;
$wgGroupPermissions['*']['read'] = false;
$wgGroupPermissions['*']['edit'] = false;
$wgGroupPermissions['*']['createaccount'] = false;
$wgUrlProtocols[] = 'liquidaity-entity:';

wfLoadExtension( 'VisualEditor' );
