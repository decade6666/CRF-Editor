# 前端静态资源缓存与传输压缩

Parent: `12-22-code-slimming` (ownership map and session rules).

## Goal

Returning users stop re-downloading unchanged frontend files, and first loads through Nginx are about 70% smaller.

## Confirmed facts

- `serve_asset` in `backend/main.py` sends `no-cache, must-revalidate` for everything, and does not answer 304, so each reload transfers full files.
- Vite names every file in `dist/assets` with a content hash. There is no `frontend/public` directory.
- `index.html` is served by a separate route with `no-store`; it must stay that way so a new release is picked up.
- Two existing tests assert `no-cache` for `/assets/app.js`, a name without a hash.
- System backup downloads require an exact `Content-Length`; the frontend rejects the file without it. App-wide gzip would remove that header.

## Requirements

1. Approved 2026-12-28: `frontend/vite.config.js` emits `dist/asset-manifest.json`. Match only listed assets; fall back to revalidation if missing or corrupt. A successful response for a listed asset sends `Cache-Control: public, max-age=31536000, immutable`. Names without a hash keep `no-cache, must-revalidate`; 400 and 404 responses never get the long cache.
2. Path checks and security headers in `serve_asset` stay unchanged.
3. The Nginx example enables gzip for JavaScript, CSS, SVG and JSON only, with a minimum size, for proxied static assets only, never dynamic API responses, in each active or commented server block that needs it. ZIP, DOCX and database downloads are not compressed.
4. No gzip middleware in the backend.
5. Edit only `serve_asset` and its helper in `main.py`. Before starting, check that C8's diff to `main.py` does not touch them.

## Acceptance criteria

- [x] New tests cover a hashed name, a name without a hash, a missing hashed file and a rejected path. The two existing `no-cache` assertions pass unmodified.
- [x] With a real build, loading the page twice in a browser serves hashed assets from cache the second time, and `index.html` is fetched again.
- [x] `nginx -t` passed on adapted local copies (high port, HTTP/2 directive omitted on nginx 1.24). Unmodified production configuration and live gzip not tested; user acceptance covers direct Linux browser access.
- [x] Full backend suite passes.

## Handoff

- Production: whether the live Nginx already compresses is unknown; the user must apply the example there. Record the README deployment wording here for the parent.

Verification: [integrated evidence and scope](../12-22-code-slimming/implement.md).
