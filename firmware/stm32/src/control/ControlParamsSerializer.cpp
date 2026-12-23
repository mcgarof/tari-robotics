#include "ControlParamsSerializer.h"

#include <cstdio>
#include <cstring>

#include "ControlParameterRegistry.h"

std::size_t serializeControlParams(
    const ControlParams& p,
    char* buffer,
    std::size_t capacity)
{
    if (buffer == nullptr || capacity == 0)
        return 0;

    constexpr char prefix[] = "PARAMS";
    if (capacity < sizeof(prefix))
    {
        buffer[0] = '\0';
        return 0;
    }

    std::memcpy(buffer, prefix, sizeof(prefix));
    std::size_t length = sizeof(prefix) - 1;

    // Preserve the wire format and registry order, including six decimal places.
    for (const auto& descriptor : controlParameterRegistry())
    {
        const std::size_t remaining = capacity - length;
        const int written = std::snprintf(
            buffer + length, remaining, " %s=%.6f",
            descriptor.name, static_cast<double>(p.*(descriptor.member)));

        if (written < 0 || static_cast<std::size_t>(written) >= remaining)
        {
            buffer[0] = '\0';
            return 0;
        }

        length += static_cast<std::size_t>(written);
    }

    // Reserve room for both the newline and the terminating NUL.
    if (capacity - length < 2)
    {
        buffer[0] = '\0';
        return 0;
    }

    buffer[length++] = '\n';
    buffer[length] = '\0';
    return length;
}
