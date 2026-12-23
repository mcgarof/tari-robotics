#pragma once

#include <cstdint>
#include "observability/DebugCommandParser.h"

struct DebugRxStats
{
    uint32_t receivedBytes = 0;
    uint32_t discardedBytes = 0;
    uint32_t invalidCharacterCount = 0;
    uint32_t lineOverflowCount = 0;
    uint32_t interByteTimeoutCount = 0;
    uint32_t commandTimeoutCount = 0;
    uint32_t transactionViolationCount = 0;
};

class DebugRxController
{
public:
    enum class State { IDLE, RECEIVING, DISCARDING };
    static constexpr uint32_t kInterByteTimeoutMs = 5000;
    static constexpr uint32_t kCommandTimeoutMs = 60000;

    State state() const { return state_; }
    const DebugRxStats& stats() const { return stats_; }

    // Call periodically, including when no bytes are available.
    void update(uint32_t nowMs)
    {
        if (state_ != State::RECEIVING) return;
        if (nowMs - startedMs_ >= kCommandTimeoutMs)
        {
            ++stats_.commandTimeoutCount;
            discard(DebugParseStatus::INCOMPLETE);
        }
        else if (nowMs - lastByteMs_ >= kInterByteTimeoutMs)
        {
            ++stats_.interByteTimeoutCount;
            discard(DebugParseStatus::INCOMPLETE);
        }
    }

    ParsedDebugCommand push(uint8_t byte, uint32_t nowMs, bool acceptCommands)
    {
        ++stats_.receivedBytes;
        update(nowMs);

        // Suppress any pending error response during another transaction.
        if (!acceptCommands)
        {
            if (!violation_)
                ++stats_.transactionViolationCount;
            violation_ = true;
            discard(DebugParseStatus::INCOMPLETE);
        }

        if (state_ == State::DISCARDING)
        {
            ++stats_.discardedBytes;
            if (byte != '\n') return {};
            ParsedDebugCommand result{};
            result.status = discardStatus_;
            resetLine();
            return result;
        }

        if (byte == '\n')
        {
            const auto result = parser_.push('\n');
            resetLine();
            return result;
        }

        if (state_ == State::IDLE)
        {
            state_ = State::RECEIVING;
            startedMs_ = nowMs;
        }
        lastByteMs_ = nowMs;

        // CR is allowed only as the final byte before LF.
        if (pendingCr_ || (byte != '\r' && (byte < 0x20 || byte > 0x7e)))
        {
            ++stats_.invalidCharacterCount;
            ++stats_.discardedBytes;
            discard(DebugParseStatus::INVALID_COMMAND);
            return {};
        }
        if (byte == '\r')
        {
            pendingCr_ = true;
            return {};
        }

        parser_.push(static_cast<char>(byte));
        if (parser_.overflowed())
        {
            ++stats_.lineOverflowCount;
            ++stats_.discardedBytes;
            discard(DebugParseStatus::OVERFLOW);
        }
        return {};
    }

private:
    void discard(DebugParseStatus status)
    {
        parser_.reset();
        pendingCr_ = false;
        discardStatus_ = status;
        state_ = State::DISCARDING;
    }

    void resetLine()
    {
        parser_.reset();
        state_ = State::IDLE;
        pendingCr_ = false;
        violation_ = false;
        discardStatus_ = DebugParseStatus::INCOMPLETE;
    }

    DebugCommandParser parser_;
    DebugRxStats stats_{};
    State state_ = State::IDLE;
    DebugParseStatus discardStatus_ = DebugParseStatus::INCOMPLETE;
    uint32_t startedMs_ = 0;
    uint32_t lastByteMs_ = 0;
    bool pendingCr_ = false;
    bool violation_ = false;
};
