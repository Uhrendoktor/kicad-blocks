from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin" / "kicad-blocks"
sys.path.insert(0, str(PLUGIN))

from kicad_blocks.native_bridge import (
    PROTOCOL_VERSION,
    BridgeContext,
    BridgeError,
    NativeBridgeServer,
)


def _connect(endpoint):
    connection = socket.create_connection((endpoint.host, endpoint.port), timeout=2.0)
    stream = connection.makefile("rwb", buffering=0)
    return connection, stream


def _send(stream, endpoint, payload):
    message = {
        "protocol_version": PROTOCOL_VERSION,
        "token": endpoint.token,
        **payload,
    }
    stream.write(json.dumps(message).encode("utf-8") + b"\n")
    line = stream.readline()
    assert line, "bridge closed without a response"
    return json.loads(line.decode("utf-8"))


def test_ping_returns_instance_identity_and_protocol_version():
    server = NativeBridgeServer()
    endpoint = server.start()
    try:
        connection, stream = _connect(endpoint)
        try:
            response = _send(stream, endpoint, {
                "kind": "request",
                "id": "ping-1",
                "method": "bridge.ping",
            })
        finally:
            stream.close()
            connection.close()
    finally:
        server.close()

    assert response["ok"] is True
    assert response["id"] == "ping-1"
    assert response["result"]["protocol_version"] == PROTOCOL_VERSION
    assert response["result"]["instance_id"] == endpoint.instance_id
    assert response["result"]["process_id"] == endpoint.process_id


def test_endpoint_repr_does_not_expose_bearer_token():
    with NativeBridgeServer() as server:
        assert server.endpoint.token not in repr(server.endpoint)


def test_registered_handler_receives_validated_editor_context():
    seen = {}

    def echo(params, context):
        seen["params"] = params
        seen["context"] = context
        return {"query": params["query"], "editor_id": context.editor_id}

    server = NativeBridgeServer(request_handlers={"catalog.search": echo})
    with server:
        connection, stream = _connect(server.endpoint)
        try:
            response = _send(stream, server.endpoint, {
                "kind": "request",
                "id": "search-1",
                "method": "catalog.search",
                "params": {"query": "usb"},
                "context": {"editor_id": "editor-123", "editor_kind": "schematic", "document_id": "doc-456"},
            })
        finally:
            stream.close()
            connection.close()

    assert response["ok"] is True
    assert response["result"] == {"query": "usb", "editor_id": "editor-123"}
    assert seen["params"] == {"query": "usb"}
    assert seen["context"] == BridgeContext(editor_id="editor-123", editor_kind="schematic", document_id="doc-456")


def test_event_is_delivered_to_python_service_event_handler():
    received = []
    server = NativeBridgeServer(
        event_handler=lambda method, params, context: received.append((method, params, context))
    )
    with server:
        connection, stream = _connect(server.endpoint)
        try:
            response = _send(stream, server.endpoint, {
                "kind": "event",
                "method": "editor.selection_changed",
                "params": {"item_ids": ["a", "b"]},
                "context": {"editor_id": "editor-1", "editor_kind": "schematic"},
            })
        finally:
            stream.close()
            connection.close()

    assert response == {
        "protocol_version": 1,
        "kind": "event_ack",
        "method": "editor.selection_changed",
        "accepted": True,
    }
    assert received == [(
        "editor.selection_changed",
        {"item_ids": ["a", "b"]},
        BridgeContext(editor_id="editor-1", editor_kind="schematic"),
    )]


def test_service_event_is_pushed_to_connected_native_client():
    with NativeBridgeServer() as server:
        connection, stream = _connect(server.endpoint)
        try:
            _send(stream, server.endpoint, {
                "kind": "request",
                "id": "context-1",
                "method": "bridge.ping",
                "context": {"editor_id": "editor-1"},
            })
            delivered = server.publish_event(
                "service.catalog_changed",
                {"generation": 3},
                context=BridgeContext(editor_id="editor-1"),
            )
            event = json.loads(stream.readline().decode("utf-8"))
        finally:
            stream.close()
            connection.close()

    assert delivered == 1
    assert event["kind"] == "event"
    assert event["method"] == "service.catalog_changed"
    assert event["params"] == {"generation": 3}
    assert event["context"] == {"editor_id": "editor-1"}


