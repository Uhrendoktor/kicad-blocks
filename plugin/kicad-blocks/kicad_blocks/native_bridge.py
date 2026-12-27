"""Local bridge between a KUA native extension and the KiCad Blocks Python service.

The transport is deliberately independent of KiCad and wxWidgets so its framing,
authentication, request routing, and lifecycle can be tested without an editor.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import socket
import socketserver
import stat
import tempfile
import threading
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

PROTOCOL_VERSION = 1
DEFAULT_MAX_FRAME_BYTES = 1_048_576
_SUPPORTED_EDITOR_KINDS = {"schematic", "pcb", "symbol-editor", "unknown"}


class BridgeError(RuntimeError):
    """Raised when the native bridge cannot start or its protocol is invalid."""


class BridgeRequestError(Exception):
    """An expected, safe-to-report request failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def default_bridge_directory() -> Path:
    """Return the shared discovery directory used by Python and native clients.

    KICAD_BLOCKS_BRIDGE_DIR is an explicit test/deployment override. The
    default is deliberately identical on all platforms and lives below the
    current user's home directory.
    """
    override = os.environ.get("KICAD_BLOCKS_BRIDGE_DIR")
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute():
            raise BridgeError("KICAD_BLOCKS_BRIDGE_DIR must be an absolute path")
        return path
    return Path.home() / ".kicad-blocks" / "runtime"


def _prepare_private_runtime_directory(path: Path) -> None:
    """Create a private discovery directory without following directory symlinks.

    This is the shared endpoint-discovery boundary: the native process scans the
    directory, so untrusted or group/world-writable locations are rejected.
    """
    if path.is_symlink():
        raise BridgeError(f"refusing to use a symlinked bridge directory: {path}")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.is_dir():
        raise BridgeError(f"bridge discovery path is not a directory: {path}")
    # This directory is owned by KiCad Blocks. Use only the portable
    # filesystem capability; do not branch on desktop OS identifiers.
    chmod = getattr(os, "chmod", None)
    if callable(chmod):
        chmod(path, stat.S_IRWXU)
    fchmod = getattr(os, "fchmod", None)
    if callable(fchmod) and path.stat().st_mode & 0o077:
        raise BridgeError(f"bridge directory permissions are not private: {path}")


@dataclass(frozen=True, slots=True)
class BridgeContext:
    """Stable logical editor/document identity; never a native pointer or KUA handle."""

    editor_id: str | None = None
    editor_kind: str | None = None
    document_id: str | None = None
    project_path: str | None = None

    @classmethod
    def from_payload(cls, payload: object) -> BridgeContext:
        """Validate and copy bounded logical identity fields from a wire object."""
        if payload is None:
            return cls()
        if not isinstance(payload, dict):
            raise BridgeRequestError("invalid_context", "context must be a JSON object")

        values: dict[str, str | None] = {}
        limits = {"editor_id": 128, "editor_kind": 32, "document_id": 256, "project_path": 4096}
        for field_name, limit in limits.items():
            value = payload.get(field_name)
            if value is not None and (not isinstance(value, str) or not value or len(value) > limit):
                raise BridgeRequestError(
                    "invalid_context",
                    f"context.{field_name} must be a non-empty string of at most {limit} characters",
                )
            values[field_name] = value

        if values["editor_kind"] is not None and values["editor_kind"] not in _SUPPORTED_EDITOR_KINDS:
            raise BridgeRequestError("invalid_context", "context.editor_kind is not a supported editor kind")
        return cls(**values)

    def to_payload(self) -> dict[str, str]:
        return {
            key: value
            for key, value in (
                ("editor_id", self.editor_id),
                ("editor_kind", self.editor_kind),
                ("document_id", self.document_id),
                ("project_path", self.project_path),
            )
            if value is not None
        }


@dataclass(frozen=True, slots=True)
class BridgeEndpoint:
    """Connection details written to a private per-instance endpoint file."""

    host: str
    port: int
    token: str = field(repr=False)
    instance_id: str
    process_id: int
    host_process_id: int
    protocol_version: int = PROTOCOL_VERSION

    def to_payload(self) -> dict[str, Any]:
        return {
            "protocol_version": self.protocol_version,
            "host": self.host,
            "port": self.port,
            "token": self.token,
            "instance_id": self.instance_id,
            "process_id": self.process_id,
            "host_process_id": self.host_process_id,
        }


RequestHandler = Callable[[dict[str, Any], BridgeContext], Any]
EventHandler = Callable[[str, dict[str, Any], BridgeContext], None]


def _reject_non_finite_json_number(value: str) -> None:
    raise ValueError(f"non-finite JSON number: {value}")


