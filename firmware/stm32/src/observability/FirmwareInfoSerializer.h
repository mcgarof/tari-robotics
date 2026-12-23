#pragma once

#include <cstddef>
#include <cstdio>

namespace firmware_info
{
// STM32 firmware SemVer, without the release tag prefix.
// Debug protocol compatibility and record schema versions are independent.
constexpr char kProduct[] = "TARI";
constexpr char kTarget[] = "NUCLEO_G474RE";
constexpr char kFirmwareVersion[] = "0.2.0";
constexpr unsigned kDebugProtocolMajor = 1;
constexpr unsigned kDebugProtocolMinor = 0;
constexpr unsigned kRecordSchemaVersion = 1;
}

inline std::size_t serializeFirmwareInfo(char* buffer, std::size_t capacity)
{
    if (!buffer || capacity == 0)
        return 0;

    const int length = std::snprintf(buffer, capacity, "FW_INFO,%u,%s,%s,%s,%u,%u\n",
        firmware_info::kRecordSchemaVersion,
        firmware_info::kProduct,
        firmware_info::kTarget,
        firmware_info::kFirmwareVersion,
        firmware_info::kDebugProtocolMajor,
        firmware_info::kDebugProtocolMinor);

    if (length < 0 || static_cast<std::size_t>(length) >= capacity)
        return 0;

    return static_cast<std::size_t>(length);
}
