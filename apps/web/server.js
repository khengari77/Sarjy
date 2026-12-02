import { createServer, request as forward } from 'node:http';
// Runtime-generated adapter output is verified by the HTTP boundary test.
const handlerPath = './build/handler.js';
const { handler } = await import(handlerPath);

// The voice worker's calls (/internal/*) go straight to the API in this container, so the combined app can replace
// the separate API app (owner, 2 Dec). Every /internal route checks the worker's x-agent-secret itself, and the old
// API app exposed the same paths publicly. Everything else, including the request gate in the SvelteKit `handle`
// hook (account session), stays with the web handler.
const api = new URL(process.env.API_INTERNAL_URL || 'http://127.0.0.1:8000');

/**
 * @param {import('node:http').IncomingMessage} req
 * @param {import('node:http').ServerResponse} res
 */
function toApi(req, res) {
  const upstream = forward(
    {
      host: api.hostname,
      port: api.port || 80,
      method: req.method,
      path: req.url,
      headers: { ...req.headers, host: api.host },
    },
    (answer) => {
      res.writeHead(answer.statusCode ?? 502, answer.headers);
      answer.pipe(res);
    },
  );
  upstream.on('error', () => {
    if (!res.headersSent) res.writeHead(502, { 'content-type': 'application/json' });
    res.end('{"detail":{"code":"API_UNAVAILABLE"}}');
  });
  // The worker gave up (its own timeout): drop the API connection now rather than leave it half open.
  res.on('close', () => {
    if (!res.writableFinished) upstream.destroy();
  });
  req.pipe(upstream);
}

const server = createServer((req, res) => (req.url?.startsWith('/internal/') ? toApi(req, res) : handler(req, res)));
// The worker keeps connections open for 50 s between turns (stream_completion.KEEPALIVE_LIMITS) and the API waits 65 s
// to match (#224). Node's default 5 s would close them in every pause, so the next turn pays a new TLS handshake or
// lands on a dead socket. Same timeouts as the API.
server.keepAliveTimeout = 65_000;
server.headersTimeout = 66_000;
server.listen(Number(process.env.PORT || 3000), process.env.HOST || '0.0.0.0');
