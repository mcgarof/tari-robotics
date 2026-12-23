#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <tuple>
#include <type_traits>

#include "common/EnumValue.h"

// A record schema is the canonical ordered list of fields for both
// serialization and discovery. It describes wire layout, not application
// invariants. Integer fields can also carry optional symbolic metadata.
namespace record_schema
{
template<typename Value>
constexpr bool supportedFieldType =
    std::is_same_v<Value, uint8_t> ||
    std::is_same_v<Value, uint16_t> ||
    std::is_same_v<Value, uint32_t> ||
    std::is_same_v<Value, int16_t> ||
    std::is_same_v<Value, int32_t> ||
    std::is_same_v<Value, bool>;

template<typename Record, typename Value>
struct FieldDescriptor
{
    static_assert(supportedFieldType<Value>, "Unsupported record field type");
    using RecordType = Record;
    using ValueType = Value;
    static constexpr std::size_t enumValueCount = 0;

    const char* name;
    const char* unit;
    Value Record::* member;

    constexpr Value get(const Record& record) const { return record.*member; }
    constexpr bool validMember() const { return member != nullptr; }
};

template<typename Record, typename Value>
constexpr auto field(const char* name, const char* unit, Value Record::* member)
{
    return FieldDescriptor<Record, Value>{name, unit, member};
}

// A two-member path reads a nested value directly from its owning snapshot.
// A reference wrapper also allows a non-owning view of a selected record.
template<typename Record, typename Nested, typename Value, typename Parent = Nested>
struct NestedFieldDescriptor
{
    static_assert(supportedFieldType<Value>, "Unsupported record field type");
    using RecordType = Record;
    using ValueType = Value;
    static constexpr std::size_t enumValueCount = 0;

    const char* name;
    const char* unit;
    Parent Record::* parent;
    Value Nested::* member;

    constexpr Value get(const Record& record) const
    {
        if constexpr (std::is_same_v<Parent, Nested>)
            return (record.*parent).*member;
        else
            return (record.*parent).get().*member;
    }

    constexpr bool validMember() const { return parent != nullptr && member != nullptr; }
};

template<typename Record, typename Nested, typename Value>
constexpr auto field(const char* name, const char* unit,
    Nested Record::* parent, Value Nested::* member)
{
    return NestedFieldDescriptor<Record, Nested, Value>{name, unit, parent, member};
}

template<typename Record, typename Nested, typename Value>
constexpr auto field(const char* name, const char* unit,
    std::reference_wrapper<const Nested> Record::* parent, Value Nested::* member)
{
    return NestedFieldDescriptor<Record, Nested, Value,
        std::reference_wrapper<const Nested>>{name, unit, parent, member};
}

// Decorate a field without changing its getter or numeric wire encoding.
// Plain fields carry no enumeration pointer or count at runtime.
template<typename Field, std::size_t N>
struct EnumFieldDescriptor : Field
{
    static_assert(!std::is_same_v<typename Field::ValueType, bool>,
        "Boolean fields already have their own wire type");
    static constexpr std::size_t enumValueCount = N;
    const EnumValue<typename Field::ValueType> (&enumValues)[N];
};

template<typename Field, std::size_t N>
constexpr auto withEnumValues(Field descriptor,
    const EnumValue<typename Field::ValueType> (&values)[N])
{
    return EnumFieldDescriptor<Field, N>{descriptor, values};
}

template<typename First, typename... Rest>
struct RecordSchema
{
    static_assert((std::is_same_v<typename First::RecordType,
        typename Rest::RecordType> && ...), "Fields must belong to the same record");

    using RecordType = typename First::RecordType;
    static constexpr std::size_t fieldCount = 1 + sizeof...(Rest);

