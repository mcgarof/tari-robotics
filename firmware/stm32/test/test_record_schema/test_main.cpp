#include <unity.h>

#include <cstdint>
#include <cstring>
#include <functional>
#include <limits>

#include "observability/RecordSchema.h"

void setUp() {}
void tearDown() {}

namespace
{
using namespace record_schema;

// An isolated CAN-like record, not a replacement for the existing C record.
struct Sample
{
    uint32_t timestampUs;
    uint8_t tec;
    uint16_t fifoLevel;
    int32_t signedValue;
    bool busOff;
};

constexpr auto kSchema = makeRecordSchema("DEMO", 1, "CanSample",
    field("timestamp_us", "us", &Sample::timestampUs),
    field("tec", "count", &Sample::tec),
    field("fifo_level", "count", &Sample::fifoLevel),
    field("signed_value", "-", &Sample::signedValue),
    field("bus_off", "-", &Sample::busOff));

static_assert(validSchema(kSchema), "Invalid canonical schema");
static_assert(decltype(kSchema)::fieldCount == 5, "Incorrect field count");
static_assert(!supportedFieldType<float>, "Float encoding is not implemented yet");

constexpr auto kReordered = makeRecordSchema("DEMO", 2, "CanSample",
    field("bus_off", "-", &Sample::busOff),
    field("timestamp_us", "us", &Sample::timestampUs));
static_assert(validSchema(kReordered));

constexpr auto kDuplicate = makeRecordSchema("DEMO", 1, "CanSample",
    field("tec", "count", &Sample::tec),
    field("tec", "-", &Sample::busOff));
static_assert(!validSchema(kDuplicate));
constexpr auto kInvalidToken = makeRecordSchema("DEMO", 1, "Bad,Name",
    field("tec", "count", &Sample::tec));
static_assert(!validSchema(kInvalidToken));
constexpr auto kNullMember = makeRecordSchema("DEMO", 1, "CanSample",
    field("tec", "count", static_cast<uint8_t Sample::*>(nullptr)));
static_assert(!validSchema(kNullMember));

constexpr Sample kSample{100, 7, 42, -12, true};

// The root record is deliberately non-copyable to exercise direct access.
struct DriverStats
{
    uint32_t txQueuedCount;
    bool busOff;
    int32_t signedValue;
};

struct Snapshot
{
    uint32_t timestampUs;
    DriverStats driver;

