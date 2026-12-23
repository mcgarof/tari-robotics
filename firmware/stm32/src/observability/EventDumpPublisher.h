#pragma once

#include <cstddef>

#include "observability/Event.h"
#include "observability/EventRecorder.h"
#include "observability/FlightRecorderSerializer.h"
#include "observability/NonBlockingWriter.h"
#include "observability/PublishResult.h"

template <std::size_t Capacity>
class EventDumpPublisher
{
public:
    using Serializer = std::size_t (*)(
        const Event&,
        char*,
        std::size_t);

    explicit EventDumpPublisher(Serializer serializer)
        : serializer_(serializer)
    {
    }

    bool start(const EventRecorder<Capacity>& recorder)
    {
        if (active())
            return false;

        writer_.reset();
        pendingAdvance_ = 0;
        publishedRecordCount_ = 0;
        remaining_ = recorder.size();
        nextSequence_ = recorder.nextSequence() - static_cast<uint32_t>(remaining_);
        result_ = PublishResult::IN_PROGRESS;

        return true;
    }

    void reset()
    {
        writer_.reset();
        pendingAdvance_ = 0;
        publishedRecordCount_ = 0;
        result_ = PublishResult::IDLE;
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
        const EventRecorder<Capacity>& recorder,
        Transport& transport)
    {
        if (!active())
            return;

        if (writer_.busy())
        {
            writer_.update(transport);
            return;
        }

        if (writer_.complete())
        {
            ++publishedRecordCount_;
            writer_.reset();

            nextSequence_ += pendingAdvance_;
            remaining_ -= pendingAdvance_;
            pendingAdvance_ = 0;
        }

        if (remaining_ == 0)
        {
            result_ = PublishResult::COMPLETED;
            return;
        }

        // The snapshot is a bounded sequence range, not a copy of the ring.
        const uint32_t oldest = recorder.nextSequence() -
            static_cast<uint32_t>(recorder.size());
        const uint32_t offset = nextSequence_ - oldest;
        Event event{};
        std::size_t length = 0;
        if (offset < recorder.size() && recorder.get(offset, event))
        {
            length = serializer_(event, buffer_, sizeof(buffer_));
            pendingAdvance_ = 1;
        }
        else
        {
            // Clamp the loss to the original snapshot, excluding new events.
            const uint32_t lost = oldest - nextSequence_;
            pendingAdvance_ = lost < remaining_ ? lost : remaining_;
            if (pendingAdvance_ == 0)
            {
                result_ = PublishResult::FAILED;
                return;
            }
            length = serializeEventsLost(nextSequence_,
                nextSequence_ + pendingAdvance_, buffer_, sizeof(buffer_));
        }

        if (length == 0 ||
            !writer_.begin(buffer_, length))
        {
            result_ = PublishResult::FAILED;
            return;
        }

        writer_.update(transport);
    }

private:
    static constexpr std::size_t kBufferSize = 96;

    Serializer serializer_;

    NonBlockingWriter writer_;

    char buffer_[kBufferSize]{};

    uint32_t nextSequence_ = 0;
    std::size_t remaining_ = 0;
    uint32_t pendingAdvance_ = 0;

    PublishResult result_ = PublishResult::IDLE;
    std::size_t publishedRecordCount_ = 0;
};
