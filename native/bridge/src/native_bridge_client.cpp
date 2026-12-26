#include "kicad_blocks/native_bridge_client.hpp"

#include <algorithm>
#include <array>
#include <atomic>
#include <charconv>
#include <condition_variable>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fstream>
#include <map>
#include <mutex>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include <process.h>
#else
#include <arpa/inet.h>
#include <cerrno>
#include <netinet/in.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>
#endif

namespace kicad_blocks
{
namespace
{

constexpr std::uint32_t kProtocolVersion = 1;
constexpr std::size_t kEndpointFileLimit = 8192;
constexpr std::size_t kDefaultFrameLimit = 1024 * 1024;
constexpr auto kSocketPollInterval = std::chrono::milliseconds(100);
constexpr auto kHandshakeTimeout = std::chrono::seconds(2);

#ifdef _WIN32
using SocketHandle = SOCKET;
constexpr SocketHandle kInvalidSocket = INVALID_SOCKET;

class SocketRuntime
{
public:
    SocketRuntime()
    {
        WSADATA data{};
        m_ready = WSAStartup(MAKEWORD(2, 2), &data) == 0;
    }

    ~SocketRuntime()
    {
        if (m_ready)
            WSACleanup();
    }

    bool Ready() const { return m_ready; }

private:
    bool m_ready = false;
};

bool EnsureSocketRuntime()
{
    static SocketRuntime runtime;
    return runtime.Ready();
}

std::uint32_t CurrentProcessId()
{
    return static_cast<std::uint32_t>(_getpid());
}

void CloseSocket(SocketHandle socket)
{
    if (socket != kInvalidSocket)
        closesocket(socket);
}

bool IsWouldBlock()
{
    const int error = WSAGetLastError();
    return error == WSAEWOULDBLOCK || error == WSAEINTR;
}
#else
using SocketHandle = int;
constexpr SocketHandle kInvalidSocket = -1;

bool EnsureSocketRuntime()
{
    return true;
}

std::uint32_t CurrentProcessId()
{
    return static_cast<std::uint32_t>(getpid());
}

void CloseSocket(SocketHandle socket)
{
    if (socket != kInvalidSocket)
        ::close(socket);
}

bool IsWouldBlock()
{
    return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR;
}
#endif

struct JsonField
{
    char type = '?';
    std::string raw;
    std::string string_value;
};

class JsonReader
{
public:
    explicit JsonReader(std::string_view input) : m_input(input) {}

    bool ParseObject(std::map<std::string, JsonField>& fields)
    {
        SkipWhitespace();
        if (!Consume('{'))
            return false;

        SkipWhitespace();
        if (Consume('}'))
        {
            SkipWhitespace();
            return m_position == m_input.size();
        }

        while (m_position < m_input.size())
        {
            std::string key;
            if (!ReadString(key))
                return false;

            SkipWhitespace();
            if (!Consume(':'))
                return false;

            JsonField value;
            if (!ReadValue(value, 0))
                return false;

            fields[std::move(key)] = std::move(value);
            SkipWhitespace();

            if (Consume('}'))
            {
                SkipWhitespace();
                return m_position == m_input.size();
            }

            if (!Consume(','))
                return false;

            SkipWhitespace();
        }

        return false;
    }

private:
    bool Consume(char expected)
    {
        if (m_position >= m_input.size() || m_input[m_position] != expected)
            return false;
        ++m_position;
        return true;
    }

    void SkipWhitespace()
    {
        while (m_position < m_input.size())
        {
            const char ch = m_input[m_position];
            if (ch != ' ' && ch != '\t' && ch != '\r' && ch != '\n')
                break;
            ++m_position;
        }
    }

    static void AppendUtf8(std::string& output, std::uint32_t codepoint)
    {
        if (codepoint <= 0x7f)
        {
            output.push_back(static_cast<char>(codepoint));
        }
        else if (codepoint <= 0x7ff)
        {
            output.push_back(static_cast<char>(0xc0 | (codepoint >> 6)));
            output.push_back(static_cast<char>(0x80 | (codepoint & 0x3f)));
        }
        else if (codepoint <= 0xffff)
        {
            output.push_back(static_cast<char>(0xe0 | (codepoint >> 12)));
            output.push_back(static_cast<char>(0x80 | ((codepoint >> 6) & 0x3f)));
            output.push_back(static_cast<char>(0x80 | (codepoint & 0x3f)));
        }
        else
        {
            output.push_back(static_cast<char>(0xf0 | (codepoint >> 18)));
            output.push_back(static_cast<char>(0x80 | ((codepoint >> 12) & 0x3f)));
            output.push_back(static_cast<char>(0x80 | ((codepoint >> 6) & 0x3f)));
            output.push_back(static_cast<char>(0x80 | (codepoint & 0x3f)));
        }
    }

    bool ReadHex4(std::uint32_t& result)
    {
        if (m_position + 4 > m_input.size())
            return false;

        result = 0;
        for (int i = 0; i < 4; ++i)
        {
            const char ch = m_input[m_position++];
            result <<= 4;
            if (ch >= '0' && ch <= '9')
                result |= static_cast<std::uint32_t>(ch - '0');
            else if (ch >= 'a' && ch <= 'f')
                result |= static_cast<std::uint32_t>(ch - 'a' + 10);
            else if (ch >= 'A' && ch <= 'F')
                result |= static_cast<std::uint32_t>(ch - 'A' + 10);
            else
                return false;
        }
        return true;
    }

