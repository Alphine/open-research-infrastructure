<?php
declare(strict_types=1);

/*
 * ORI web demo endpoint: runs the real ORI CLI on text the visitor pasted, in a throwaway folder.
 *
 *   POST /ori/api/check.php   Content-Type: application/json
 *   {"mode": "validate" | "simulate",
 *    "files": {"submission": "...", "contract": "...", "reference": "...", "sample": "...", "board": "..."},
 *    "score": "0.81", "direction": "higher" | "lower"}
 *
 * Response: {"ok": true, "exit": 0|2|3, "result": <ORI --json document or null>, "error": <stderr or null>,
 *            "command": "ori ... --json"}
 *
 * Safety: fixed argument list (no shell), only files written here, `--contract` only (never a manifest
 * that could name paths), size limits, a wall-clock and CPU limit, a memory cap, at most MAX_PARALLEL
 * runs at once, and the folder is deleted afterwards. ORI itself makes no network requests.
 */

// ORI_DEMO_PYTHON overrides the interpreter for local testing; ORI_DEMO_DEV=1 drops timeout/prlimit (not on Windows).
define('ORI_PYTHON', getenv('ORI_DEMO_PYTHON') ?: '/var/lib/basyid-data/ori/venv/bin/python');
define('DEV', getenv('ORI_DEMO_DEV') === '1');
const MAX_BODY = 3 * 1024 * 1024;           // whole request
const MAX_FILE = 2 * 1024 * 1024;           // one CSV
const MAX_CONTRACT = 64 * 1024;             // contract YAML
const TIME_LIMIT_S = 15;
const MEMORY_LIMIT = 768 * 1024 * 1024;     // address space for the Python process
const MAX_PARALLEL = 2;