    const char* type;
    unsigned version;
    const char* name;
    std::tuple<First, Rest...> fields;
};

template<typename First, typename... Rest>
constexpr auto makeRecordSchema(const char* type, unsigned version,
    const char* name, First first, Rest... rest)
{
    return RecordSchema<First, Rest...>{type, version, name,
        std::tuple<First, Rest...>{first, rest...}};
}

namespace detail
{
template<typename Value>
constexpr const char* wireType()
{
    static_assert(supportedFieldType<Value>, "Unsupported record field type");
    if constexpr (std::is_same_v<Value, uint8_t>) return "UINT8";
    else if constexpr (std::is_same_v<Value, uint16_t>) return "UINT16";
    else if constexpr (std::is_same_v<Value, uint32_t>) return "UINT32";
    else if constexpr (std::is_same_v<Value, int16_t>) return "INT16";
    else if constexpr (std::is_same_v<Value, int32_t>) return "INT32";
    else return "BOOL";
}

// Metadata is a plain CSV token: no escaping is supported in this prototype.
constexpr bool validToken(const char* text)
{
    if (!text || !*text) return false;
    for (; *text; ++text)
        if (*text < 32 || *text > 126 || *text == ',')
            return false;
    return true;
}

constexpr bool equal(const char* left, const char* right)
{
    while (*left && *left == *right)
    {
        ++left;
        ++right;
    }
    return *left == *right;
}

template<typename Field>
constexpr bool validEnumValues(const Field& field)
{
    if constexpr (Field::enumValueCount != 0)
    {
        for (std::size_t i = 0; i < Field::enumValueCount; ++i)
        {
            if (!validToken(field.enumValues[i].name)) return false;
            for (std::size_t j = 0; j < i; ++j)
            {
                if (field.enumValues[i].value == field.enumValues[j].value ||
                    equal(field.enumValues[i].name, field.enumValues[j].name))
                    return false;
            }
        }
    }
    return true;
}

// The format fragment and its argument conversion must agree. Keep them
// together so that signed values cannot be sent with an unsigned specifier.
template<typename Value>
struct PrintfField
{
    static_assert(supportedFieldType<Value>, "Unsupported record field type");
    static constexpr bool isSigned = std::is_same_v<Value, int16_t> ||
        std::is_same_v<Value, int32_t>;
    static constexpr const char* format = isSigned ? ",%ld" : ",%lu";