    bool ReadString(std::string& result)
    {
        SkipWhitespace();
        if (!Consume('"'))
            return false;

        result.clear();
        while (m_position < m_input.size())
        {
            const unsigned char ch = static_cast<unsigned char>(m_input[m_position++]);
            if (ch == '"')
                return true;

            if (ch < 0x20)
                return false;

            if (ch != '\\')
            {
                result.push_back(static_cast<char>(ch));
                continue;
            }

            if (m_position >= m_input.size())
                return false;

            const char escaped = m_input[m_position++];
            switch (escaped)
            {
            case '"': result.push_back('"'); break;
            case '\\': result.push_back('\\'); break;
            case '/': result.push_back('/'); break;
            case 'b': result.push_back('\b'); break;
            case 'f': result.push_back('\f'); break;
            case 'n': result.push_back('\n'); break;
            case 'r': result.push_back('\r'); break;
            case 't': result.push_back('\t'); break;
            case 'u':
            {
                std::uint32_t codepoint = 0;
                if (!ReadHex4(codepoint))
                    return false;

                if (codepoint >= 0xd800 && codepoint <= 0xdbff)
                {
                    if (m_position + 2 > m_input.size()
                        || m_input[m_position] != '\\'
                        || m_input[m_position + 1] != 'u')
                        return false;

                    m_position += 2;
                    std::uint32_t low = 0;
                    if (!ReadHex4(low) || low < 0xdc00 || low > 0xdfff)
                        return false;

                    codepoint = 0x10000 + ((codepoint - 0xd800) << 10) + (low - 0xdc00);
                }
                else if (codepoint >= 0xdc00 && codepoint <= 0xdfff)
                {
                    return false;
                }

                AppendUtf8(result, codepoint);
                break;
            }
            default:
                return false;
            }
        }

        return false;
    }

    bool ReadNumber()
    {
        const std::size_t start = m_position;
        Consume('-');

        if (Consume('0'))
        {
            if (m_position < m_input.size() && m_input[m_position] >= '0' && m_input[m_position] <= '9')
                return false;
        }
        else
        {
            if (m_position >= m_input.size() || m_input[m_position] < '1' || m_input[m_position] > '9')
                return false;
            while (m_position < m_input.size() && m_input[m_position] >= '0' && m_input[m_position] <= '9')
                ++m_position;
        }

        if (Consume('.'))
        {
            const std::size_t fraction_start = m_position;
            while (m_position < m_input.size() && m_input[m_position] >= '0' && m_input[m_position] <= '9')
                ++m_position;
            if (fraction_start == m_position)
                return false;
        }

        if (m_position < m_input.size() && (m_input[m_position] == 'e' || m_input[m_position] == 'E'))
        {
            ++m_position;
            if (m_position < m_input.size() && (m_input[m_position] == '+' || m_input[m_position] == '-'))
                ++m_position;
            const std::size_t exponent_start = m_position;
            while (m_position < m_input.size() && m_input[m_position] >= '0' && m_input[m_position] <= '9')
                ++m_position;
            if (exponent_start == m_position)
                return false;
        }

        return m_position > start;
    }

    bool ReadValue(JsonField& result, int depth)
    {
        if (depth > 64)
            return false;

        SkipWhitespace();
        const std::size_t start = m_position;
        if (m_position >= m_input.size())
            return false;

        const char ch = m_input[m_position];
        if (ch == '"')
        {
            result.type = 's';
            if (!ReadString(result.string_value))
                return false;
        }
        else if (ch == '{')
        {
            result.type = 'o';
            if (!SkipObject(depth + 1))
                return false;
        }
        else if (ch == '[')
        {
            result.type = 'a';
            if (!SkipArray(depth + 1))
                return false;
        }
        else if (ch == 't' && ReadLiteral("true"))
        {
            result.type = 'b';
        }
        else if (ch == 'f' && ReadLiteral("false"))
        {
            result.type = 'b';
        }
        else if (ch == 'n' && ReadLiteral("null"))
        {
            result.type = 'n';
        }
        else
        {
            result.type = 'd';
            if (!ReadNumber())
                return false;
        }

        result.raw.assign(m_input.substr(start, m_position - start));
        return true;
    }

    bool ReadLiteral(std::string_view literal)
    {
        if (m_input.substr(m_position, literal.size()) != literal)
            return false;
        m_position += literal.size();
        return true;
    }

    bool SkipObject(int depth)
    {
        if (!Consume('{'))
            return false;
        SkipWhitespace();
        if (Consume('}'))
            return true;

        while (m_position < m_input.size())
        {
            std::string key;
            if (!ReadString(key))
                return false;
            SkipWhitespace();
            if (!Consume(':'))
                return false;
            JsonField ignored;
            if (!ReadValue(ignored, depth))
                return false;
            SkipWhitespace();
            if (Consume('}'))
                return true;
            if (!Consume(','))
                return false;
            SkipWhitespace();
        }
        return false;
    }

