#pragma once

#include <chrono>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <future>
#include <memory>
#include <string>
#include <vector>

namespace kicad_blocks
{

/** Logical editor/document identity; never a native pointer or KUA handle. */
struct BridgeContext
{
    std::string editor_id;
    std::string editor_kind;
    std::string document_id;
    std::string project_path;
};

/** A correlated request response. result_json contains the exact JSON value. */
struct BridgeResponse
{
    std::string id;
    bool ok = false;
    std::string result_json;
    std::string error_code;
    std::string error_message;
};

/** One public Blocks catalog item returned by catalog.search. */
struct BridgeCatalogItem
{
    std::string block_id;
    std::string library_id;
    std::string name;
    std::string description;
};

/** Parse the bounded catalog.search result into native list-view records. */
bool ParseCatalogSearchItems(const std::string& result_json, std::vector<BridgeCatalogItem>& items);

/** A service-to-native notification. The callback runs on the bridge worker thread. */
struct BridgeEvent
{
    std::string method;
    std::string params_json = "{}";
    BridgeContext context;
};

/** Runtime discovery and timeout configuration. */
struct BridgeClientOptions
{
    std::filesystem::path endpoint_directory;
    // Zero uses the current process ID. Tests may supply the simulated host PID.
    std::uint32_t expected_host_process_id = 0;
    std::chrono::milliseconds discovery_interval{250};
    std::chrono::milliseconds request_timeout{30000};
    std::size_t max_frame_bytes = 1024 * 1024;
};

/** Return the same per-user endpoint directory used by the Python service. */
std::filesystem::path DefaultBridgeDirectory();

/**
 * Authenticated, reconnecting client for the KiCad Blocks Python bridge.
 *
 * Socket I/O and event callbacks run on a dedicated worker thread. Never wait
 * for RequestAsync() from the KiCad GUI thread. Event callbacks must schedule
 * native UI work through KUA's GUI dispatcher and return promptly.
 */
class BridgeClient
{
public:
    using EventHandler = std::function<void(const BridgeEvent&)>;

    explicit BridgeClient(BridgeClientOptions options = {}, EventHandler on_event = {});
    ~BridgeClient();

    BridgeClient(const BridgeClient&) = delete;
    BridgeClient& operator=(const BridgeClient&) = delete;
    BridgeClient(BridgeClient&&) = delete;
    BridgeClient& operator=(BridgeClient&&) = delete;

    /** Start endpoint discovery and the background connection worker. */
    bool Start();

    /** Stop the worker and complete queued/pending requests with an error. */
    void Stop();

    /** True after an endpoint from this KiCad process has completed its ping handshake. */
    bool IsConnected() const;

    /** Current Python service UUID, empty while disconnected. */
    std::string ServiceInstanceId() const;

    /**
     * Queue an authenticated request and return its future response.
     * params_json must be one complete JSON object. Requests are never replayed
     * after being sent; a disconnect completes them with connection_lost.
     */
    std::future<BridgeResponse> RequestAsync(
        std::string method,
        std::string params_json = "{}",
        BridgeContext context = {});

    /** Queue a native-to-Python event. Returns false if the client is stopped. */
    bool PublishEvent(
        std::string method,
        std::string params_json = "{}",
        BridgeContext context = {});

private:
    class Impl;
    std::unique_ptr<Impl> m_impl;
};

} // namespace kicad_blocks
