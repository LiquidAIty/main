<?php
defined('_JEXEC') or die;

// The server binds each connection to a specific Joomla user. The module receives only its alias.
$user = $app->getIdentity();
if ($user->guest || !$user->id || $app->getDocument()->getType() !== 'html') {
    return;
}
$app->allowCache(false);
$app->setHeader('Cache-Control', 'private, no-store', true);
$alias = trim((string) $params->get('connection', ''));
if (!preg_match('/^[a-z][a-z0-9_-]{0,47}$/D', $alias)) {
    return;
}
// An optional administrator diagnostic. These fixed probes carry no cookies or credentials.
if ($alias === 'local-status') {
    if (!$user->authorise('core.admin')) return;
    $checks = [
        'Application API' => ['4000/api/health', 'status', 'ok'],
        'Python rails' => ['8003/health', 'status', 'ok'],
        'MCP catalogue' => ['8765/health/ready', 'ok', true],
    ];
    echo '<dl>';
    foreach ($checks as $name => [$path, $field, $expected]) {
        $handle = curl_init('http://host.docker.internal:' . $path);
        curl_setopt_array($handle, [CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT_MS => 1500,
            CURLOPT_FOLLOWLOCATION => false, CURLOPT_MAXFILESIZE => 65536, CURLOPT_PROXY => '']);
        $answer = json_decode(curl_exec($handle) ?: '{}', true);
        $ok = curl_getinfo($handle, CURLINFO_HTTP_CODE) === 200 && ($answer[$field] ?? null) === $expected;
        echo '<dt>' . $name . '</dt><dd>' . ($ok ? 'Ready' : 'Unavailable') . '</dd>';
    }
    echo '</dl>';
    return;
}
$file = dirname(JPATH_ROOT) . '/project-connections.json';
if (!is_file($file) || !is_readable($file) || is_link($file) || filesize($file) > 1048576) {
    return;
}
$binding = json_decode(file_get_contents($file), true, 8)[(int) $user->id][$alias] ?? null;
if (!is_array($binding)) {
    return;
}

try {
    $read = static function (array $binding): array {
        $kind = $binding['type'] ?? '';
        $url = $binding['url'] ?? '';
        $token = $binding['token'] ?? '';
        $parts = parse_url($url);
        if (!in_array($kind, ['simulation', 'models', 'api', 'mcp'], true) ||
            !filter_var($url, FILTER_VALIDATE_URL) || ($parts['scheme'] ?? '') !== 'https' ||
            isset($parts['user']) || isset($parts['pass']) || isset($parts['fragment']) ||
            !is_string($token) || preg_match('/[\x00-\x20\x7f]/', $token)) {
            throw new RuntimeException();
        }
        $session = '';
        $version = '2025-11-25';
        $request = static function (?array $rpc = null) use ($url, $token, &$session, &$version): array {
            $headers = ['Accept: application/json'];
            if ($token !== '') $headers[] = 'Authorization: Bearer ' . $token;
            $curl = curl_init($url);
            if ($rpc !== null) {
                $headers = array_merge(['Accept: application/json, text/event-stream', 'Content-Type: application/json'],
                    array_slice($headers, 1));
                if ($rpc['method'] !== 'initialize') $headers[] = 'MCP-Protocol-Version: ' . $version;
                if ($session !== '') $headers[] = 'Mcp-Session-Id: ' . $session;
                curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode(['jsonrpc' => '2.0'] + $rpc, JSON_THROW_ON_ERROR));
            }
            $body = '';
            curl_setopt_array($curl, [
                CURLOPT_HTTPHEADER => $headers, CURLOPT_PROTOCOLS => CURLPROTO_HTTPS, CURLOPT_FOLLOWLOCATION => false,
                CURLOPT_CONNECTTIMEOUT_MS => 1500, CURLOPT_TIMEOUT_MS => 4000,
                CURLOPT_HEADERFUNCTION => static function ($handle, $line) use (&$session) {
                    if (preg_match('/^Mcp-Session-Id:\s*([!-~]{1,512})\s*$/iD', $line, $m)) $session = $m[1];
                    return strlen($line);
                },
                CURLOPT_WRITEFUNCTION => static function ($handle, $chunk) use (&$body) {
                    if (strlen($body) + strlen($chunk) > 524288) return 0;
                    $body .= $chunk;
                    return strlen($chunk);
                },
            ]);
            if (!curl_exec($curl)) throw new RuntimeException();
            $status = curl_getinfo($curl, CURLINFO_HTTP_CODE);
            if ($rpc !== null && !isset($rpc['id']) && $status === 202) return [];
            if ($rpc !== null && !isset($rpc['id'])) throw new RuntimeException();
            if ($status !== 200) throw new RuntimeException();
            $type = strtolower(explode(';', (string) curl_getinfo($curl, CURLINFO_CONTENT_TYPE))[0]);
            if ($type === 'text/event-stream' && $rpc !== null) {
                foreach (preg_split('/\r?\n\r?\n/', $body) as $event) {
                    preg_match_all('/^data: ?(.*)$/m', $event, $matches);
                    $data = json_decode(implode("\n", $matches[1]), true, 32);
                    if (isset($data['id']) && $data['id'] === $rpc['id']) break;
                }
            } else {
                $data = json_decode($body, true, 32, JSON_THROW_ON_ERROR);
            }
            if (!is_array($data)) throw new RuntimeException();
            if ($rpc === null) return $data;
            if (($data['id'] ?? null) !== $rpc['id'] || !is_array($data['result'] ?? null)) throw new RuntimeException();
            return $data['result'];
        };
        if ($kind === 'mcp') {
            $hello = $request(['method' => 'initialize', 'id' => 1, 'params' => [
                'protocolVersion' => $version, 'capabilities' => (object) [],
                'clientInfo' => ['name' => 'project-connection', 'version' => '1.0.0'],
            ]]);
            $version = $hello['protocolVersion'] ?? '';
            if (!in_array($version, ['2025-11-25', '2025-06-18', '2025-03-26'], true) ||
                !isset($hello['capabilities']['tools'])) throw new RuntimeException();
            $request(['method' => 'notifications/initialized']);
            $list = $request(['method' => 'tools/list', 'id' => 2]);
            if (!is_array($list['tools'] ?? null)) throw new RuntimeException();
            return array_column($list['tools'], 'name');
        }
        $data = $request();
        if ($kind === 'models') {
            if (!is_array($data['data'] ?? null)) throw new RuntimeException();
            return array_column($data['data'], 'id');
        }
        // Only explicit scalar result fields may leave this server.
        $values = [];
        foreach (array_slice($binding['fields'] ?? [], 0, 16) as $key) {
            if (is_string($key) && is_scalar($data[$key] ?? null)) {
                $values[] = $key . ' · ' . json_encode($data[$key], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
            }
        }
        if (!$values) throw new RuntimeException();
        return $values;
    };
    $items = array_slice($read($binding), 0, 50);
    echo '<ul>';
    foreach ($items as $item) {
        if (is_string($item)) echo '<li>' . htmlspecialchars(substr($item, 0, 256), ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8') . '</li>';
    }
    echo '</ul>';
} catch (Throwable) {
    echo '<p role="status">Connection unavailable.</p>';
}
