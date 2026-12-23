#pragma once

#include <cstddef>
#include <cstdint>

#include "observability/CanStatsSnapshot.h"
#include "observability/CanStatsSerializer.h"
#include "observability/NonBlockingWriter.h"
#include "observability/PublishResult.h"

class CanStatsPublisher
{
public:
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

    CanStatsSnapshot& snapshot()
    {
        return snapshot_;
    }

    bool start(NonBlockingWriter& writer)
    {
        if (active() || writer.busy())
            return false;

        writer.reset();

        recordIndex_ = 0;
        publishedRecordCount_ = 0;
        result_ = PublishResult::IN_PROGRESS;

        return true;
    }

    void reset(NonBlockingWriter& writer)
    {
        if (active())
            writer.reset();

        recordIndex_ = 0;
        publishedRecordCount_ = 0;
        result_ = PublishResult::IDLE;
    }

    template<typename Transport>
    void update(
        Transport& transport,
        NonBlockingWriter& writer,
        char* buffer,
        std::size_t bufferSize)
    {
        if (!active())
            return;

        // Continue transmitting the current record.
        if (writer.busy())
        {
            writer.update(transport);
            return;
        }

        // Advance only after the current record is complete.
        if (writer.complete())
        {
            writer.reset();

            ++recordIndex_;
            ++publishedRecordCount_;

            if (recordIndex_ >= kRecordCount)
            {
                result_ = PublishResult::COMPLETED;
            }

            return;
        }

        // Prepare the next record.
        const std::size_t length =
            serializeCurrentRecord(
                buffer,
                bufferSize);

        if (length == 0)
        {
            writer.reset();
            result_ = PublishResult::FAILED;
            return;
        }

        if (!writer.begin(buffer, length))
        {
            writer.reset();
            result_ = PublishResult::FAILED;
            return;
        }

        // Transmission is deferred to the next update.
    }

private:
    static constexpr std::size_t kRecordCount =
        2 + CanStatsSnapshot::kRequestCount;

    CanStatsSnapshot snapshot_{};

    uint8_t recordIndex_ = 0;
    PublishResult result_ = PublishResult::IDLE;
    std::size_t publishedRecordCount_ = 0;

    std::size_t serializeCurrentRecord(
        char* buffer,
        std::size_t bufferSize) const
    {
        if (recordIndex_ == 0)
        {
            return serializeCanDriverStats(
                snapshot_,
                buffer,
                bufferSize);
        }

        if (recordIndex_ == 1)
        {
            return serializeCanControllerStatus(
                snapshot_,
                buffer,
                bufferSize);
        }

        const auto request =
            static_cast<OdescTelemetryRequest>(
                recordIndex_ - 2);

        return serializeCanRequestStats(
            snapshot_,
            request,
            buffer,
            bufferSize);
    }
};