def _error_frame(request_id: object, code: str, message: str) -> bytes:
    safe_id = request_id if isinstance(request_id, str) else None
    payload = {
        "protocol_version": PROTOCOL_VERSION,
        "kind": "response",
        "id": safe_id,
        "ok": False,
        "error": {"code": code, "message": message},
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8") + b"\n"


class _BridgeTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False

    def __init__(self, owner: NativeBridgeServer) -> None:
        self.owner = owner
        super().__init__(("127.0.0.1", 0), _BridgeRequestHandler)


class _BridgeRequestHandler(socketserver.StreamRequestHandler):
    """One persistent, newline-framed session per native extension connection."""

    def setup(self) -> None:
        super().setup()
        # Persistent sessions are closed explicitly by NativeBridgeServer.close().
        # Avoid socket timeouts on a buffered readline: a partial frame followed
        # by a timeout can leave BufferedReader unusable for the next frame.
        self._write_lock = threading.Lock()
        self._last_context = BridgeContext()
        self.server.owner._register_client(self)  # type: ignore[attr-defined]

    def finish(self) -> None:
        self.server.owner._unregister_client(self)  # type: ignore[attr-defined]
        super().finish()

    def handle(self) -> None:
        """Process newline-framed messages on this connection worker.

        The buffered reader intentionally has no per-read timeout; shutdown
        closes the socket to unblock it without corrupting a partial frame.
        """
        owner: NativeBridgeServer = self.server.owner  # type: ignore[attr-defined]
        while not owner._closing.is_set():
            try:
                raw = self.rfile.readline(owner.max_frame_bytes + 1)
            except OSError:
                return
            if not raw:
                return
            if len(raw) > owner.max_frame_bytes:
                self._send_error(None, "frame_too_large", "message exceeds the configured frame limit")
                return
            if not raw.endswith(b"\n"):
                self._send_error(None, "incomplete_frame", "each message must end with a newline")
                return
            try:
                message = json.loads(
                    raw.decode("utf-8"),
                    parse_constant=_reject_non_finite_json_number,
                )
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                self._send_error(None, "invalid_json", "message must be one UTF-8 JSON object per line")
                continue
            if not isinstance(message, dict):
                self._send_error(None, "invalid_message", "message must be a JSON object")
                continue
            self._dispatch(message)

    def _dispatch(self, message: dict[str, Any]) -> None:
        """Authenticate, validate and route one message through the allow-list.

        Registered handlers execute on this request thread, never the KiCad GUI
        thread. They must use the official IPC/document service or enqueue native
        UI work through a separate host dispatcher; this transport cannot touch
        wxWidgets or KUA GUI objects directly.
        """
        owner: NativeBridgeServer = self.server.owner  # type: ignore[attr-defined]
        request_id = message.get("id")
        protocol_version = message.get("protocol_version")
        if type(protocol_version) is not int or protocol_version != PROTOCOL_VERSION:
            self._send_error(request_id, "unsupported_protocol", "unsupported protocol version")
            return
        token = message.get("token")
        if not isinstance(token, str) or not hmac.compare_digest(token, owner.endpoint.token):
            self._send_error(request_id, "unauthorized", "bridge authentication failed")
            return
        kind = message.get("kind")
        method = message.get("method")
        params = message.get("params", {})
        if not isinstance(method, str) or not method or len(method) > 160:
            self._send_error(request_id, "invalid_method", "method must be a non-empty string")
            return
        if not isinstance(params, dict):
            self._send_error(request_id, "invalid_params", "params must be a JSON object")
            return
        try:
            context = BridgeContext.from_payload(message.get("context"))
        except BridgeRequestError as exc:
            self._send_error(request_id, exc.code, exc.message)
            return
        self._last_context = context

        if kind == "request":
            if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
                self._send_error(None, "invalid_id", "request id must be a non-empty string of at most 128 characters")
                return
            if method == "bridge.ping":
                result: Any = {
                    "instance_id": owner.endpoint.instance_id,
                    "process_id": owner.endpoint.process_id,
                    "host_process_id": owner.endpoint.host_process_id,
                    "protocol_version": PROTOCOL_VERSION,
                }
            else:
                handler = owner._request_handlers.get(method)
                if handler is None:
                    self._send_error(request_id, "method_not_found", f"unknown method: {method}")
                    return
                try:
                    result = handler(params, context)
                except BridgeRequestError as exc:
                    self._send_error(request_id, exc.code, exc.message)
                    return
                except Exception:
                    owner.logger.exception("Native bridge request failed: %s", method)
                    self._send_error(request_id, "internal_error", "request handler failed")
                    return
            self._send({
                "protocol_version": PROTOCOL_VERSION,
                "kind": "response",
                "id": request_id,
                "ok": True,
                "result": result,
            })
            return

        if kind == "event":
            if request_id is not None:
                self._send_error(None, "invalid_event", "events must not contain a request id")
                return
            if owner.event_handler is None:
                self._send_error(None, "events_unavailable", "the Python service has no event handler")
                return
            try:
                owner.event_handler(method, params, context)
            except BridgeRequestError as exc:
                self._send_error(None, exc.code, exc.message)
                return
            except Exception:
                owner.logger.exception("Native bridge event handler failed: %s", method)
                self._send_error(None, "internal_error", "event handler failed")
                return
            self._send({"protocol_version": PROTOCOL_VERSION, "kind": "event_ack", "method": method, "accepted": True})
            return

        self._send_error(request_id, "invalid_kind", "kind must be 'request' or 'event'")

    def _send_error(self, request_id: object, code: str, message: str) -> None:
        self._send({
            "protocol_version": PROTOCOL_VERSION,
            "kind": "response",
            "id": request_id if isinstance(request_id, str) else None,
            "ok": False,
            "error": {"code": code, "message": message},
        })

    def _send(self, payload: dict[str, Any]) -> bool:
        try:
            encoded = (
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode("utf-8")
                + b"\n"
            )
        except (RecursionError, TypeError, ValueError):
            encoded = _error_frame(
                payload.get("id"),
                "invalid_result",
                "handler returned a non-JSON result",
            )
        if len(encoded) > self.server.owner.max_frame_bytes:  # type: ignore[attr-defined]
            encoded = _error_frame(
                payload.get("id"),
                "result_too_large",
                "response exceeds the configured frame limit",
            )
        try:
            with self._write_lock:
                self.request.sendall(encoded)
            return True
        except OSError:
            return False


class NativeBridgeServer:
    """Authenticated loopback JSON-lines server for the KUA/Blocks process boundary.

    Handlers execute on per-connection worker threads. They must not touch wxWidgets
    or KUA GUI objects; editor work is delivered separately through the native host's
    GUI queue. The server can publish service notifications to connected clients.
    """

    def __init__(
        self,
        *,
        request_handlers: Mapping[str, RequestHandler] | None = None,
        event_handler: EventHandler | None = None,
        endpoint_path: Path | None = None,
        endpoint_directory: Path | None = None,
        host_process_id: int | None = None,
        max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
    ) -> None:
        if not 1024 <= max_frame_bytes <= 16 * DEFAULT_MAX_FRAME_BYTES:
            raise ValueError("max_frame_bytes must be between 1024 bytes and 16 MiB")
        if endpoint_path is not None and endpoint_directory is not None:
            raise ValueError("specify endpoint_path or endpoint_directory, not both")
        selected_host_pid = os.getppid() if host_process_id is None else host_process_id
        if type(selected_host_pid) is not int or selected_host_pid <= 0:
            raise ValueError("host_process_id must be a positive process ID")
        self.max_frame_bytes = max_frame_bytes
        self.event_handler = event_handler
        self._requested_endpoint_path = Path(endpoint_path).expanduser() if endpoint_path is not None else None
        self.endpoint_directory = (
            Path(endpoint_directory).expanduser()
            if endpoint_directory is not None
            else default_bridge_directory()
        )
        self.endpoint_path = self._requested_endpoint_path
        self.host_process_id = selected_host_pid
        self.logger = logging.getLogger("kicad_blocks.native_bridge")
        self._request_handlers: dict[str, RequestHandler] = dict(request_handlers or {})
        self._server: _BridgeTCPServer | None = None
        self._thread: threading.Thread | None = None
        self._closing = threading.Event()
        self._clients: set[_BridgeRequestHandler] = set()
        self._clients_lock = threading.Lock()
        self._endpoint: BridgeEndpoint | None = None

    @property
    def endpoint(self) -> BridgeEndpoint:
        if self._endpoint is None:
            raise BridgeError("bridge has not been started")
        return self._endpoint

    def register_request_handler(self, method: str, handler: RequestHandler) -> None:
        """Add one explicit method to the request allow-list before startup."""
        if self._server is not None:
            raise BridgeError("request handlers cannot change after the bridge starts")
        if not method or method == "bridge.ping" or len(method) > 160:
            raise ValueError("invalid or reserved bridge method name")
        if method in self._request_handlers:
            raise ValueError(f"duplicate bridge handler: {method}")
        self._request_handlers[method] = handler

    def start(self) -> BridgeEndpoint:
        """Bind loopback, publish the private endpoint record, and start serving.

        The endpoint token and instance UUID are regenerated for each service
        lifetime; an existing endpoint file is never replaced.
        """
        if self._server is not None:
            raise BridgeError("bridge is already running")
        self._closing.clear()
        server = _BridgeTCPServer(self)
        host, port = server.server_address[:2]
        endpoint = BridgeEndpoint(
            host=str(host),
            port=int(port),
            token=secrets.token_urlsafe(32),
            instance_id=str(uuid.uuid4()),
            process_id=os.getpid(),
            host_process_id=self.host_process_id,
        )
        self._server = server
        self._endpoint = endpoint
        try:
            if self._requested_endpoint_path is not None:
                self.endpoint_path = self._requested_endpoint_path
            else:
                _prepare_private_runtime_directory(self.endpoint_directory)
                self.endpoint_path = self.endpoint_directory / f"bridge-{endpoint.instance_id}.json"
            _write_endpoint_file(self.endpoint_path, endpoint)
        except Exception:
            server.server_close()
            self._server = None
            self._endpoint = None
            raise
        self._thread = threading.Thread(
            target=lambda: server.serve_forever(poll_interval=0.1),
            name="kicad-blocks-native-bridge",
            daemon=True,
        )
        self._thread.start()
        return endpoint

    def publish_event(self, method: str, params: Mapping[str, Any], *, context: BridgeContext | None = None) -> int:
        """Publish a service-to-native notification to all connected bridge clients."""
        if self._server is None or self._closing.is_set():
            raise BridgeError("bridge is not running")
        if not method or len(method) > 160:
            raise ValueError("invalid bridge event method")
        payload = {
            "protocol_version": PROTOCOL_VERSION,
            "kind": "event",
            "method": method,
            "params": dict(params),
            "context": context.to_payload() if context is not None else {},
        }
        delivered = 0
        with self._clients_lock:
            clients = tuple(self._clients)
        for client in clients:
            if context is not None:
                current = client._last_context
                if context.editor_id is not None and current.editor_id != context.editor_id:
                    continue
                if context.document_id is not None and current.document_id != context.document_id:
                    continue
                if context.project_path is not None and current.project_path != context.project_path:
                    continue
            if client._send(payload):
                delivered += 1
        return delivered

    def close(self) -> None:
        """Stop accepting work, disconnect clients, and remove only our endpoint.

        Pending native requests are failed by the client; this server does not
        replay work or transfer ownership to a replacement service instance.
        """
        server = self._server
        if server is None:
            return
        self._closing.set()
        server.shutdown()
        with self._clients_lock:
            clients = tuple(self._clients)
        for client in clients:
            try:
                client.request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                client.request.close()
            except OSError:
                pass
        server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        with self._clients_lock:
            self._clients.clear()
        self._remove_owned_endpoint_file()
        self._server = None
        self._thread = None
        self._endpoint = None
        if self._requested_endpoint_path is None:
            self.endpoint_path = None

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, _exc_type: object, _exc: object, _traceback: object) -> None:
        self.close()

    def _register_client(self, client: _BridgeRequestHandler) -> None:
        with self._clients_lock:
            self._clients.add(client)

    def _unregister_client(self, client: _BridgeRequestHandler) -> None:
        with self._clients_lock:
            self._clients.discard(client)

    def _remove_owned_endpoint_file(self) -> None:
        if self.endpoint_path is None or self._endpoint is None:
            return
        try:
            value = json.loads(self.endpoint_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if value.get("instance_id") == self._endpoint.instance_id:
            try:
                self.endpoint_path.unlink()
            except FileNotFoundError:
                pass


def _write_endpoint_file(path: Path, endpoint: BridgeEndpoint) -> None:
    """Publish endpoint metadata atomically with user-only file permissions."""
    parent_existed = path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Tighten only a directory this call created. A caller may intentionally
    # place the private file in an existing runtime directory; never chmod a
    # pre-existing user directory as a side effect of starting the bridge.
    chmod = getattr(os, "chmod", None)
    if not parent_existed and callable(chmod):
        chmod(path.parent, stat.S_IRWXU)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        fchmod = getattr(os, "fchmod", None)
        if callable(fchmod):
            fchmod(fd, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(endpoint.to_payload(), stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link publishes the fully written file atomically and fails if
        # another editor instance already owns this endpoint path. os.replace
        # would silently steal that instance's discovery record.
        os.link(temporary, path)
    except FileExistsError as exc:
        temporary.unlink(missing_ok=True)
        raise BridgeError(f"endpoint file already exists: {path}") from exc
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        temporary.unlink(missing_ok=True)
        raise
    else:
        temporary.unlink(missing_ok=True)
