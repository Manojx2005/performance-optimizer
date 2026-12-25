# Web frontend

Contents: [Targets](#targets) · [LCP](#loading-lcp) · [INP](#responsiveness-inp) · [CLS](#stability-cls) · [JavaScript](#javascript-payload) · [Images, fonts, CSS](#images-fonts-css) · [React and others](#react-and-other-frameworks) · [Caching](#caching-and-navigation) · [Micro](#dom-and-rendering-micro) · [Greps](#useful-greps)

## Targets

Core Web Vitals "good", at the 75th percentile of real users, mobile and desktop separately: **LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1**. Supporting: TTFB ≤ 0.8 s, FCP ≤ 1.8 s. Budget 16.7 ms per frame at 60 Hz, 8.3 ms at 120 Hz.

The Lighthouse score is a lab proxy and swings several points between runs, so take the median of 5. Optimize the metric, not the score. Field data (CrUX, `web-vitals` library) decides what is true. INP has no load-time lab value, so script an interaction.

Measure the **production build**. Dev servers skip minification and double-render in React Strict Mode.

## Loading (LCP)

Split LCP into its four parts and fix the largest:

| Part | If large |
|---|---|
| TTFB | Slow server, no CDN, redirects → backend.md, cache HTML at the edge, stream the shell early |
| Resource load delay | The browser found the hero late. Put it in the HTML as `<img fetchpriority="high">`, never as a CSS background or client-rendered, never `loading="lazy"`. `<link rel="preload">` if discovery cannot be fixed |
| Resource load duration | Too many bytes → AVIF/WebP, right `srcset`/`sizes`, CDN |
| Render delay | Blocking CSS/JS, client rendering, web font, fade-in animation on the hero |

Also: `preconnect` to at most a few critical origins; critical CSS inline when the stylesheet is large; no `@import` chains; `defer`/`module` for scripts; third parties after load or on interaction (facades for video, chat and maps); server-render or prerender content pages; 103 Early Hints if the server supports it.

## Responsiveness (INP)

Every interaction has input delay + processing + presentation.

- Break tasks over 50 ms. Update the UI first, then yield: `await (globalThis.scheduler?.yield?.() ?? new Promise(r => setTimeout(r)))`.
- Move heavy computation to a Web Worker (transfer ArrayBuffers instead of copying them) or to the server.
- Debounce typing (about 150-300 ms for network calls), throttle to `requestAnimationFrame` for scroll/drag/resize, use `{passive: true}` on touch and wheel.
- Hydration is often the culprit: ship less of it with server components, islands, partial or lazy hydration.
- Reduce DOM size. Beyond roughly 1,500 nodes, style and layout costs start to show.
- Audit tag managers and analytics. Third-party scripts are a frequent cause of long tasks.

## Stability (CLS)

`width`/`height` or `aspect-ratio` on all media, reserved space for ads, embeds and banners, skeletons matching the final size, fonts with `size-adjust` fallback metrics, animate `transform` rather than layout properties, never insert content above what the user is reading.

## JavaScript payload

1. Analyze the bundle: `source-map-explorer`, `rollup-plugin-visualizer`, `@next/bundle-analyzer`, `esbuild --metafile`. Use DevTools Coverage for unused bytes.
2. Delete: unused dependencies, duplicate versions (`npm ls <pkg>`), old polyfills and ES5 output (check `browserslist`), locale data.
3. Swap: moment → `Intl`/date-fns/dayjs; lodash → per-method imports or native; icon packs → individual icons; axios → `fetch`. Check the size impact in the actual bundle first.
4. Split by route, then by heavy component (editor, chart, map, modal) using dynamic `import()`. Prefetch on hover or when visible. Too many tiny chunks create a waterfall.
5. Fix what blocks tree-shaking: barrel files, CommonJS packages, missing `"sideEffects": false`.
6. A sensible budget is about 170 KB compressed JS on the critical path. Parse and execution cost matter more than transfer on phones.

## Images, fonts, CSS

- Images are usually the most bytes: AVIF/WebP, quality ~50-75, responsive sizes, `loading="lazy"` below the fold only, `decoding="async"`, video instead of GIF, SVGO for SVG.
- Fonts: WOFF2 only, subset, variable font if you need 3+ weights, self-host, preload one or two, `font-display: swap` or `optional`.
- CSS: drop unused rules, avoid runtime CSS-in-JS on hot paths, keep selectors simple only if style recalculation shows up in a trace.

## React and other frameworks

Order matters, because structural fixes beat memoization:

1. **Move state down** next to what uses it, or pass slow subtrees as `children` so that they do not re-render.
2. Split contexts by update frequency, or use a store with selectors (Zustand, Redux, Jotai). A context value created inline re-renders every consumer.
3. **Virtualize** lists above a few hundred rows (TanStack Virtual, react-window).
4. Use `useDeferredValue`/`startTransition` for expensive updates caused by typing.
5. React Compiler (stable 1.x) memoizes automatically. If it is enabled, do not add manual `memo`. If not, use `memo` + `useMemo` + `useCallback` on *profiled* components only, since one unstable prop defeats all of it.
6. Stable unique `key`s, never the index for lists that reorder. No component definitions inside components.
7. Fetch waterfalls: parallelize, lift fetching to the route/server, dedupe through React Query/SWR/loaders.
8. Next.js: keep `'use client'` at the leaves, prefer static/ISR/cached rendering, stream slow parts with `<Suspense>`, `next/image` and `next/font`, check that one dynamic API call did not make the whole route dynamic.

- **Vue**: `shallowRef`/`shallowReactive` for big data, `v-memo`, `v-once`, computed over methods in templates, `v-show` for frequent toggles.
- **Svelte 5**: `$state.raw` for large immutable data, keyed `{#each}`. **Angular**: OnPush/signals, zoneless, `@defer`, `track` in `@for`. **Solid**: do not destructure props, `<For>` over `.map`.
- **State selectors** that build a new array or object each call re-render every time. Memoize them.

## Caching and navigation

- Hashed assets: `Cache-Control: public, max-age=31536000, immutable`. HTML: `no-cache` (revalidate) or short `s-maxage` + `stale-while-revalidate`.
- Brotli for static assets (max level at build time), Brotli/zstd/gzip at a moderate level for dynamic text. Confirm it is really on: `curl -sI -H 'Accept-Encoding: br' URL | grep -i content-encoding`.
- HTTP/2 or HTTP/3 on. Do not shard domains.
- Keep pages eligible for the back/forward cache: no `unload` handlers, avoid `Cache-Control: no-store` unless content is sensitive. This makes "back" instant for free.
- Speculation Rules (`prefetch`/`prerender`, moderate eagerness) for likely next pages. Exclude URLs with side effects such as logout or add-to-cart.
- Service worker for repeat visits and offline. A bad one is hard to remove, so version it and plan the kill switch.

## DOM and rendering micro

- **Layout thrashing**: a read (`offsetHeight`, `getBoundingClientRect`) after a write forces synchronous layout. Batch reads, then writes.
- Animate only `transform` and `opacity`. `will-change` briefly and sparingly, as each layer costs memory.
- `content-visibility: auto` with `contain-intrinsic-size` for long off-screen sections, but measure it: code that reads sizes of those elements forces them to render, which can make it slower; `contain: layout paint` on isolated widgets.
- `IntersectionObserver`/`ResizeObserver` rather than scroll/resize handlers. Event delegation for thousands of rows.
- Build off-DOM (`DocumentFragment`) and insert once. `textContent` over `innerHTML` for text (also safer).
- Canvas: draw static layers once, batch by state, avoid `shadowBlur`, use integer coordinates, `OffscreenCanvas` in a worker.
- Large `backdrop-filter`, `filter: blur` and box-shadow areas are expensive to paint on phones.
- Remove listeners, observers, intervals and object URLs on unmount. Use `AbortController` for stale requests.

## Useful greps

`loading="lazy"` on a hero · `await` inside `for`/`forEach`/`map` · `useEffect` chains that fetch · `import _ from 'lodash'` · `import * as` · `JSON.parse(JSON.stringify(` · `value={{` on a Provider · `.filter(...).map(...)` on large arrays in render · `addEventListener` without removal · `<script src="https://` without `defer`/`async`