    constexpr Snapshot(uint32_t timestamp, DriverStats stats)
        : timestampUs(timestamp), driver(stats) {}
    Snapshot(const Snapshot&) = delete;
};

constexpr auto kNestedSchema = makeRecordSchema("N", 1, "NestedSample",
    field("timestamp_us", "us", &Snapshot::timestampUs),
    field("tx_queued_count", "count", &Snapshot::driver, &DriverStats::txQueuedCount),
    field("bus_off", "-", &Snapshot::driver, &DriverStats::busOff),
    field("signed_value", "-", &Snapshot::driver, &DriverStats::signedValue));
static_assert(validSchema(kNestedSchema));

constexpr auto kNullParent = makeRecordSchema("N", 1, "NestedSample",
    field("tx_queued_count", "count", static_cast<DriverStats Snapshot::*>(nullptr),
        &DriverStats::txQueuedCount));
static_assert(!validSchema(kNullParent));

constexpr auto kNullNestedMember = makeRecordSchema("N", 1, "NestedSample",
    field("tx_queued_count", "count", &Snapshot::driver,
        static_cast<uint32_t DriverStats::*>(nullptr)));
static_assert(!validSchema(kNullNestedMember));

struct DriverView
{
    uint8_t id;
    std::reference_wrapper<const DriverStats> stats;
};

constexpr auto kViewSchema = makeRecordSchema("V", 1, "DriverView",
    field("id", "-", &DriverView::id),
    field("tx_queued_count", "count", &DriverView::stats, &DriverStats::txQueuedCount),
    field("bus_off", "-", &DriverView::stats, &DriverStats::busOff),
    field("signed_value", "-", &DriverView::stats, &DriverStats::signedValue));
static_assert(validSchema(kViewSchema));

constexpr auto kNullViewParent = makeRecordSchema("V", 1, "DriverView",
    field("tx_queued_count", "count",
        static_cast<std::reference_wrapper<const DriverStats> DriverView::*>(nullptr),
        &DriverStats::txQueuedCount));
static_assert(!validSchema(kNullViewParent));

constexpr EnumValue<uint8_t> kTecValues[] = {
    {0, "OK"}, {255, "MAX"}
};
constexpr EnumValue<int32_t> kSignedValues[] = {
    {std::numeric_limits<int32_t>::min(), "MIN"}, {7, "SEVEN"}
};
constexpr auto kEnumSchema = makeRecordSchema("E", 1, "EnumSample",
    withEnumValues(field("tec", "-", &Sample::tec), kTecValues),
    field("timestamp_us", "us", &Sample::timestampUs),
    withEnumValues(field("signed_value", "-", &Sample::signedValue), kSignedValues));
static_assert(validSchema(kEnumSchema));
static_assert(schemaEnumValueCount(kEnumSchema, 0) == 2);
static_assert(schemaEnumValueCount(kEnumSchema, 1) == 0);
static_assert(schemaEnumValueCount(kEnumSchema, 2) == 2);
static_assert(schemaEnumValueCount(kEnumSchema, 3) == 0);

constexpr EnumValue<uint8_t> kDuplicateValue[] = {{3, "A"}, {3, "B"}};
constexpr EnumValue<uint8_t> kDuplicateName[] = {{3, "A"}, {4, "A"}};
constexpr EnumValue<uint8_t> kBadEnumToken[] = {{3, "BAD,NAME"}};
constexpr EnumValue<uint8_t> kNullEnumToken[] = {{3, nullptr}};
static_assert(!validSchema(makeRecordSchema("E", 1, "Enum",
    withEnumValues(field("tec", "-", &Sample::tec), kDuplicateValue))));
static_assert(!validSchema(makeRecordSchema("E", 1, "Enum",
    withEnumValues(field("tec", "-", &Sample::tec), kDuplicateName))));
static_assert(!validSchema(makeRecordSchema("E", 1, "Enum",
    withEnumValues(field("tec", "-", &Sample::tec), kBadEnumToken))));
static_assert(!validSchema(makeRecordSchema("E", 1, "Enum",
    withEnumValues(field("tec", "-", &Sample::tec), kNullEnumToken))));

constexpr auto kNestedEnumSchema = makeRecordSchema("N", 1, "NestedEnum",
    withEnumValues(field("signed_value", "-", &Snapshot::driver, &DriverStats::signedValue),
        kSignedValues));
static_assert(validSchema(kNestedEnumSchema));

constexpr auto kPercentType = makeRecordSchema("D%n", 1, "PercentTest",
    field("tec", "count", &Sample::tec));
static_assert(validSchema(kPercentType));
}