def test_bad_token_is_rejected_without_invoking_handler():
    calls = []
    server = NativeBridgeServer(request_handlers={"catalog.search": lambda params, context: calls.append(params)})
    with server:
        connection, stream = _connect(server.endpoint)
        try:
            payload = {
                "protocol_version": 1,
                "token": "wrong",
                "kind": "request",
                "id": "bad-auth",
                "method": "catalog.search",
                "params": {},
            }
            stream.write(json.dumps(payload).encode("utf-8") + b"\n")
            response = json.loads(stream.readline().decode("utf-8"))
        finally:
            stream.close()
            connection.close()

    assert response["ok"] is False
    assert response["error"]["code"] == "unauthorized"
    assert calls == []


def test_unknown_method_and_invalid_context_return_safe_errors():
    with NativeBridgeServer() as server:
        connection, stream = _connect(server.endpoint)
        try:
            unknown = _send(stream, server.endpoint, {"kind": "request", "id": "unknown", "method": "os.execute"})
            invalid_context = _send(stream, server.endpoint, {
                "kind": "request", "id": "context", "method": "bridge.ping",
                "context": {"editor_kind": "not-an-editor"},
            })
        finally:
            stream.close()
            connection.close()

    assert unknown["error"]["code"] == "method_not_found"
    assert invalid_context["error"]["code"] == "invalid_context"


def test_endpoint_file_is_private_and_removed_only_when_owned(tmp_path: Path):
    endpoint_path = tmp_path / "private" / "instance.json"
    server = NativeBridgeServer(endpoint_path=endpoint_path)
    server.start()
    endpoint = server.endpoint
    try:
        payload = json.loads(endpoint_path.read_text(encoding="utf-8"))
        assert payload["instance_id"] == endpoint.instance_id
        assert payload["host_process_id"] == server.host_process_id
        assert payload["host"] == "127.0.0.1"
        if hasattr(os, "fchmod"):
            assert endpoint_path.stat().st_mode & 0o077 == 0
        endpoint_path.write_text(json.dumps({"instance_id": "other-owner"}), encoding="utf-8")
    finally:
        server.close()

    assert endpoint_path.exists()
    assert json.loads(endpoint_path.read_text(encoding="utf-8"))["instance_id"] == "other-owner"


