# Mobile, desktop, games

Contents: [Common rules](#rules-for-every-ui) · [Android](#android) · [iOS and macOS](#ios-and-macos) · [React Native](#react-native) · [Flutter](#flutter) · [Electron and Tauri](#electron-tauri-webview-apps) · [Native desktop](#native-desktop) · [Games and GPU](#games-and-realtime-graphics) · [Battery](#battery-data-size)

## Rules for every UI

- Frame budget: 16.7 ms at 60 Hz, 8.3 ms at 120 Hz. Judge by the *worst* frames (p95/p99, hitches), not average FPS.
- Test a release build on a real, slow, warm device. Simulators and debug builds mislead in both directions.
- Main thread does input and drawing only. I/O, decoding, parsing and database go elsewhere.
- Recycle list rows, decode images at display size, cache thumbnails.
- Startup: do the minimum before the first frame. Defer SDK initialization, analytics and prefetching.
- Show cached content first, then refresh.

## Android

- **Measure**: Macrobenchmark (`StartupTimingMetric`, `FrameTimingMetric`), Perfetto system trace, `adb shell am start -S -W pkg/.Activity` (without `-S` it may time a warm start), `dumpsys gfxinfo pkg`. Play Console Android vitals for real users: cold start ≥ 5 s, warm ≥ 2 s and hot ≥ 1.5 s count as excessive.
- **Cheap wins**: R8 with resource shrinking. Full mode is the default since AGP 8.0, so look for what weakens it: `-dontoptimize`, `proguard-android.txt`, `android.enableR8.fullMode=false`, broad keep rules. Then **Baseline Profiles** + Startup Profiles, newer AGP/Compose. App Startup library to remove ContentProvider initializers.
- **Compose**: read state as late as possible (lambda modifiers such as `offset { }`, `graphicsLayer { }`), `key` and `contentType` in lazy lists, `remember` expensive work. For thresholds use `computedStateOf` when the condition is cheap (Runtime 1.13+), otherwise `derivedStateOf`. Strong skipping is on by default since Kotlin 2.0.20, so do not add `@Immutable` or `ImmutableList` everywhere: on models holding collections the comparison can cost more than it saves. Check with Layout Inspector recomposition counts and compiler reports.
- **Views**: flat hierarchies, `DiffUtil`, shared `RecycledViewPool`, no allocation in `onDraw`.
- **Memory**: LeakCanary, Memory Profiler, downsampled bitmaps (Coil/Glide do it).
- `StrictMode` in debug catches main-thread I/O. ANR = main thread blocked ~5 s on input.
- **Google Play, from 15 February 2027**: exceeding its memory, bitmap or code-optimization limits may affect visibility and publishing. Apps with 10 MB+ of DEX (games 50 MB+) need at least 25% each of shrinking, optimization and obfuscation. Limits vary by RAM and app state, so read the current [requirements](https://support.google.com/googleplay/android-developer/answer/18852573). Excessive wake locks have counted since March 2026.

## iOS and macOS

- **Measure**: Instruments (Time Profiler, SwiftUI, Animation Hitches, Allocations, Leaks, App Launch), `xctrace` from the CLI, `XCTMetric` tests, MetricKit and Xcode Organizer for field data. Aim for the first frame within about 400 ms. Delays become noticeable near 100 ms. Most Apple tools only report hangs from 250 ms, so a clean report is not proof.
- **Launch**: fewer dynamic frameworks (merge or static link), no work in `+load`/static initializers, defer to after first frame.
- **SwiftUI**: small views with narrow dependencies, `@Observable` over `ObservableObject`, stable `id`s, no heavy work or formatters in `body`, `LazyVStack`/`List`. Debug with `Self._printChanges()`.
- **UIKit**: cell reuse and prefetch, `preparingThumbnail`, avoid offscreen passes (masks, shadows without `shadowPath`), opaque layers.
- Core Data/SwiftData: background contexts, batch fetch size, prefetch relationships. Actors: avoid hopping to the main actor per item.

## React Native

- Release build. Hermes and the New Architecture are the defaults, and the latter is the only runtime since 0.82, so for older apps the upgrade is a candidate fix. Find out which thread drops frames (JS or UI) with the performance monitor.
- Lists: FlashList (v2 needs no size estimates) or tuned `FlatList` (`getItemLayout`, `keyExtractor`, memoized rows, sensible `windowSize`). Never a `ScrollView` with `.map` for long lists.
- Animate on the UI thread: Reanimated worklets, or `useNativeDriver: true` (layout props too by default from 0.89, not before).
- `expo-image`/FastImage-style caching with correctly sized sources. Native stack navigation.
- Startup: lazy screens, inline requires (the React Native CLI inlines `require` but not `import`; in Expo set `inlineRequires: true`), smaller bundle, fewer native modules. Strip `console.*` in production. React rules in web.md apply too.

## Flutter

- `flutter run --profile` on a device with DevTools: UI thread (build/layout) against raster thread (GPU). Debug mode numbers are meaningless.
- UI-bound: `const` widgets, push `setState` down, `ListView.builder` with `itemExtent`/`prototypeItem`, no work in `build`, `select` on providers, `Isolate.run` for parsing.
- Raster-bound: avoid `saveLayer` (`Opacity`, `Clip.antiAliasWithSaveLayer`, shader masks), `RepaintBoundary` around independent animations, `cacheWidth` on images.
- App size: `--analyze-size`, `--split-debug-info`, deferred components.

## Electron, Tauri, webview apps

- Start: show the window on `ready-to-show`, or in complex apps, where that can fire late, at once with a matching `backgroundColor`; `require` lazily, bundle and minify main/preload, V8 snapshot or compile cache.
- Never block the main process: no sync IPC (`sendSync`), no sync fs. Use `utilityProcess` or workers for heavy work.
- Batch IPC and avoid sending large objects repeatedly. `MessagePort` for streams.
- Every BrowserWindow costs tens of MB or more. Reuse or destroy hidden ones. Throttle background timers.
- Measure all processes together (`app.getAppMetrics()`). For Tauri, profile the Rust side natively and the webview with its own inspector; engines differ per OS.
- VS Code/browser extensions: activate on specific events, not `*` or `<all_urls>`, and bundle.

## Native desktop

- WPF/WinUI/Avalonia: virtualizing panels, `Freeze()` freezables, compiled bindings, `Dispatcher` only for UI. Qt: `QAbstractItemModel` rather than item widgets, `QML Profiler`, avoid binding loops and JS in hot bindings, Loader for lazy parts. GTK: `ListView` factories.
- Repaint only the dirty region. Cache rendered text and paths.
- Windows: WPR/WPA and PIX. macOS: Instruments. Linux: `perf`, Hotspot, Sysprof.

## Games and realtime graphics

**First decide CPU-bound or GPU-bound**: first turn off vsync, frame caps and dynamic resolution. Then compare GPU, render-thread and game-thread time per frame (`stat unit`, Unity Profiler), since the largest is the limit. Without those timings, drop the render resolution sharply: if FPS rises, it is the GPU (fill or shading). If not, it is a CPU thread, or GPU vertex work.

*Tools*: Unity Profiler + Profile Analyzer + Frame Debugger, Unreal Insights and `stat unit`/`stat gpu`, Godot profiler, RenderDoc, Tracy, Nsight / Radeon GPU Profiler, Xcode Metal debugger, Spector.js for WebGL.

**CPU**
- Do less per frame: stagger AI and pathfinding, distance-based update rates, events over polling. Broad-phase spatial structures (grid, BVH) replace O(n²) checks.
- Cut draw calls: batching, instancing, atlases/texture arrays, merged static meshes, GPU-driven culling.
- No per-frame allocation. GC spikes are visible hitches, so pool bullets, particles and strings.
- Data-oriented hot systems (ECS, jobs/Burst). Fixed physics step, simpler colliders, sleeping bodies.
- Unity: cache `GetComponent`, avoid `Find*`, check that incremental GC was not turned off (default on Mono and IL2CPP, absent on CoreCLR and Web), `NonAlloc` physics APIs. Unreal: disable unneeded Tick, move hot Blueprints to C++, significance manager. Godot: typed GDScript, servers or MultiMesh for masses.

**GPU**
- Vertex: LOD, frustum and occlusion culling. Fragment: overdraw (transparency, particles), front-to-back opaque order, cheaper shaders, half precision on mobile.
- Dynamic resolution or upscaling, fewer/lower shadow cascades, half-resolution effects, baked lighting.
- Textures: GPU-compressed (BC, ASTC, KTX2) + mipmaps. Memory bandwidth is the usual mobile limit: on tile-based GPUs avoid extra render passes and clear or discard attachments.
- Hitches: precompile shaders/PSOs, stream assets asynchronously, spread uploads over frames.

**Web 3D**: check `renderer.info` (Three.js), `InstancedMesh`/`BatchedMesh`, cap pixel ratio at ~2, `dispose()` geometries/materials/textures, Draco/Meshopt + KTX2, render on demand for static scenes, no object creation inside the loop.

## Battery, data, size

Batch network and location work, use the platform's job scheduler, release wake locks, stop sensors and animations in the background, prefer push to polling, dark pixels on OLED. Measure with Power Profiler or the Macrobenchmark power metric (Android), Energy/Power tools in Xcode (iOS).

App size: app bundles or thinning, WebP/AVIF/vector assets, remove unused architectures and languages, on-demand resources.
