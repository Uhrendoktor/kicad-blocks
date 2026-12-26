# KUA native bridge

## Purpose and ownership

KiCad Blocks is moving editor-facing UI and interaction into a KUA native extension while keeping the existing Python service as the owner of block repositories, manifests, variants, profiles, typed parameters, revisions, publishing, synchronization, validation, and PCB-layout policy. KUA remains an in-process native extension ABI; it is not a Python binding and does not provide external IPC/RPC.

The bridge is a separate KiCad Blocks component between the in-process native extension and the existing Python service. It must not move product rules or persistent block state into KUA. The transport must never expose `wxWindow*`, KiCad C++ object pointers, or KUA handles as durable identifiers.

## Protocol v1

The implementation uses UTF-8 JSON Lines over a TCP socket bound only to `127.0.0.1`. Each connection is a persistent session. The Python service creates a cryptographically random bearer token and publishes a per-instance endpoint record containing:

- protocol version (`1`),
- loopback host and ephemeral port,
- bearer token,
- service instance UUID,
- Python service process ID,
- parent KiCad process ID (`host_process_id`).

By default, the Python service and native client use `~/.kicad-blocks/runtime` on all platforms. Deployments and tests may override this with the absolute `KICAD_BLOCKS_BRIDGE_DIR` environment variable. The native client scans this directory and accepts only records whose `host_process_id` matches the running KiCad process, preventing one KiCad instance from connecting to another.

The endpoint file is published atomically with user-only file permissions inside a private runtime directory. An existing endpoint path is never overwritten, so one editor instance cannot steal another instance's discovery record. Shutdown removes the endpoint only when its `instance_id` still matches the service that created it.

A native request has this shape:

```json
{
  "protocol_version": 1,
  "kind": "request",
  "token": "<endpoint token>",
  "id": "request-uuid",
  "method": "catalog.search",
  "params": {"query": "usb"},
  "context": {
    "editor_id": "extension-owned-editor-uuid",
    "editor_kind": "schematic",
    "document_id": "stable-document-identity",
    "project_path": "/path/to/project.kicad_pro"
  }
}
```

A response carries the same request ID and either a JSON result or a structured error. Events use `kind: "event"` and omit `id`; the service acknowledges accepted events. The Python service can also push asynchronous `kind: "event"` messages to connected native clients. Request and event context carries logical identity only: `editor_id` is extension-owned, while `document_id` and `project_path` identify the active design. Context is metadata, not authorization for a document mutation; each mutating handler must revalidate the target through the current official KiCad IPC context before it commits a change.

## Threading and lifecycle rules

- The listener binds to loopback only. No LAN interface or remote access is supported.
- The endpoint token is required on every native-to-Python frame and is compared in constant time.
- Request handlers execute on bridge worker threads. They must not call wxWidgets or KUA GUI APIs.
- The native extension must deliver editor work through KUA's GUI-thread queue and must not block the KiCad GUI thread on filesystem or network I/O.
- A native client maintains one persistent connection per Python service instance, correlates responses by request ID, and handles pushed service events on its worker thread before scheduling native UI updates.
- Reconnect uses the endpoint's `instance_id` and protocol version. A restarted Python service receives a new instance ID and token; stale connections and pending requests are failed, not silently replayed.
- Editor and document identity must be rechecked immediately before any mutating service operation. Window handles and document IDs are never treated as proof that an editor is still alive.
- Shutdown closes client sessions, removes only the owned endpoint file, and rejects new work. The native extension stops its reader thread and cancels pending requests before destroying native windows.

## Initial operation contract

The transport uses a small allow-listed request registry. `bridge.ping` is built in. The Blocks service now provides two read-only methods:

- `catalog.search`: case-insensitive search across block names, descriptions, pins, parameters, variants, layouts and profiles. Pagination is bounded (1–100 results per request).
- `catalog.get`: retrieve the selected block's public metadata, pins, typed parameters, variants, layouts and profiles. When an ID appears in multiple registered libraries, the caller must include the opaque `library_id`.

Catalog results intentionally omit absolute filesystem paths, implementation filenames and native handles. The catalog handler receives its allowed library roots from the service; callers cannot supply a path. Configuration, placement, publish and synchronization are not bridged until their request schemas have explicit editor/document identity, validation, cancellation and failure semantics. The server does not expose arbitrary Python method invocation, shell commands or client-supplied executable paths.

## Current implementation boundary

The Python transport and C++17 client are implemented. The client scans per-user endpoint files, filters them by KiCad host PID, authenticates the selected endpoint, performs a `bridge.ping` handshake, correlates asynchronous requests, receives service events on a worker thread, publishes native events and reconnects after service restarts. Requests already sent when a connection drops fail with `connection_lost`; they are not replayed. A standalone CMake integration test exercises a real C++ client against the Python server.

The current pilot includes the KUA native module source and a first Eeschema dockable panel. The module owns only the native panel, a search/list/details view and a `BridgeClient`; it does not own Blocks data or product workflow logic. The Python service remains authoritative for library roots, manifests and catalog metadata.

When the existing Blocks **Browse and Place Functional Blocks** or task hub action is open, the Python action process starts the local bridge and registers the read-only catalog handlers. Closing that action closes the bridge endpoint. This is intentionally a pilot lifetime: the native panel reconnects during the next Blocks action, and it does not keep a detached Python service running in the background.

## Build and install the native pilot

The native extension must be built against the exact KiCad build and wxWidgets runtime that will load it. Do not configure against an arbitrary system wxWidgets installation.

From the Blocks repository root:

```sh
cmake -S native/extension -B build/native-extension \
  -DCMAKE_BUILD_TYPE=Release \
  -DKUA_SOURCE_DIR=/path/to/kicad-unstable-api \
  -DKUA_WX_BUILD_CONFIG=/path/to/exact-kicad-wx-build.json
cmake --build build/native-extension --config Release
```

The KUA CMake helper writes the platform module to `plugin/kicad-blocks/native/extensions/`. The extension manifest is `plugin/kicad-blocks/kua-plugin.toml`. Once the bootstrap package `kicad_unstable_api` is available in the KiCad Blocks IPC Python environment, invoke **Install / Update Native Blocks UI** from Eeschema. The KUA installer asks before restarting KiCad; it must not replace the loaded KIFACE while the editor is running.

The native panel is an initial read-only browser. Search results come from `catalog.search`; selecting a result requests `catalog.get`. Placement, configuration, preview canvases, Properties integration and native Symbol Editor operations are not implemented in this panel yet. The existing Tk browser and raster preview workflows remain available as fallbacks until their native replacements pass live-editor acceptance.

The KUA installer also requires matching `_eeschema` and `_pcbnew` proxy binaries in `plugin/kicad-blocks/native/proxy/`; these are separate from the KUA extension module built above. The proxy version must match `kua-version` in `kua-plugin.toml`. An explicit proxy directory can be supplied through `KICAD_UNSTABLE_API_PROXY_DIR`. The install action checks for both proxies before scheduling the user-confirmed KiCad restart.

The C++ client and Python server round-trip, host-PID isolation, catalog metadata, tests, and source contracts are covered by the Blocks CI. The CMake production module still requires an exported wx build configuration from the actual target KiCad build and must be compiled and smoke-tested in that environment before the native installer action can be used.