def test_default_endpoint_is_discoverable_by_the_owning_kicad_process(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KICAD_BLOCKS_BRIDGE_DIR", str(tmp_path))
    with NativeBridgeServer(host_process_id=os.getpid()) as server:
        endpoint_path = server.endpoint_path
        assert endpoint_path is not None
        assert endpoint_path.parent == tmp_path
        assert endpoint_path.name.startswith("bridge-")
        payload = json.loads(endpoint_path.read_text(encoding="utf-8"))
        assert payload["host_process_id"] == os.getpid()
        assert payload["process_id"] == os.getpid()
        assert payload["instance_id"] == server.endpoint.instance_id


def test_endpoint_file_is_removed_on_normal_shutdown(tmp_path: Path):
    endpoint_path = tmp_path / "private" / "instance.json"
    with NativeBridgeServer(endpoint_path=endpoint_path):
        assert endpoint_path.exists()
    assert not endpoint_path.exists()


def test_endpoint_collision_does_not_replace_an_existing_instance(tmp_path: Path):
    endpoint_path = tmp_path / "instance.json"
    endpoint_path.write_text('{"instance_id":"existing-owner"}', encoding="utf-8")
    server = NativeBridgeServer(endpoint_path=endpoint_path)

    with pytest.raises(BridgeError, match="already exists"):
        server.start()

    assert json.loads(endpoint_path.read_text(encoding="utf-8")) == {"instance_id": "existing-owner"}
    assert server._server is None


def test_endpoint_creation_does_not_change_permissions_of_existing_parent(tmp_path: Path):
    endpoint_dir = tmp_path / "shared-runtime"
    endpoint_dir.mkdir(mode=0o755)
    if hasattr(os, "chmod"):
        endpoint_dir.chmod(0o755)
    original_mode = endpoint_dir.stat().st_mode & 0o777
    endpoint_path = endpoint_dir / "instance.json"

    with NativeBridgeServer(endpoint_path=endpoint_path):
        assert endpoint_dir.stat().st_mode & 0o777 == original_mode
        if hasattr(os, "fchmod"):
            assert endpoint_path.stat().st_mode & 0o077 == 0


def test_non_finite_json_numbers_are_rejected():
    with NativeBridgeServer() as server:
        connection, stream = _connect(server.endpoint)
        try:
            stream.write(
                (
                    '{"protocol_version":1,"token":"'
                    + server.endpoint.token
                    + '","kind":"request","id":"nan","method":"bridge.ping",'
                    '"params":{"value":NaN}}\n'
                ).encode("utf-8")
            )
            response = json.loads(stream.readline().decode("utf-8"))
        finally:
            stream.close()
            connection.close()

    assert response["error"]["code"] == "invalid_json"


def test_boolean_protocol_version_is_not_accepted_as_integer_one():
    with NativeBridgeServer() as server:
        connection, stream = _connect(server.endpoint)
        try:
            stream.write(json.dumps({
                "protocol_version": True,
                "token": server.endpoint.token,
                "kind": "request",
                "id": "wrong-version",
                "method": "bridge.ping",
            }).encode("utf-8") + b"\n")
            response = json.loads(stream.readline().decode("utf-8"))
        finally:
            stream.close()
            connection.close()

    assert response["error"]["code"] == "unsupported_protocol"


def test_oversized_handler_result_keeps_request_id():
    server = NativeBridgeServer(
        request_handlers={"catalog.large": lambda params, context: {"value": "x" * 2048}},
        max_frame_bytes=1024,
    )
    with server:
        connection, stream = _connect(server.endpoint)
        try:
            response = _send(stream, server.endpoint, {
                "kind": "request",
                "id": "large-response",
                "method": "catalog.large",
            })
        finally:
            stream.close()
            connection.close()

    assert response["id"] == "large-response"
    assert response["ok"] is False
    assert response["error"]["code"] == "result_too_large"


def test_closing_server_unblocks_persistent_idle_client():
    server = NativeBridgeServer()
    endpoint = server.start()
    connection, stream = _connect(endpoint)
    connection.settimeout(2.0)
    server.close()
    try:
        assert server._clients == set()
        assert server._server is None
        try:
            line = stream.readline()
        except ConnectionResetError:
            # TCP may report a reset instead of a clean EOF when the listener
            # terminates an idle authenticated session.
            line = b""
        assert line == b""
    finally:
        stream.close()
        connection.close()


def test_bridge_can_restart_after_shutdown():
    server = NativeBridgeServer()
    first = server.start()
    server.close()
    second = server.start()
    try:
        assert first.instance_id != second.instance_id
        connection, stream = _connect(second)
        try:
            response = _send(stream, second, {"kind": "request", "id": "after-restart", "method": "bridge.ping"})
        finally:
            stream.close()
            connection.close()
    finally:
        server.close()
    assert response["ok"] is True


def test_invalid_frame_limit_fails_fast():
    with pytest.raises(ValueError):
        NativeBridgeServer(max_frame_bytes=128)


def test_native_cpp_client_discovers_host_endpoint_and_round_trips(tmp_path: Path):
    cmake = shutil.which("cmake")
    if cmake is None:
        pytest.skip("CMake is not installed on this runner")

    native_project = ROOT / "native" / "bridge"
    build_directory = tmp_path / "native-build"
    configure = subprocess.run(
        [cmake, "-S", str(native_project), "-B", str(build_directory)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert configure.returncode == 0, configure.stdout + configure.stderr

    build = subprocess.run(
        [cmake, "--build", str(build_directory), "--target", "native_bridge_client_test", "--config", "Release"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert build.returncode == 0, build.stdout + build.stderr

    executable = build_directory / "native_bridge_client_test"
    if sys.platform == "win32":
        executable = build_directory / "Release" / "native_bridge_client_test.exe"
    assert executable.is_file(), f"native bridge test executable not found: {executable}"

    from kicad_blocks.model import parse_pins
    from kicad_blocks.native_bridge_catalog import register_catalog_handlers
    from kicad_blocks.repository import create_block

    library_root = tmp_path / "bridge-catalog"
    create_block(
        library_root,
        "USB Power Switch",
        parse_pins("VIN:input, GND:passive, VOUT:output"),
        description="Power switch for USB peripherals",
    )

    event_received = threading.Event()
    server_ref = {}

    def echo(params, context):
        return {"value": params["value"], "editor_id": context.editor_id}

    def on_native_event(method, params, context):
        if method == "native.test_event":
            server_ref["server"].publish_event(
                "service.test_ack",
                {"accepted": params.get("value") == "native-event"},
                context=context,
            )
            event_received.set()

    server = NativeBridgeServer(
        endpoint_directory=tmp_path / "runtime",
        host_process_id=os.getpid(),
        request_handlers={"bridge.test.echo": echo},
        event_handler=on_native_event,
    )
    register_catalog_handlers(server, library_roots_provider=lambda: [library_root])
    server_ref["server"] = server

    with server:
        completed = subprocess.run(
            [str(executable), str(os.getpid()), str(server.endpoint_directory)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "round-trip passed" in completed.stdout
    assert event_received.is_set()


def test_catalog_search_and_get_return_read_only_block_metadata(tmp_path: Path):
    from kicad_blocks.model import parse_pins
    from kicad_blocks.native_bridge_catalog import register_catalog_handlers
    from kicad_blocks.repository import create_block

    library = tmp_path / "shared-library"
    first = create_block(
        library,
        "USB Power Switch",
        parse_pins("VIN:input, GND:passive, VOUT:output"),
        description="High-side power switch for USB peripherals",
    )
    create_block(
        library,
        "Audio Filter",
        parse_pins("IN:input, GND:passive, OUT:output"),
        description="Passive audio low-pass filter",
    )

    server = NativeBridgeServer()
    register_catalog_handlers(server, library_roots_provider=lambda: [library])
    with server:
        connection, stream = _connect(server.endpoint)
        try:
            search_response = _send(stream, server.endpoint, {
                "kind": "request",
                "id": "catalog-search",
                "method": "catalog.search",
                "params": {"query": "usb", "limit": 10},
            })
            item = search_response["result"]["items"][0]
            get_response = _send(stream, server.endpoint, {
                "kind": "request",
                "id": "catalog-get",
                "method": "catalog.get",
                "params": {
                    "block_id": item["block_id"],
                    "library_id": item["library_id"],
                },
            })
        finally:
            stream.close()
            connection.close()

    assert search_response["ok"] is True
    assert search_response["result"]["total"] == 1
    assert item["name"] == "USB Power Switch"
    assert item["pin_count"] == 3
    assert "path" not in item
    assert "implementation_file" not in item

    details = get_response["result"]
    assert get_response["ok"] is True
    assert details["block_id"] == first.manifest["block_id"]
    assert details["symbol_name"] == first.manifest["symbol_name"]
    assert [pin["name"] for pin in details["pins"]] == ["VIN", "GND", "VOUT"]
    assert details["pins"][0]["electrical_type"] == "input"
    assert str(tmp_path) not in json.dumps(details)


def test_catalog_handler_rejects_bad_pagination_and_missing_block(tmp_path: Path):
    from kicad_blocks.native_bridge_catalog import register_catalog_handlers

    library = tmp_path / "empty-library"
    library.mkdir()
    server = NativeBridgeServer()
    register_catalog_handlers(server, library_roots_provider=lambda: [library])

    with server:
        connection, stream = _connect(server.endpoint)
        try:
            invalid_limit = _send(stream, server.endpoint, {
                "kind": "request",
                "id": "bad-limit",
                "method": "catalog.search",
                "params": {"limit": True},
            })
            missing_block = _send(stream, server.endpoint, {
                "kind": "request",
                "id": "missing-block",
                "method": "catalog.get",
                "params": {"block_id": "not-a-block"},
            })
        finally:
            stream.close()
            connection.close()

    assert invalid_limit["ok"] is False
    assert invalid_limit["error"]["code"] == "invalid_limit"
    assert missing_block["ok"] is False
    assert missing_block["error"]["code"] == "not_found"



def test_blocks_browser_action_starts_scoped_native_catalog_service(tmp_path: Path, monkeypatch):
    from kicad_blocks.plugin import _start_native_bridge_for_action

    monkeypatch.setenv("KICAD_BLOCKS_BRIDGE_DIR", str(tmp_path))
    assert _start_native_bridge_for_action("configure-instance") is None

    server = _start_native_bridge_for_action("manage-library")
    assert server is not None
    endpoint_path = server.endpoint_path
    try:
        assert endpoint_path is not None and endpoint_path.is_file()
        assert server.endpoint.host_process_id == os.getppid()

        connection, stream = _connect(server.endpoint)
        try:
            ping = _send(stream, server.endpoint, {
                "kind": "request",
                "id": "browser-action-ping",
                "method": "bridge.ping",
            })
            search = _send(stream, server.endpoint, {
                "kind": "request",
                "id": "browser-action-search",
                "method": "catalog.search",
                "params": {"query": "", "limit": 1},
            })
        finally:
            stream.close()
            connection.close()
    finally:
        server.close()

    assert ping["ok"] is True
    assert ping["result"]["host_process_id"] == os.getppid()
    assert search["ok"] is True
    assert search["result"]["limit"] == 1
    assert not endpoint_path.exists()


def test_bridge_directory_override_must_be_absolute(monkeypatch, tmp_path: Path):
    from kicad_blocks.native_bridge import BridgeError, default_bridge_directory

    monkeypatch.setenv("KICAD_BLOCKS_BRIDGE_DIR", "relative/runtime")
    with pytest.raises(BridgeError, match="absolute path"):
        default_bridge_directory()

    monkeypatch.setenv("KICAD_BLOCKS_BRIDGE_DIR", str(tmp_path))
    assert default_bridge_directory() == tmp_path