    static constexpr auto argument(Value value)
    {
        if constexpr (isSigned)
            return static_cast<long>(value);
        else
            return static_cast<unsigned long>(value);
    }
};

constexpr std::size_t textLength(const char* text)
{
    std::size_t length = 0;
    while (*text++) ++length;
    return length;
}

// Derive capacity from the fragments, including the newline and NUL.
// Pass the record type as a %s argument, never as part of the format.
template<typename... Fields>
constexpr auto makeRecordFormat()
{
    constexpr auto capacity = sizeof("%s,%u\n") +
        (textLength(PrintfField<typename Fields::ValueType>::format) + ...);
    std::array<char, capacity> format{};
    std::size_t pos = 0;
    const auto append = [&](const char* text) {
        while (*text) format[pos++] = *text++;
    };
    append("%s,%u");
    (append(PrintfField<typename Fields::ValueType>::format), ...);
    append("\n");
    format[pos] = '\0';
    return format;
}

// The caller owns the buffer. Any failure clears the result so that a
// truncated line cannot accidentally be treated as a complete record.
template<typename... Args>
std::size_t checkedSnprintf(char* buffer, std::size_t capacity,
    const char* format, Args... args)
{
    if (!buffer || !capacity) return 0;
    const int n = std::snprintf(buffer, capacity, format, args...);
    if (n < 0 || static_cast<std::size_t>(n) >= capacity)
    {
        buffer[0] = '\0';
        return 0;
    }
    return static_cast<std::size_t>(n);
}
}

// Validate each canonical constexpr schema at its definition with static_assert.
template<typename Schema>
constexpr bool validSchema(const Schema& schema)
{
    if (!detail::validToken(schema.type) || schema.version == 0 ||
        !detail::validToken(schema.name))
        return false;

    const bool validFields = std::apply([](const auto&... f) {
        return ((detail::validToken(f.name) && detail::validToken(f.unit) &&
            f.validMember() && detail::validEnumValues(f)) && ...);
    }, schema.fields);
    if (!validFields) return false;

    const auto names = std::apply([](const auto&... f) {
        return std::array<const char*, sizeof...(f)>{f.name...};
    }, schema.fields);
    for (std::size_t i = 0; i < names.size(); ++i)
        for (std::size_t j = i + 1; j < names.size(); ++j)
            if (detail::equal(names[i], names[j])) return false;
    return true;
}

// The schema is trusted compile-time metadata, validated at its definition.
// The format depends only on the ordered field types, not runtime values.
template<typename... Fields>
std::size_t serializeRecord(const RecordSchema<Fields...>& schema,
    const typename RecordSchema<Fields...>::RecordType& record,
    char* buffer, std::size_t capacity)
{
    static constexpr auto format = detail::makeRecordFormat<Fields...>();
    return std::apply([&](const auto&... f) {
        return detail::checkedSnprintf(buffer, capacity, format.data(),
            schema.type, schema.version,
            detail::PrintfField<typename std::decay_t<decltype(f)>::ValueType>::argument(
                f.get(record))...);
    }, schema.fields);
}

// Provisional discovery format; no command is exposed in this step.
template<typename Schema>
std::size_t serializeSchemaHeader(const Schema& schema, char* buffer, std::size_t capacity)
{
    return detail::checkedSnprintf(buffer, capacity, "SCHEMA,1,%s,%u,%s,%u\n",
        schema.type, schema.version, schema.name, static_cast<unsigned>(Schema::fieldCount));
}

// Serialize one field at a time for a future incremental discovery publisher.
template<typename Schema>
std::size_t serializeSchemaField(const Schema& schema, std::size_t index,
    char* buffer, std::size_t capacity)
{
    if (!buffer || !capacity) return 0;
    buffer[0] = '\0';
    if (index >= Schema::fieldCount) return 0;
    std::size_t position = 0;
    std::size_t length = 0;
    const auto emit = [&](const auto& f) {
        using Value = typename std::decay_t<decltype(f)>::ValueType;
        if (position++ != index) return false;
        length = detail::checkedSnprintf(buffer, capacity, "FIELD,1,%s,%u,%u,%s,%s,%s\n",
            schema.type, schema.version, static_cast<unsigned>(index), f.name,
            detail::wireType<Value>(), f.unit);
        return true;
    };
    std::apply([&](const auto&... f) {
        return (emit(f) || ...);
    }, schema.fields);
    return length;
}

// A publisher can emit each field followed by its optional enum mapping.
// Out-of-range fields and plain scalar fields have no enum entries.
template<typename Schema>
constexpr std::size_t schemaEnumValueCount(const Schema& schema, std::size_t fieldIndex)
{
    std::size_t position = 0;
    std::size_t count = 0;
    const auto visit = [&](const auto& f) {
        if (position++ != fieldIndex) return false;
        count = std::decay_t<decltype(f)>::enumValueCount;
        return true;
    };
    std::apply([&](const auto&... f) { return (visit(f) || ...); }, schema.fields);
    return count;
}

template<typename Schema>
std::size_t serializeSchemaEnumValue(const Schema& schema, std::size_t fieldIndex,
    std::size_t valueIndex, char* buffer, std::size_t capacity)
{
    if (!buffer || !capacity) return 0;
    buffer[0] = '\0';
    if (fieldIndex >= Schema::fieldCount) return 0;

    std::size_t position = 0;
    std::size_t length = 0;
    const auto emit = [&](const auto& f) {
        if (position++ != fieldIndex) return false;
        using Field = std::decay_t<decltype(f)>;
        if constexpr (Field::enumValueCount != 0)
        {
            if (valueIndex < Field::enumValueCount)
            {
                using Value = typename Field::ValueType;
                constexpr const char* format = detail::PrintfField<Value>::isSigned
                    ? "ENUM_VALUE,1,%s,%u,%u,%ld,%s\n"
                    : "ENUM_VALUE,1,%s,%u,%u,%lu,%s\n";
                const auto& entry = f.enumValues[valueIndex];
                length = detail::checkedSnprintf(buffer, capacity, format,
                    schema.type, schema.version, static_cast<unsigned>(fieldIndex),
                    detail::PrintfField<Value>::argument(entry.value), entry.name);
            }
        }
        return true;
    };
    std::apply([&](const auto&... f) { return (emit(f) || ...); }, schema.fields);
    return length;
}
}