    bool SkipArray(int depth)
    {
        if (!Consume('['))
            return false;
        SkipWhitespace();
        if (Consume(']'))
            return true;

        while (m_position < m_input.size())
        {
            JsonField ignored;
            if (!ReadValue(ignored, depth))
                return false;
            SkipWhitespace();
            if (Consume(']'))
                return true;
            if (!Consume(','))
                return false;
            SkipWhitespace();
        }
        return false;
    }

    std::string_view m_input;
    std::size_t m_position = 0;
};

bool ParseObject(std::string_view json, std::map<std::string, JsonField>& fields)
{
    JsonReader reader(json);
    return reader.ParseObject(fields);
}

const JsonField* FindField(const std::map<std::string, JsonField>& fields, const std::string& name)
{
    const auto found = fields.find(name);
    return found == fields.end() ? nullptr : &found->second;
}

bool ParseUnsigned(const JsonField* field, std::uint32_t& result)
{
    if (!field || field->type != 'd')
        return false;
    const auto* begin = field->raw.data();
    const auto* end = begin + field->raw.size();
    const auto parsed = std::from_chars(begin, end, result);
    return parsed.ec == std::errc{} && parsed.ptr == end && result > 0;
}

bool ReadStringField(const std::map<std::string, JsonField>& fields, const std::string& name, std::string& out)
{
    const JsonField* field = FindField(fields, name);
    if (!field || field->type != 's')
        return false;
    out = field->string_value;
    return true;
}

std::string JsonQuote(std::string_view input)
{
    static constexpr char hex[] = "0123456789abcdef";
    std::string output;
    output.reserve(input.size() + 2);
    output.push_back('"');

    for (const unsigned char ch : input)
    {
        switch (ch)
        {
        case '"': output += "\\\""; break;
        case '\\': output += "\\\\"; break;
        case '\b': output += "\\b"; break;
        case '\f': output += "\\f"; break;
        case '\n': output += "\\n"; break;
        case '\r': output += "\\r"; break;
        case '\t': output += "\\t"; break;
        default:
            if (ch < 0x20)
            {
                output += "\\u00";
                output.push_back(hex[(ch >> 4) & 0xf]);
                output.push_back(hex[ch & 0xf]);
            }
            else
            {
                output.push_back(static_cast<char>(ch));
            }
        }
    }

    output.push_back('"');
    return output;
}

bool IsJsonObject(std::string_view value)
{
    std::map<std::string, JsonField> ignored;
    return ParseObject(value, ignored);
}

std::string BuildContext(const BridgeContext& context)
{
    std::string output = "{";
    bool first = true;
    const auto append = [&](const char* key, const std::string& value, std::string& target, bool& is_first) {
        if (value.empty())
            return;
        if (!is_first)
            target.push_back(',');
        is_first = false;
        target += JsonQuote(key);
        target.push_back(':');
        target += JsonQuote(value);
    };

    append("editor_id", context.editor_id, output, first);
    append("editor_kind", context.editor_kind, output, first);
    append("document_id", context.document_id, output, first);
    append("project_path", context.project_path, output, first);
    output.push_back('}');
    return output;
}

bool ParseContext(std::string_view json, BridgeContext& context)
{
    std::map<std::string, JsonField> fields;
    if (!ParseObject(json, fields))
        return false;

    const auto optional_string = [&](const char* key, std::string& value) {
        const JsonField* field = FindField(fields, key);
        if (!field || field->type == 'n')
        {
            value.clear();
            return true;
        }
        if (field->type != 's' || field->string_value.empty())
            return false;
        value = field->string_value;
        return true;
    };

    return optional_string("editor_id", context.editor_id)
        && optional_string("editor_kind", context.editor_kind)
        && optional_string("document_id", context.document_id)
        && optional_string("project_path", context.project_path);
}

std::string BuildFrame(
    const std::string& kind,
    const std::string& token,
    const std::string& id,
    const std::string& method,
    const std::string& params_json,
    const BridgeContext& context)
{
    std::string output;
    output.reserve(token.size() + id.size() + method.size() + params_json.size() + 256);
    output += "{\"protocol_version\":1,\"kind\":";
    output += JsonQuote(kind);
    output += ",\"token\":";
    output += JsonQuote(token);
    if (!id.empty())
    {
        output += ",\"id\":";
        output += JsonQuote(id);
    }
    output += ",\"method\":";
    output += JsonQuote(method);
    output += ",\"params\":";
    output += params_json;
    output += ",\"context\":";
    output += BuildContext(context);
    output += "}\n";
    return output;
}

bool WaitReadable(SocketHandle socket, std::chrono::milliseconds timeout)
{
    fd_set read_set;
    FD_ZERO(&read_set);
    FD_SET(socket, &read_set);
    timeval value{};
    value.tv_sec = static_cast<long>(timeout.count() / 1000);
    value.tv_usec = static_cast<long>((timeout.count() % 1000) * 1000);
#ifdef _WIN32
    return select(0, &read_set, nullptr, nullptr, &value) > 0;
#else
    return select(socket + 1, &read_set, nullptr, nullptr, &value) > 0;
#endif
}

bool SendAll(SocketHandle socket, std::string_view bytes)
{
    std::size_t offset = 0;
    while (offset < bytes.size())
    {
#ifdef _WIN32
        const int sent = send(socket, bytes.data() + offset,
                              static_cast<int>(std::min<std::size_t>(bytes.size() - offset, 1 << 20)), 0);
#else
        int flags = 0;
#ifdef MSG_NOSIGNAL
        flags |= MSG_NOSIGNAL;
#endif
        const ssize_t sent = send(socket, bytes.data() + offset, bytes.size() - offset, flags);
#endif
        if (sent > 0)
        {
            offset += static_cast<std::size_t>(sent);
            continue;
        }
        if (sent < 0 && IsWouldBlock())
            continue;
        return false;
    }
    return true;
}

enum class FrameReadStatus
{
    Frame,
    Timeout,
    Closed,
    TooLarge
};

FrameReadStatus ReadFrame(
    SocketHandle socket,
    std::string& buffered,
    std::size_t maximum,
    std::chrono::milliseconds timeout,
    std::string& frame)
{
    const auto deadline = std::chrono::steady_clock::now() + timeout;
    while (true)
    {
        const std::size_t newline = buffered.find('\n');
        if (newline != std::string::npos)
        {
            if (newline + 1 > maximum)
                return FrameReadStatus::TooLarge;
            frame.assign(buffered.data(), newline);
            buffered.erase(0, newline + 1);
            return FrameReadStatus::Frame;
        }

        if (buffered.size() > maximum)
            return FrameReadStatus::TooLarge;

        const auto now = std::chrono::steady_clock::now();
        if (now >= deadline)
            return FrameReadStatus::Timeout;

        const auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - now);
        if (!WaitReadable(socket, std::min(remaining, std::chrono::milliseconds(100))))
            continue;

        std::array<char, 4096> chunk{};
#ifdef _WIN32
        const int received = recv(socket, chunk.data(), static_cast<int>(chunk.size()), 0);
#else
        const ssize_t received = recv(socket, chunk.data(), chunk.size(), 0);
#endif
        if (received == 0)
            return FrameReadStatus::Closed;
        if (received < 0)
        {
            if (IsWouldBlock())
                continue;
            return FrameReadStatus::Closed;
        }

        buffered.append(chunk.data(), static_cast<std::size_t>(received));
        if (buffered.size() > maximum && buffered.find('\n') == std::string::npos)
            return FrameReadStatus::TooLarge;
    }
}

struct Endpoint
{
    std::filesystem::path path;
    std::string host;
    std::uint16_t port = 0;
    std::string token;
    std::string instance_id;
    std::uint32_t process_id = 0;
    std::uint32_t host_process_id = 0;
    std::filesystem::file_time_type modified;
};

bool LoadEndpoint(
    const std::filesystem::path& path,
    std::uint32_t expected_host_pid,
    Endpoint& endpoint)
{
    std::error_code error;
    if (std::filesystem::is_symlink(path, error) || error
        || !std::filesystem::is_regular_file(path, error) || error)
        return false;

    const auto size = std::filesystem::file_size(path, error);
    if (error || size == 0 || size > kEndpointFileLimit)
        return false;

    std::ifstream stream(path, std::ios::binary);
    if (!stream)
        return false;
    const std::string json((std::istreambuf_iterator<char>(stream)), std::istreambuf_iterator<char>());

    std::map<std::string, JsonField> fields;
    if (!ParseObject(json, fields))
        return false;

    const JsonField* version = FindField(fields, "protocol_version");
    if (!version || version->raw != "1")
        return false;

    std::string host;
    if (!ReadStringField(fields, "host", host) || host != "127.0.0.1")
        return false;

    std::uint32_t port = 0;
    std::uint32_t process_id = 0;
    std::uint32_t host_process_id = 0;
    if (!ParseUnsigned(FindField(fields, "port"), port) || port > 65535
        || !ParseUnsigned(FindField(fields, "process_id"), process_id)
        || !ParseUnsigned(FindField(fields, "host_process_id"), host_process_id)
        || host_process_id != expected_host_pid)
        return false;

    if (!ReadStringField(fields, "token", endpoint.token)
        || endpoint.token.size() < 32 || endpoint.token.size() > 128
        || !ReadStringField(fields, "instance_id", endpoint.instance_id)
        || endpoint.instance_id.empty())
        return false;

    endpoint.path = path;
    endpoint.host = std::move(host);
    endpoint.port = static_cast<std::uint16_t>(port);
    endpoint.process_id = process_id;
    endpoint.host_process_id = host_process_id;
    endpoint.modified = std::filesystem::last_write_time(path, error);
    if (error)
        return false;
    return true;
}

std::vector<Endpoint> DiscoverEndpoints(
    const std::filesystem::path& directory,
    std::uint32_t expected_host_pid)
{
    std::vector<Endpoint> endpoints;
    std::error_code error;
    if (!std::filesystem::is_directory(directory, error) || error)
        return endpoints;

    for (std::filesystem::directory_iterator it(directory, error), end; !error && it != end; it.increment(error))
    {
        if (it->path().extension() != ".json")
            continue;

        Endpoint endpoint;
        if (LoadEndpoint(it->path(), expected_host_pid, endpoint))
            endpoints.push_back(std::move(endpoint));
    }

    std::sort(endpoints.begin(), endpoints.end(), [](const Endpoint& left, const Endpoint& right) {
        return left.modified > right.modified;
    });
    return endpoints;
}

SocketHandle ConnectEndpoint(const Endpoint& endpoint)
{
    if (!EnsureSocketRuntime())
        return kInvalidSocket;

    SocketHandle socket = ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (socket == kInvalidSocket)
        return kInvalidSocket;

    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(endpoint.port);
    if (inet_pton(AF_INET, endpoint.host.c_str(), &address.sin_addr) != 1)
    {
        CloseSocket(socket);
        return kInvalidSocket;
    }

#if defined(SO_NOSIGPIPE) && !defined(MSG_NOSIGNAL)
    int no_sigpipe = 1;
    (void) setsockopt(socket, SOL_SOCKET, SO_NOSIGPIPE,
                      reinterpret_cast<const char*>(&no_sigpipe), sizeof(no_sigpipe));
#endif

    if (::connect(socket, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0)
    {
        CloseSocket(socket);
        return kInvalidSocket;
    }

    return socket;
}

bool ParseResponse(
    const std::string& frame,
    BridgeResponse& response,
    std::string& kind)
{
    std::map<std::string, JsonField> fields;
    if (!ParseObject(frame, fields))
        return false;

    const JsonField* version = FindField(fields, "protocol_version");
    if (!version || version->raw != "1")
        return false;
    if (!ReadStringField(fields, "kind", kind))
        return false;

    if (kind == "response")
    {
        if (!ReadStringField(fields, "id", response.id))
            return false;

        const JsonField* ok = FindField(fields, "ok");
        if (!ok || ok->type != 'b')
            return false;
        response.ok = ok->raw == "true";

        if (response.ok)
        {
            const JsonField* result = FindField(fields, "result");
            if (!result)
                return false;
            response.result_json = result->raw;
        }
        else
        {
            const JsonField* error = FindField(fields, "error");
            if (error && error->type == 'o')
            {
                std::map<std::string, JsonField> error_fields;
                if (ParseObject(error->raw, error_fields))
                {
                    ReadStringField(error_fields, "code", response.error_code);
                    ReadStringField(error_fields, "message", response.error_message);
                }
            }
        }
    }
    return true;
}

bool ParseEvent(const std::string& frame, BridgeEvent& event)
{
    std::map<std::string, JsonField> fields;
    if (!ParseObject(frame, fields))
        return false;

    const JsonField* version = FindField(fields, "protocol_version");
    const JsonField* params = FindField(fields, "params");
    const JsonField* context = FindField(fields, "context");
    if (!version || version->raw != "1"
        || !ReadStringField(fields, "method", event.method)
        || !params || params->type != 'o'
        || !context || context->type != 'o')
        return false;

    event.params_json = params->raw;
    return ParseContext(context->raw, event.context);
}

std::string MakeRequestId(std::uint32_t process_id, std::uint64_t sequence)
{
    return "native-" + std::to_string(process_id) + "-" + std::to_string(sequence);
}

BridgeResponse MakeError(std::string id, std::string code, std::string message)
{
    BridgeResponse response;
    response.id = std::move(id);
    response.ok = false;
    response.error_code = std::move(code);
    response.error_message = std::move(message);
    return response;
}

bool ExtractObjectArray(std::string_view input, std::vector<std::string>& objects)
{
    objects.clear();
    std::size_t position = 0;
    while (position < input.size()
           && (input[position] == ' ' || input[position] == '\t'
               || input[position] == '\r' || input[position] == '\n'))
        ++position;

    if (position >= input.size() || input[position++] != '[')
        return false;

    bool in_string = false;
    bool escaped = false;
    int object_depth = 0;
    std::size_t object_start = 0;

    for (; position < input.size(); ++position)
    {
        const char ch = input[position];
        if (in_string)
        {
            if (escaped)
                escaped = false;
            else if (ch == '\\')
                escaped = true;
            else if (ch == '"')
                in_string = false;
            continue;
        }

        if (ch == '"')
        {
            in_string = true;
            continue;
        }

        if (ch == '{')
        {
            if (object_depth == 0)
                object_start = position;
            ++object_depth;
            continue;
        }

        if (ch == '}')
        {
            if (object_depth <= 0)
                return false;
            --object_depth;
            if (object_depth == 0)
                objects.emplace_back(input.substr(object_start, position - object_start + 1));
            continue;
        }

        if (ch == ']' && object_depth == 0)
        {
            ++position;
            while (position < input.size()
                   && (input[position] == ' ' || input[position] == '\t'
                       || input[position] == '\r' || input[position] == '\n'))
                ++position;
            return position == input.size();
        }

        if (ch == ']' && object_depth == 0)
            return false;
    }

    return false;
}

} // namespace

bool ParseCatalogSearchItems(const std::string& result_json, std::vector<BridgeCatalogItem>& items)
{
    items.clear();

    std::map<std::string, JsonField> response_fields;
    if (!ParseObject(result_json, response_fields))
        return false;

    const JsonField* raw_items = FindField(response_fields, "items");
    if (!raw_items || raw_items->type != 'a')
        return false;

    std::vector<std::string> raw_objects;
    if (!ExtractObjectArray(raw_items->raw, raw_objects))
        return false;

    std::vector<BridgeCatalogItem> parsed_items;
    parsed_items.reserve(raw_objects.size());
    for (const std::string& raw_object : raw_objects)
    {
        std::map<std::string, JsonField> fields;
        if (!ParseObject(raw_object, fields))
            return false;

        BridgeCatalogItem item;
        if (!ReadStringField(fields, "block_id", item.block_id)
            || item.block_id.empty()
            || !ReadStringField(fields, "library_id", item.library_id)
            || item.library_id.empty()
            || !ReadStringField(fields, "name", item.name)
            || item.name.empty())
            return false;

        const JsonField* description = FindField(fields, "description");
        if (description)
        {
            if (description->type != 's')
                return false;
            item.description = description->string_value;
        }
        parsed_items.push_back(std::move(item));
    }

    items = std::move(parsed_items);
    return true;
}

std::filesystem::path DefaultBridgeDirectory()
{
    if (const char* override_path = std::getenv("KICAD_BLOCKS_BRIDGE_DIR"))
    {
        if (*override_path != '\0')
        {
            const std::filesystem::path override_directory(override_path);
            return override_directory.is_absolute() ? override_directory : std::filesystem::path{};
        }
    }

#ifdef _WIN32
    const char* home = std::getenv("USERPROFILE");
    if (!home || *home == '\0')
    {
        const char* drive = std::getenv("HOMEDRIVE");
        const char* home_path = std::getenv("HOMEPATH");
        if (drive && home_path)
        {
            return std::filesystem::path(std::string(drive) + home_path) / ".kicad-blocks" / "runtime";
        }
    }
#else
    const char* home = std::getenv("HOME");
#endif
    if (!home || *home == '\0')
        return {};
    return std::filesystem::path(home) / ".kicad-blocks" / "runtime";
}

class BridgeClient::Impl
{
public:
    explicit Impl(BridgeClientOptions options, EventHandler callback)
        : m_options(std::move(options)), m_event_handler(std::move(callback))
    {
        if (m_options.endpoint_directory.empty())
            m_options.endpoint_directory = DefaultBridgeDirectory();
        m_configuration_valid = !m_options.endpoint_directory.empty()
                             && m_options.endpoint_directory.is_absolute();
        if (m_options.expected_host_process_id == 0)
            m_options.expected_host_process_id = CurrentProcessId();
        if (m_options.max_frame_bytes < 1024)
            m_options.max_frame_bytes = kDefaultFrameLimit;
    }

