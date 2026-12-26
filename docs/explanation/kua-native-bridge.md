# KUA native bridge

## Purpose and ownership

KiCad Blocks is moving editor-facing UI and interaction into a KUA native extension while keeping the existing Python service as the owner of block repositories, manifests, variants, profiles, typed parameters, revisions, publishing, synchronization, validation, and PCB-layout policy. KUA remains an in-process native extension ABI; it is not a Python binding and does not provide external IPC/RPC.

The bridge is a separate KiCad Blocks component between the in-process native extension and the existing Python service. It must not move product rules or persistent block state into KUA. The transport must never expose `wxWindow*`, KiCad C++ object pointers, or KUA handles as durable identifiers.

## Protocol v1

The first implementation uses UTF-8 JSON Lines over a TCP socket bound only to `127.0.0.1`. Each connection is a persistent session. The Python service creates a cryptographically random bearer token and can publish a per-instance endpoint record containing:

- protocol version (`1`),
- loopback host and ephemeral port,
- bearer token,
- service instance UUID,
- service process ID.

The endpoint file is published atomically, with user-only POSIX file permissions. An existing endpoint path is never overwritten, so one editor instance cannot steal another instance's discovery record. Shutdown removes the endpoint only when its `instance_id` still matches the service that created it. The caller supplies a unique endpoint path; the KUA discovery adapter must select the endpoint for the active KiCad/project instance rather than assuming one global server. Existing parent-directory permissions are not changed by starting the bridge.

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

The transport intentionally starts with a small allow-listed request registry. `bridge.ping` is built in. Subsequent read-only browser methods will include `catalog.search` and `catalog.get`; configuration, placement, publish, and synchronization are not bridged until their request schemas have explicit editor/document identity, validation, cancellation, and failure semantics. The server does not expose arbitrary Python method invocation, shell commands, or filesystem paths supplied as executable operations.

## Current implementation boundary

The Python transport, framing, authentication, context validation, request/event routing, asynchronous service-event delivery, and endpoint lifecycle are implemented and covered by unit tests. The browser does not yet start the bridge, the KUA C++/C client is not yet implemented, and no UI is migrated in this first slice. The next slice is the native KUA browser shell plus endpoint discovery and a read-only `catalog.search`/`catalog.get` adapter. Existing Tk and raster preview paths remain in place until the corresponding native replacement passes live-editor acceptance.
