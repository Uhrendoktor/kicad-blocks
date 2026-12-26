#include "kicad_blocks/native_bridge_client.hpp"

#include <chrono>
#include <condition_variable>
#include <iostream>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

int main(int argc, char** argv)
{
    using namespace std::chrono_literals;

    if (argc != 3)
    {
        std::cerr << "usage: native_bridge_client_test <expected-host-pid> <endpoint-directory>\n";
        return 2;
    }

    kicad_blocks::BridgeClientOptions options;
    options.expected_host_process_id = static_cast<std::uint32_t>(std::stoul(argv[1]));
    options.endpoint_directory = argv[2];
    options.discovery_interval = 100ms;
    options.request_timeout = 5s;

    kicad_blocks::BridgeClientOptions wrong_host_options = options;
    ++wrong_host_options.expected_host_process_id;
    kicad_blocks::BridgeClient wrong_host_client(wrong_host_options);
    if (!wrong_host_client.Start())
    {
        std::cerr << "wrong-host client failed to start\n";
        return 3;
    }
    std::this_thread::sleep_for(350ms);
    const bool crossed_process_boundary = wrong_host_client.IsConnected();
    wrong_host_client.Stop();
    if (crossed_process_boundary)
    {
        std::cerr << "client connected to an endpoint owned by another KiCad process\n";
        return 4;
    }

    std::mutex event_mutex;
    std::condition_variable event_condition;
    bool received_service_event = false;

    kicad_blocks::BridgeClient client(options, [&](const kicad_blocks::BridgeEvent& event) {
        if (event.method == "service.test_ack" && event.params_json.find("\"accepted\":true") != std::string::npos)
        {
            std::lock_guard<std::mutex> lock(event_mutex);
            received_service_event = true;
            event_condition.notify_all();
        }
    });

    if (!client.Start())
    {
        std::cerr << "client failed to start\n";
        return 3;
    }

    const auto connect_deadline = std::chrono::steady_clock::now() + 5s;
    while (!client.IsConnected() && std::chrono::steady_clock::now() < connect_deadline)
        std::this_thread::sleep_for(20ms);

    if (!client.IsConnected() || client.ServiceInstanceId().empty())
    {
        client.Stop();
        std::cerr << "client did not discover an endpoint for the requested host PID\n";
        return 4;
    }

    kicad_blocks::BridgeContext context;
    context.editor_id = "native-client-test-editor";
    context.editor_kind = "schematic";
    context.document_id = "native-client-test-document";

    auto response_future = client.RequestAsync(
        "bridge.test.echo",
        R"({"value":"native","count":2})",
        context);

    if (response_future.wait_for(5s) != std::future_status::ready)
    {
        client.Stop();
        std::cerr << "request timed out\n";
        return 5;
    }

    const kicad_blocks::BridgeResponse response = response_future.get();
    if (!response.ok
        || response.result_json.find("\"value\":\"native\"") == std::string::npos
        || response.result_json.find("\"editor_id\":\"native-client-test-editor\"") == std::string::npos)
    {
        client.Stop();
        std::cerr << "request response did not contain the echoed payload/context\n";
        return 6;
    }

    auto catalog_future = client.RequestAsync(
        "catalog.search",
        R"({"query":"usb","limit":10})",
        context);
    if (catalog_future.wait_for(5s) != std::future_status::ready)
    {
        client.Stop();
        std::cerr << "catalog search timed out\n";
        return 7;
    }
    const kicad_blocks::BridgeResponse catalog_response = catalog_future.get();
    std::vector<kicad_blocks::BridgeCatalogItem> catalog_items;
    if (!catalog_response.ok
        || !kicad_blocks::ParseCatalogSearchItems(catalog_response.result_json, catalog_items)
        || catalog_items.size() != 1
        || catalog_items.front().name != "USB Power Switch"
        || catalog_items.front().block_id.empty()
        || catalog_items.front().library_id.empty())
    {
        client.Stop();
        std::cerr << "catalog search did not parse into the expected public block metadata\n";
        return 8;
    }

    if (!client.PublishEvent(
            "native.test_event",
            R"({"value":"native-event"})",
            context))
    {
        client.Stop();
        std::cerr << "event could not be queued\n";
        return 9;
    }

    {
        std::unique_lock<std::mutex> lock(event_mutex);
        if (!event_condition.wait_for(lock, 5s, [&] { return received_service_event; }))
        {
            lock.unlock();
            client.Stop();
            std::cerr << "service-to-native event was not received\n";
            return 10;
        }
    }

    client.Stop();
    if (client.IsConnected())
    {
        std::cerr << "client still reported connected after Stop\n";
        return 11;
    }

    std::cout << "native bridge client round-trip passed\n";
    return 0;
}
