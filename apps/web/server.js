import { createServer, request as forward } from 'node:http';
// Runtime-generated adapter output is verified by the HTTP boundary test.
const handlerPath = './build/handler.js';
const { handler } = await import(handlerPath);

// The voice worker's calls (/internal/*) go straight to the API in this container, so the combined app can replace
// the separate API app (owner, 2 Dec). Every /internal route checks the worker's x-agent-secret itself, and the old
// API app exposed the same paths publicly. Everything else, including the request gate in the SvelteKit `handle`
// hook (account session), stays with the web handler.
const api = new URL(process.env.API_INTERNAL_URL || 'http://127.0.0.1:8000');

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
  req.pipe(upstream);
}

createServer((req, res) => (req.url?.startsWith('/internal/') ? toApi(req, res) : handler(req, res))).listen(
  Number(process.env.PORT || 3000),
  process.env.HOST || '0.0.0.0',
);