    ~Impl()
    {
        Stop();
    }

    bool Start()
    {
        std::lock_guard<std::mutex> lock(m_state_mutex);
        if (m_started || m_stopped || !m_configuration_valid)
            return false;
        m_started = true;
        m_worker = std::thread([this] { Run(); });
        return true;
    }

    void Stop()
    {
        {
            std::lock_guard<std::mutex> lock(m_state_mutex);
            if (!m_started)
                return;
            m_stopped = true;
        }

        m_stop_requested.store(true);
        m_queue_condition.notify_all();
        if (m_worker.joinable() && m_worker.get_id() != std::this_thread::get_id())
            m_worker.join();
    }

    bool IsConnected() const
    {
        std::lock_guard<std::mutex> lock(m_state_mutex);
        return m_connected;
    }

    std::string ServiceInstanceId() const
    {
        std::lock_guard<std::mutex> lock(m_state_mutex);
        return m_instance_id;
    }

    std::future<BridgeResponse> RequestAsync(
        std::string method,
        std::string params_json,
        BridgeContext context)
    {
        const std::string id = MakeRequestId(CurrentProcessId(), ++m_request_sequence);
        auto promise = std::make_shared<std::promise<BridgeResponse>>();
        std::future<BridgeResponse> future = promise->get_future();

        if (method.empty() || method.size() > 160)
        {
            promise->set_value(MakeError(id, "invalid_method", "method must be a non-empty string of at most 160 characters"));
            return future;
        }
        if (!IsJsonObject(params_json))
        {
            promise->set_value(MakeError(id, "invalid_params", "params_json must be one complete JSON object"));
            return future;
        }

        {
            std::lock_guard<std::mutex> state_lock(m_state_mutex);
            if (!m_started || m_stopped)
            {
                promise->set_value(MakeError(id, "client_stopped", "bridge client is not running"));
                return future;
            }
        }

        Outbound outbound;
        outbound.kind = "request";
        outbound.id = id;
        outbound.method = std::move(method);
        outbound.params_json = std::move(params_json);
        outbound.context = std::move(context);
        outbound.promise = std::move(promise);
        {
            std::lock_guard<std::mutex> queue_lock(m_queue_mutex);
            m_outbound.push_back(std::move(outbound));
        }
        m_queue_condition.notify_all();
        return future;
    }