function reply(int $code, array $body): never
{
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    echo json_encode($body, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

function fail(int $code, string $error): never
{
    reply($code, ['ok' => false, 'error' => $error]);
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    fail(405, 'method_not_allowed');
}
if (stripos($_SERVER['CONTENT_TYPE'] ?? '', 'application/json') !== 0) {
    fail(415, 'json_required');
}
$origin = $_SERVER['HTTP_ORIGIN'] ?? '';
if ($origin !== '' && $origin !== 'https://basyid.dev' && !preg_match('#^http://(localhost|127\.0\.0\.1)(:\d+)?$#', $origin)) {
    fail(403, 'origin');
}
$raw = file_get_contents('php://input', false, null, 0, MAX_BODY + 1);
if ($raw === false || strlen($raw) > MAX_BODY) {
    fail(413, 'too_large');
}
$in = json_decode($raw, true);
if (!is_array($in)) {
    fail(400, 'bad_json');
}

$mode = $in['mode'] ?? '';
$files = is_array($in['files'] ?? null) ? $in['files'] : [];
$text = static function (string $key, int $max, bool $required) use ($files): ?string {
    $v = $files[$key] ?? null;
    if ($v === null || $v === '') {
        if ($required) {
            fail(422, 'missing_' . $key);
        }
        return null;
    }
    if (!is_string($v) || !mb_check_encoding($v, 'UTF-8')) {
        fail(422, 'invalid_' . $key);
    }
    if (strlen($v) > $max) {
        fail(413, 'too_large_' . $key);
    }
    return $v;
};

$put = [];                                   // file name in the temp folder => content
$args = [];
if ($mode === 'validate') {
    $put['submission.csv'] = $text('submission', MAX_FILE, true);
    $put['contract.yaml'] = $text('contract', MAX_CONTRACT, true);
    $args = ['submission', 'validate', '--file', 'submission.csv', '--contract', 'contract.yaml'];
    $ref = $text('reference', MAX_FILE, false);
    if ($ref !== null) {
        $put['reference.csv'] = $ref;
        array_push($args, '--reference', 'reference.csv');
    }
} elseif ($mode === 'simulate') {
    $put['submission.csv'] = $text('submission', MAX_FILE, true);
    $put['contract.yaml'] = $text('contract', MAX_CONTRACT, true);
    $put['sample.csv'] = $text('sample', MAX_FILE, true);
    $args = ['kaggle', 'simulate', '--file', 'submission.csv', '--sample', 'sample.csv', '--contract', 'contract.yaml'];
    $board = $text('board', MAX_FILE, false);
    $score = trim((string)($in['score'] ?? ''));
    if ($board !== null || $score !== '') {
        if ($board === null) {
            fail(422, 'missing_board');
        }
        if (!preg_match('/^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/', $score) || strlen($score) > 40) {
            fail(422, 'invalid_score');
        }
        $direction = ($in['direction'] ?? 'higher') === 'lower' ? 'lower' : 'higher';
        $put['board.csv'] = $board;
        array_push($args, '--board', 'board.csv', '--score', $score, '--direction', $direction);
    }
} else {
    fail(422, 'invalid_mode');
}
if (array_sum(array_map('strlen', $put)) > MAX_BODY) {
    fail(413, 'too_large');
}
// venv/bin/python is a symlink to the system interpreter, outside open_basedir: check the venv marker instead
if (!DEV && !is_file(dirname(ORI_PYTHON, 2) . '/pyvenv.cfg')) {
    fail(503, 'not_installed');
}

// at most MAX_PARALLEL runs at the same time (non-blocking slots)
$slot = null;
for ($i = 0; $i < MAX_PARALLEL && $slot === null; $i++) {
    $fh = fopen(sys_get_temp_dir() . "/ori-demo-slot-$i.lock", 'c');
    if ($fh && flock($fh, LOCK_EX | LOCK_NB)) {
        $slot = $fh;
    } elseif ($fh) {
        fclose($fh);
    }
}
if ($slot === null) {
    fail(429, 'busy');
}

$dir = sys_get_temp_dir() . '/ori-demo-' . bin2hex(random_bytes(8));
if (!mkdir($dir, 0700)) {
    fail(500, 'server');
}
$cleanup = static function () use ($dir): void {
    foreach (glob($dir . '/{,.}*', GLOB_BRACE) ?: [] as $f) {
        if (is_file($f)) {
            @unlink($f);
        }
    }
    @rmdir($dir);
};
foreach ($put as $name => $content) {
    file_put_contents("$dir/$name", $content);
}

$cmd = [ORI_PYTHON, '-I', '-m', 'ori', ...$args, '--json'];
if (!DEV) {
    $cmd = ['/usr/bin/timeout', '-s', 'KILL', (string)TIME_LIMIT_S,
        '/usr/bin/prlimit', '--as=' . MEMORY_LIMIT, '--cpu=' . TIME_LIMIT_S, '--nproc=64', '--', ...$cmd];
}
$env = DEV ? null : ['PATH' => '/usr/bin:/bin', 'LANG' => 'C.UTF-8', 'HOME' => $dir, 'PYTHONDONTWRITEBYTECODE' => '1'];
$proc = proc_open($cmd, [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes, $dir, $env);
fclose($pipes[0]);
if (!is_resource($proc)) {
    $cleanup();
    fail(500, 'server');
}
$out = stream_get_contents($pipes[1], 4 * 1024 * 1024);
$err = stream_get_contents($pipes[2], 64 * 1024);
fclose($pipes[1]);
fclose($pipes[2]);
$exit = proc_close($proc);
$cleanup();
flock($slot, LOCK_UN);
fclose($slot);

if ($exit === 137 || $exit === 124) {
    fail(422, 'timeout');
}
$doc = json_decode((string)$out, true);
$err = trim(str_replace($dir . '/', '', (string)$err));
reply(200, [
    'ok' => true,
    'exit' => $exit,
    'result' => is_array($doc) ? $doc : null,
    'error' => $err !== '' ? mb_substr($err, 0, 2000) : null,
    'command' => 'ori ' . implode(' ', $args) . ' --json',
]);
