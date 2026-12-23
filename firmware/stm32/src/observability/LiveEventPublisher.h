#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

#include "observability/EventPublisher.h"
#include "observability/FlightRecorderSerializer.h"
#include "observability/NonBlockingWriter.h"

template <std::size_t Capacity>
class LiveEventPublisher
{
public:
    void enable() { if (!failed_) enabled_ = true; }
    void disable() { enabled_ = false; }
    bool enabled() const { return enabled_; }
    bool busy() const { return writer_.busy(); }
    bool failed() const { return failed_; }
    uint32_t nextSequence() const { return publisher_.nextSequence(); }

    template <typename Transport>
    void update(
        const EventRecorder<Capacity>& recorder,
        Transport& transport,
        bool allowNewRecord)
    {
        // Finish an outstanding record even when disabled or gated.
        if (writer_.busy())
        {
            writePending(transport);
            return;
        }

        if (!enabled_ || !allowNewRecord || failed_ ||
            transport.availableForWrite() <= 0)
            return;

        Event event{};
        const auto status = publisher_.next(recorder, event);
        if (status == EventPublishStatus::NO_EVENT)
            return;

        constexpr char prefix[] = "EVENT ";
        constexpr std::size_t prefixLength = sizeof(prefix) - 1;
        std::memcpy(buffer_, prefix, prefixLength);
        pendingLoss_ = status == EventPublishStatus::EVENTS_LOST;
        pendingEvent_ = event;
        const auto length = pendingLoss_
            ? serializeEventsLost(publisher_.nextSequence(), event.sequence,
                buffer_ + prefixLength, sizeof(buffer_) - prefixLength)
            : serializeEvent(event, buffer_ + prefixLength,
                sizeof(buffer_) - prefixLength);

        if (length == 0 || !writer_.begin(buffer_, prefixLength + length))
        {
            failed_ = true;
            enabled_ = false;
            return;
        }
        writePending(transport);
    }

private:
    template <typename Transport>
    void writePending(Transport& transport)
    {
        writer_.update(transport);
        if (!writer_.complete())
            return;

        if (pendingLoss_)
            publisher_.markLossReported(pendingEvent_.sequence);
        else
            publisher_.markPublished(pendingEvent_);
        writer_.reset();
    }

    EventPublisher publisher_;
    NonBlockingWriter writer_;
    Event pendingEvent_{};
    char buffer_[96]{};
    bool enabled_ = false;
    bool pendingLoss_ = false;
    bool failed_ = false;
};