    bool PublishEvent(std::string method, std::string params_json, BridgeContext context)
    {
        if (method.empty() || method.size() > 160 || !IsJsonObject(params_json))
            return false;

        {
            std::lock_guard<std::mutex> state_lock(m_state_mutex);
            if (!m_started || m_stopped)
                return false;
        }

        Outbound outbound;
        outbound.kind = "event";
        outbound.method = std::move(method);
        outbound.params_json = std::move(params_json);
        outbound.context = std::move(context);
        {
            std::lock_guard<std::mutex> queue_lock(m_queue_mutex);
            m_outbound.push_back(std::move(outbound));
        }
        m_queue_condition.notify_all();
        return true;
    }

private:
    struct Outbound
    {
        std::string kind;
        std::string id;
        std::string method;
        std::string params_json = "{}";
        BridgeContext context;
        std::shared_ptr<std::promise<BridgeResponse>> promise;
    };

    struct Pending
    {
        std::shared_ptr<std::promise<BridgeResponse>> promise;
        std::chrono::steady_clock::time_point deadline;
    };

    bool ConnectAndAuthenticate(
        SocketHandle& socket,
        Endpoint& selected_endpoint,
        std::string& receive_buffer)
    {
        const auto endpoints = DiscoverEndpoints(
            m_options.endpoint_directory,
            m_options.expected_host_process_id);

        for (const Endpoint& candidate : endpoints)
        {
            SocketHandle candidate_socket = ConnectEndpoint(candidate);
            if (candidate_socket == kInvalidSocket)
                continue;

            const std::string ping_id = MakeRequestId(CurrentProcessId(), ++m_request_sequence);
            const std::string frame = BuildFrame(
                "request", candidate.token, ping_id, "bridge.ping", "{}", {});
            if (!SendAll(candidate_socket, frame))
            {
                CloseSocket(candidate_socket);
                continue;
            }

            std::string response_frame;
            const FrameReadStatus status = ReadFrame(
                candidate_socket,
                receive_buffer,
                m_options.max_frame_bytes,
                kHandshakeTimeout,
                response_frame);
            if (status != FrameReadStatus::Frame)
            {
                receive_buffer.clear();
                CloseSocket(candidate_socket);
                continue;
            }

            BridgeResponse response;
            std::string response_kind;
            if (!ParseResponse(response_frame, response, response_kind)
                || response_kind != "response"
                || response.id != ping_id
                || !response.ok)
            {
                receive_buffer.clear();
                CloseSocket(candidate_socket);
                continue;
            }

            std::map<std::string, JsonField> result_fields;
            if (!ParseObject(response.result_json, result_fields))
            {
                receive_buffer.clear();
                CloseSocket(candidate_socket);
                continue;
            }

            std::string instance_id;
            std::uint32_t host_pid = 0;
            const JsonField* version = FindField(result_fields, "protocol_version");
            if (!ReadStringField(result_fields, "instance_id", instance_id)
                || instance_id != candidate.instance_id
                || !ParseUnsigned(FindField(result_fields, "host_process_id"), host_pid)
                || host_pid != m_options.expected_host_process_id
                || !version || version->raw != "1")
            {
                receive_buffer.clear();
                CloseSocket(candidate_socket);
                continue;
            }

            socket = candidate_socket;
            selected_endpoint = candidate;
            {
                std::lock_guard<std::mutex> lock(m_state_mutex);
                m_connected = true;
                m_instance_id = candidate.instance_id;
            }
            return true;
        }

        return false;
    }

