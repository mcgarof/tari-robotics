#pragma once

#include <cstddef>

#include "observability/FlightRecorder.h"
#include "observability/FlightRecorderPublisher.h"
#include "observability/NonBlockingWriter.h"
#include "observability/PublishResult.h"

template <typename Sample, std::size_t Capacity>
class FlightDumpPublisher
{
public:
    using Serializer = std::size_t (*)(
        const Sample&,
        char*,
        std::size_t);

    explicit FlightDumpPublisher(Serializer serializer)
        : serializer_(serializer)
    {
    }

    void reset()
    {
        publisher_.reset();
        writer_.reset();
        publishedRecordCount_ = 0;
        result_ = PublishResult::IDLE;
    }

    bool start()
    {
        if (active())
            return false;

        publisher_.reset();
        writer_.reset();
        publishedRecordCount_ = 0;
        result_ = PublishResult::IN_PROGRESS;

        return true;
    }

    PublishResult result() const
    {
        return result_;
    }

    std::size_t publishedRecordCount() const
    {
        return publishedRecordCount_;
    }

    bool active() const
    {
        return result_ == PublishResult::IN_PROGRESS;
    }

    template <typename Transport>
    void update(
        const FlightRecorder<Sample, Capacity>& recorder,
        Transport& transport)
    {
        if (!active())
            return;

        // A serialized sample is currently being transmitted.
        if (writer_.busy())
        {
            writer_.update(transport);
            return;
        }

        // The previous sample has now been transmitted completely.
        if (writer_.complete())
        {
            ++publishedRecordCount_;
            publisher_.markPublished();
            writer_.reset();
        }

        Sample sample{};

        // No more samples: dump completed.
        if (!publisher_.next(recorder, sample))
        {
            result_ = PublishResult::COMPLETED;
            return;
        }

        const std::size_t length =
            serializer_(
                sample,
                buffer_,
                sizeof(buffer_));

        if (length == 0)
        {
            // Serialization failure: abort the dump rather
            // than silently skipping a sample.
            result_ = PublishResult::FAILED;
            return;
        }

        if (!writer_.begin(buffer_, length))
        {
            result_ = PublishResult::FAILED;
            return;
        }

        writer_.update(transport);
    }

private:
    static constexpr std::size_t kBufferSize = 160;

    Serializer serializer_;

    FlightRecorderPublisher publisher_;
    NonBlockingWriter writer_;

    char buffer_[kBufferSize]{};

    PublishResult result_ = PublishResult::IDLE;
    std::size_t publishedRecordCount_ = 0;
};
