#pragma once

#include "observability/MotorStatusRecordSchemas.h"
#include "observability/RegistryDiscoveryPublisher.h"

class MotorStatusPublisher
{
public:
    bool start(NonBlockingWriter& writer, uint32_t nowMs, const OdescMotorController& driver,
        const RobotStatusSnapshot& cycle, uint32_t encoderTimeoutMs)
    {
        if (!publisher_.start(writer))
            return false;

        snapshot_ = captureMotorStatus(nowMs, driver, cycle, encoderTimeoutMs);
        return true;
    }

    bool active() const { return publisher_.active(); }
    PublishResult result() const { return publisher_.result(); }
    std::size_t publishedRecordCount() const { return publisher_.publishedRecordCount(); }
    void reset(NonBlockingWriter& writer) { publisher_.reset(writer); }

    template<typename Transport>
    void update(Transport& transport, NonBlockingWriter& writer, char* buffer, std::size_t capacity)
    {
        publisher_.update(transport, writer, buffer, capacity, snapshot_);
    }

private:
    static std::size_t serializeAt(const MotorStatusSnapshot& snapshot, std::size_t index,
        char* buffer, std::size_t capacity)
    {
        if (index == 0)
            return record_schema::serializeRecord(kMotorDriveStatusSchema,
                snapshot.drive, buffer, capacity);

        return record_schema::serializeRecord(kMotorAxisStatusSchema,
            index == 1 ? snapshot.left : snapshot.right, buffer, capacity);
    }

    MotorStatusSnapshot snapshot_{};
    IndexedRecordPublisher<3, serializeAt, MotorStatusSnapshot> publisher_;
};