    void CompletePendingWithError(const std::string& id, const std::string& code, const std::string& message)
    {
        const auto found = m_pending.find(id);
        if (found == m_pending.end())
            return;

        try
        {
            found->second.promise->set_value(MakeError(id, code, message));
        }
        catch (const std::future_error&)
        {
        }
        m_pending.erase(found);
    }

    void FailAllPending(const std::string& code, const std::string& message)
    {
        for (auto& item : m_pending)
        {
            try
            {
                item.second.promise->set_value(MakeError(item.first, code, message));
            }
            catch (const std::future_error&)
            {
            }
        }
        m_pending.clear();
    }

    void FailQueued(const std::string& code, const std::string& message)
    {
        std::deque<Outbound> queued;
        {
            std::lock_guard<std::mutex> lock(m_queue_mutex);
            queued.swap(m_outbound);
        }

        for (auto& item : queued)
        {
            if (!item.promise)
                continue;
            try
            {
                item.promise->set_value(MakeError(item.id, code, message));
            }
            catch (const std::future_error&)
            {
            }
        }
    }

    void Disconnect(SocketHandle& socket, std::string& receive_buffer)
    {
        CloseSocket(socket);
        socket = kInvalidSocket;
        receive_buffer.clear();
        FailAllPending("connection_lost", "the Python bridge connection was closed");
        std::lock_guard<std::mutex> lock(m_state_mutex);
        m_connected = false;
        m_instance_id.clear();
    }