void test_record_values_and_type_encoding()
{
    char buffer[128]{};
    const char expected[] = "DEMO,1,100,7,42,-12,1\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(expected) - 1,
        serializeRecord(kSchema, kSample, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
}

void test_integer_boundaries_and_false()
{
    char buffer[128]{};
    const Sample sample{std::numeric_limits<uint32_t>::max(),
        std::numeric_limits<uint8_t>::max(), std::numeric_limits<uint16_t>::max(),
        std::numeric_limits<int32_t>::min(), false};
    const char expected[] = "DEMO,1,4294967295,255,65535,-2147483648,0\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(expected) - 1,
        serializeRecord(kSchema, sample, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
}

void test_schema_header_and_fields()
{
    char buffer[128]{};
    const char header[] = "SCHEMA,1,DEMO,1,CanSample,5\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(header) - 1,
        serializeSchemaHeader(kSchema, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(header, buffer);

    const char* const expected[] = {
        "FIELD,1,DEMO,1,0,timestamp_us,UINT32,us\n",
        "FIELD,1,DEMO,1,1,tec,UINT8,count\n",
        "FIELD,1,DEMO,1,2,fifo_level,UINT16,count\n",
        "FIELD,1,DEMO,1,3,signed_value,INT32,-\n",
        "FIELD,1,DEMO,1,4,bus_off,BOOL,-\n"
    };
    for (std::size_t i = 0; i < decltype(kSchema)::fieldCount; ++i)
    {
        TEST_ASSERT_EQUAL_UINT(std::strlen(expected[i]),
            serializeSchemaField(kSchema, i, buffer, sizeof(buffer)));
        TEST_ASSERT_EQUAL_STRING(expected[i], buffer);
    }
}

void test_reordered_schema_changes_values_and_metadata_together()
{
    char buffer[128]{};
    serializeRecord(kReordered, kSample, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("DEMO,2,1,100\n", buffer);
    serializeSchemaHeader(kReordered, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("SCHEMA,1,DEMO,2,CanSample,2\n", buffer);
    serializeSchemaField(kReordered, 0, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("FIELD,1,DEMO,2,0,bus_off,BOOL,-\n", buffer);
    serializeSchemaField(kReordered, 1, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("FIELD,1,DEMO,2,1,timestamp_us,UINT32,us\n", buffer);
}

void test_record_buffer_bounds()
{
    char buffer[128]{};
    const auto length = serializeRecord(kSchema, kSample, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(length > 0);
    TEST_ASSERT_EQUAL_UINT(length, serializeRecord(kSchema, kSample, buffer, length + 1));
    for (std::size_t capacity = 1; capacity <= length; ++capacity)
    {
        std::memset(buffer, 'X', sizeof(buffer));
        TEST_ASSERT_EQUAL_UINT(0, serializeRecord(kSchema, kSample, buffer, capacity));
        TEST_ASSERT_EQUAL_STRING("", buffer);
        TEST_ASSERT_EQUAL_INT('X', buffer[capacity]);
    }
    TEST_ASSERT_EQUAL_UINT(0, serializeRecord(kSchema, kSample, nullptr, sizeof(buffer)));
    TEST_ASSERT_EQUAL_UINT(0, serializeRecord(kSchema, kSample, buffer, 0));
}

void test_schema_buffer_bounds_and_invalid_index()
{
    char buffer[128]{};
    const auto headerLength = serializeSchemaHeader(kSchema, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(headerLength > 0);
    TEST_ASSERT_EQUAL_UINT(headerLength,
        serializeSchemaHeader(kSchema, buffer, headerLength + 1));
    TEST_ASSERT_EQUAL_UINT(0, serializeSchemaHeader(kSchema, buffer, headerLength));
    TEST_ASSERT_EQUAL_STRING("", buffer);

    const auto fieldLength = serializeSchemaField(kSchema, 0, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(fieldLength > 0);
    TEST_ASSERT_EQUAL_UINT(fieldLength,
        serializeSchemaField(kSchema, 0, buffer, fieldLength + 1));
    TEST_ASSERT_EQUAL_UINT(0, serializeSchemaField(kSchema, 0, buffer, fieldLength));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT(0,
        serializeSchemaField(kSchema, decltype(kSchema)::fieldCount, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT(0, serializeSchemaHeader(kSchema, nullptr, sizeof(buffer)));
    TEST_ASSERT_EQUAL_UINT(0, serializeSchemaField(kSchema, 0, nullptr, sizeof(buffer)));
    TEST_ASSERT_EQUAL_UINT(0, serializeSchemaHeader(kSchema, buffer, 0));
    TEST_ASSERT_EQUAL_UINT(0, serializeSchemaField(kSchema, 0, buffer, 0));
}

void test_nested_snapshot_without_copy()
{
    const Snapshot snapshot{123, {4294967295u, false, -17}};
    char buffer[128]{};
    const char expected[] = "N,1,123,4294967295,0,-17\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(expected) - 1,
        serializeRecord(kNestedSchema, snapshot, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
    TEST_ASSERT_EQUAL_UINT(0,
        serializeRecord(kNestedSchema, snapshot, buffer, sizeof(expected) - 1));
    TEST_ASSERT_EQUAL_STRING("", buffer);
}

void test_nested_metadata_uses_leaf_type()
{
    char buffer[128]{};
    serializeSchemaHeader(kNestedSchema, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("SCHEMA,1,N,1,NestedSample,4\n", buffer);
    const char* const expected[] = {
        "FIELD,1,N,1,0,timestamp_us,UINT32,us\n",
        "FIELD,1,N,1,1,tx_queued_count,UINT32,count\n",
        "FIELD,1,N,1,2,bus_off,BOOL,-\n",
        "FIELD,1,N,1,3,signed_value,INT32,-\n"
    };
    for (std::size_t i = 0; i < decltype(kNestedSchema)::fieldCount; ++i)
    {
        TEST_ASSERT_EQUAL_UINT(std::strlen(expected[i]),
            serializeSchemaField(kNestedSchema, i, buffer, sizeof(buffer)));
        TEST_ASSERT_EQUAL_STRING(expected[i], buffer);
    }
}

void test_reference_view_reads_referenced_values()
{
    DriverStats stats{7, false, -10};
    const DriverView view{2, std::cref(stats)};
    char buffer[128]{};
    const char expected[] = "V,1,2,7,0,-10\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(expected) - 1,
        serializeRecord(kViewSchema, view, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);

    // Updating the source is visible through the non-owning view.
    stats = {8, true, -11};
    serializeRecord(kViewSchema, view, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("V,1,2,8,1,-11\n", buffer);

    serializeSchemaField(kViewSchema, 3, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("FIELD,1,V,1,3,signed_value,INT32,-\n", buffer);
}

void test_enum_metadata_preserves_numeric_wire_encoding()
{
    char buffer[128]{};
    const Sample sample{123, 255, 0, std::numeric_limits<int32_t>::min(), false};
    serializeRecord(kEnumSchema, sample, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("E,1,255,123,-2147483648\n", buffer);

    serializeSchemaField(kEnumSchema, 0, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("FIELD,1,E,1,0,tec,UINT8,-\n", buffer);
    serializeSchemaField(kEnumSchema, 2, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("FIELD,1,E,1,2,signed_value,INT32,-\n", buffer);

    const char expected[] = "ENUM_VALUE,1,E,1,0,255,MAX\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(expected) - 1,
        serializeSchemaEnumValue(kEnumSchema, 0, 1, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
    serializeSchemaEnumValue(kEnumSchema, 2, 0, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("ENUM_VALUE,1,E,1,2,-2147483648,MIN\n", buffer);

    // Numeric diagnostics remain available even for unmapped values.
    const Sample unknown{123, 42, 0, -9, false};
    serializeRecord(kEnumSchema, unknown, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("E,1,42,123,-9\n", buffer);
}

void test_enum_metadata_bounds()
{
    char buffer[128]{};
    const auto length = serializeSchemaEnumValue(kEnumSchema, 0, 0, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(length > 0);
    TEST_ASSERT_EQUAL_UINT(length,
        serializeSchemaEnumValue(kEnumSchema, 0, 0, buffer, length + 1));
    std::memset(buffer, 'X', sizeof(buffer));
    TEST_ASSERT_EQUAL_UINT(0,
        serializeSchemaEnumValue(kEnumSchema, 0, 0, buffer, length));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT('X', buffer[length]);

    TEST_ASSERT_EQUAL_UINT(0,
        serializeSchemaEnumValue(kEnumSchema, 0, 2, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT(0,
        serializeSchemaEnumValue(kEnumSchema, 1, 0, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT(0,
        serializeSchemaEnumValue(kEnumSchema, 3, 0, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT(0,
        serializeSchemaEnumValue(kEnumSchema, 0, 0, nullptr, sizeof(buffer)));
    buffer[0] = 'X';
    TEST_ASSERT_EQUAL_UINT(0,
        serializeSchemaEnumValue(kEnumSchema, 0, 0, buffer, 0));
    TEST_ASSERT_EQUAL_UINT('X', buffer[0]);
}

void test_nested_enum_metadata()
{
    char buffer[128]{};
    const Snapshot snapshot{123, {7, false, 7}};
    serializeRecord(kNestedEnumSchema, snapshot, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("N,1,7\n", buffer);
    serializeSchemaEnumValue(kNestedEnumSchema, 0, 1, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("ENUM_VALUE,1,N,1,0,7,SEVEN\n", buffer);
}

void test_record_type_is_not_a_format_string()
{
    char buffer[128]{};
    serializeRecord(kPercentType, kSample, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("D%n,1,7\n", buffer);
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_record_values_and_type_encoding);
    RUN_TEST(test_integer_boundaries_and_false);
    RUN_TEST(test_schema_header_and_fields);
    RUN_TEST(test_reordered_schema_changes_values_and_metadata_together);
    RUN_TEST(test_record_buffer_bounds);
    RUN_TEST(test_schema_buffer_bounds_and_invalid_index);
    RUN_TEST(test_nested_snapshot_without_copy);
    RUN_TEST(test_nested_metadata_uses_leaf_type);
    RUN_TEST(test_record_type_is_not_a_format_string);
    RUN_TEST(test_reference_view_reads_referenced_values);
    RUN_TEST(test_enum_metadata_preserves_numeric_wire_encoding);
    RUN_TEST(test_enum_metadata_bounds);
    RUN_TEST(test_nested_enum_metadata);
    return UNITY_END();
}
