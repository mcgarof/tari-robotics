#include <unity.h>

#include <string>

#include "observability/FirmwareInfoSerializer.h"

void setUp() {}
void tearDown() {}

namespace
{
constexpr char kPrefix[] = "FW_INFO,1,TARI,NUCLEO_G474RE,";
constexpr char kSuffix[] = ",1,0\n";
constexpr std::size_t kCapacity =
    sizeof(kPrefix) + sizeof(firmware_info::kFirmwareVersion) + sizeof(kSuffix) - 2;
const std::string kExpected = std::string(kPrefix) + firmware_info::kFirmwareVersion + kSuffix;
}

void test_firmware_version_has_three_numeric_components()
{
    const char* cursor = firmware_info::kFirmwareVersion;
    for (int component = 0; component < 3; ++component)
    {
        const char* start = cursor;
        while (*cursor >= '0' && *cursor <= '9')
            ++cursor;
        TEST_ASSERT_TRUE(cursor > start);
        TEST_ASSERT_FALSE(*start == '0' && cursor - start > 1);
        if (component < 2)
        {
            TEST_ASSERT_EQUAL_CHAR('.', *cursor);
            ++cursor;
        }
    }
    TEST_ASSERT_EQUAL_CHAR('\0', *cursor);
}

void test_firmware_info_wire_format()
{
    char buffer[256]{};
    const auto length = serializeFirmwareInfo(buffer, sizeof(buffer));

    TEST_ASSERT_EQUAL_UINT(kExpected.size(), length);
    TEST_ASSERT_EQUAL_STRING(kExpected.c_str(), buffer);
}

void test_firmware_info_exact_fit()
{
    char buffer[kCapacity]{};
    TEST_ASSERT_EQUAL_UINT(kCapacity - 1,
        serializeFirmwareInfo(buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(kExpected.c_str(), buffer);
}

void test_firmware_info_rejects_insufficient_buffer()
{
    char buffer[kCapacity]{};
    TEST_ASSERT_EQUAL_UINT(0, serializeFirmwareInfo(nullptr, sizeof(buffer)));
    TEST_ASSERT_EQUAL_UINT(0, serializeFirmwareInfo(buffer, 0));
    TEST_ASSERT_EQUAL_UINT(0, serializeFirmwareInfo(buffer, 1));
    TEST_ASSERT_EQUAL_UINT(0, serializeFirmwareInfo(buffer, sizeof(buffer) - 1));
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_firmware_version_has_three_numeric_components);
    RUN_TEST(test_firmware_info_wire_format);
    RUN_TEST(test_firmware_info_exact_fit);
    RUN_TEST(test_firmware_info_rejects_insufficient_buffer);
    return UNITY_END();
}
