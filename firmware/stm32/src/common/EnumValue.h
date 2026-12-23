#pragma once

// A numeric wire value and its symbolic name. No ownership or allocation.
template<typename Value>
struct EnumValue
{
    Value value;
    const char* name;
};