    bool SendOutbound(
        SocketHandle socket,
        const Endpoint& endpoint,
        Outbound& outbound)
    {
        const std::string frame = BuildFrame(
            outbound.kind,
            endpoint.token,
            outbound.id,
            outbound.method,
            outbound.params_json,
            outbound.context);

        if (frame.size() > m_options.max_frame_bytes)
        {
            if (outbound.promise)
            {
                try
                {
                    outbound.promise->set_value(MakeError(
                        outbound.id, "frame_too_large", "outbound message exceeds the frame limit"));
                }
                catch (const std::future_error&)
                {
                }
            }
            return true;
        }

        if (outbound.promise)
        {
            Pending pending;
            pending.promise = outbound.promise;
            pending.deadline = std::chrono::steady_clock::now() + m_options.request_timeout;
            m_pending[outbound.id] = std::move(pending);
        }

        if (SendAll(socket, frame))
            return true;

        if (outbound.promise)
            CompletePendingWithError(outbound.id, "connection_lost", "failed to send request to Python bridge");
        return false;
    }

    void HandleFrame(const std::string& frame)
    {
        std::map<std::string, JsonField> fields;
        if (!ParseObject(frame, fields))
            return;

        std::string kind;
        if (!ReadStringField(fields, "kind", kind))
            return;

        if (kind == "response")
        {
            BridgeResponse response;
            std::string parsed_kind;
            if (!ParseResponse(frame, response, parsed_kind) || parsed_kind != "response")
                return;

            const auto found = m_pending.find(response.id);
            if (found == m_pending.end())
                return;

            try
            {
                found->second.promise->set_value(std::move(response));
            }
            catch (const std::future_error&)
            {
            }
            m_pending.erase(found);
            return;
        }

        if (kind == "event")
        {
            BridgeEvent event;
            if (!ParseEvent(frame, event))
                return;
            if (m_event_handler)
            {
                try
                {
                    m_event_handler(event);
                }
                catch (...)
                {
                    // A client callback must not unwind through the socket worker.
                }
            }
        }
        // event_ack messages need no further processing.
    }

