#pragma once

#include <cstddef>

#include "observability/NonBlockingWriter.h"
#include "observability/PublishResult.h"

// Shared incremental publisher for immutable records from a registry or snapshot.
template<std::size_t RecordCount, auto SerializeAt, typename... Sources>
class IndexedRecordPublisher
{
    static_assert(RecordCount > 0, "Record sequence must not be empty");

public:
    PublishResult result() const { return result_; }
    bool active() const { return result_ == PublishResult::IN_PROGRESS; }
    std::size_t publishedRecordCount() const { return recordIndex_; }

    bool start(NonBlockingWriter& writer)
    {
        if (active() || writer.busy())
            return false;

        writer.reset();
        recordIndex_ = 0;
        result_ = PublishResult::IN_PROGRESS;
        return true;
    }

    void reset(NonBlockingWriter& writer)
    {
        if (active())
            writer.reset();
        recordIndex_ = 0;
        result_ = PublishResult::IDLE;
    }

    template<typename Transport>
    void update(Transport& transport, NonBlockingWriter& writer,
        char* buffer, std::size_t capacity, const Sources&... sources)
    {
        if (!active())
            return;

        if (writer.busy())
        {
            writer.update(transport);
            return;
        }

        // Count only complete records; keep the shared buffer intact during TX.
        if (writer.complete())
        {
            writer.reset();
            ++recordIndex_;
            if (recordIndex_ == RecordCount)
                result_ = PublishResult::COMPLETED;
            return;
        }

        const auto length = SerializeAt(sources..., recordIndex_, buffer, capacity);
        if (!length || !writer.begin(buffer, length))
        {
            writer.reset();
            result_ = PublishResult::FAILED;
        }
        // Transmission of a newly prepared record starts on the next update.
    }

private:
    std::size_t recordIndex_ = 0;
    PublishResult result_ = PublishResult::IDLE;
};

template<std::size_t RecordCount, auto SerializeAt>
using IndexedDiscoveryPublisher = IndexedRecordPublisher<RecordCount, SerializeAt>;

// Adapt a homogeneous descriptor registry to the indexed publisher.
template<auto Registry, auto Serializer>
std::size_t serializeRegistryEntry(std::size_t index, char* buffer, std::size_t capacity)
{
    return Serializer(Registry()[index], buffer, capacity);
}

template<std::size_t RecordCount, auto Registry, auto Serializer>
using RegistryDiscoveryPublisher = IndexedDiscoveryPublisher<
    RecordCount, serializeRegistryEntry<Registry, Serializer>>;