    void ExpirePending()
    {
        const auto now = std::chrono::steady_clock::now();
        for (auto it = m_pending.begin(); it != m_pending.end();)
        {
            if (it->second.deadline > now)
            {
                ++it;
                continue;
            }

            try
            {
                it->second.promise->set_value(MakeError(
                    it->first, "request_timeout", "Python bridge request timed out"));
            }
            catch (const std::future_error&)
            {
            }
            it = m_pending.erase(it);
        }
    }

    bool DrainOutbound(SocketHandle socket, const Endpoint& endpoint)
    {
        std::deque<Outbound> queued;
        {
            std::lock_guard<std::mutex> lock(m_queue_mutex);
            queued.swap(m_outbound);
        }

        while (!queued.empty())
        {
            Outbound outbound = std::move(queued.front());
            queued.pop_front();
            if (!SendOutbound(socket, endpoint, outbound))
            {
                // Messages not yet written remain queued for the next endpoint.
                std::lock_guard<std::mutex> lock(m_queue_mutex);
                while (!queued.empty())
                {
                    m_outbound.push_front(std::move(queued.back()));
                    queued.pop_back();
                }
                return false;
            }
        }
        return true;
    }

    void Run()
    {
        SocketHandle socket = kInvalidSocket;
        Endpoint endpoint;
        std::string receive_buffer;

        while (!m_stop_requested.load())
        {
            if (socket == kInvalidSocket)
            {
                if (!ConnectAndAuthenticate(socket, endpoint, receive_buffer))
                {
                    std::unique_lock<std::mutex> lock(m_queue_mutex);
                    m_queue_condition.wait_for(lock, m_options.discovery_interval, [this] {
                        return m_stop_requested.load();
                    });
                    continue;
                }
            }

            if (!DrainOutbound(socket, endpoint))
            {
                Disconnect(socket, receive_buffer);
                continue;
            }

            std::string frame;
            const FrameReadStatus status = ReadFrame(
                socket,
                receive_buffer,
                m_options.max_frame_bytes,
                kSocketPollInterval,
                frame);

            if (status == FrameReadStatus::Frame)
            {
                HandleFrame(frame);
            }
            else if (status == FrameReadStatus::Closed || status == FrameReadStatus::TooLarge)
            {
                Disconnect(socket, receive_buffer);
            }

            ExpirePending();
        }

        if (socket != kInvalidSocket)
            Disconnect(socket, receive_buffer);
        FailAllPending("client_stopped", "native bridge client stopped");
        FailQueued("client_stopped", "native bridge client stopped");
    }

    BridgeClientOptions m_options;
    EventHandler m_event_handler;
    bool m_configuration_valid = false;
    mutable std::mutex m_state_mutex;
    bool m_started = false;
    bool m_stopped = false;
    bool m_connected = false;
    std::string m_instance_id;
    std::thread m_worker;
    std::atomic<bool> m_stop_requested{false};
    std::atomic<std::uint64_t> m_request_sequence{0};
    std::mutex m_queue_mutex;
    std::condition_variable m_queue_condition;
    std::deque<Outbound> m_outbound;
    std::map<std::string, Pending> m_pending;
};

BridgeClient::BridgeClient(BridgeClientOptions options, EventHandler on_event)
    : m_impl(std::make_unique<Impl>(std::move(options), std::move(on_event)))
{
}

BridgeClient::~BridgeClient() = default;

bool BridgeClient::Start()
{
    return m_impl->Start();
}

void BridgeClient::Stop()
{
    m_impl->Stop();
}

bool BridgeClient::IsConnected() const
{
    return m_impl->IsConnected();
}

std::string BridgeClient::ServiceInstanceId() const
{
    return m_impl->ServiceInstanceId();
}

std::future<BridgeResponse> BridgeClient::RequestAsync(
    std::string method,
    std::string params_json,
    BridgeContext context)
{
    return m_impl->RequestAsync(std::move(method), std::move(params_json), std::move(context));
}

bool BridgeClient::PublishEvent(
    std::string method,
    std::string params_json,
    BridgeContext context)
{
    return m_impl->PublishEvent(std::move(method), std::move(params_json), std::move(context));
}

} // namespace kicad_blocks
