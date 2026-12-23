#pragma once

#include <cstddef>
#include <cstdint>
#include "observability/DebugRxController.h"
#include "observability/DebugTransaction.h"

class DebugSerialCoordinator
{
public:
    static constexpr std::size_t kRxBudget = 32;

    const DebugRxStats& stats() const { return rx_.stats(); }

    template <typename Transport, typename Dispatch,
              typename UpdateTransaction, typename UpdateLiveEvents>
    void update(Transport& serial, uint32_t nowMs,
                DebugTransaction& transaction, bool liveBusy,
                Dispatch dispatchCommand,
                UpdateTransaction updateTransaction,
                UpdateLiveEvents updateLiveEvents)
    {
        rx_.update(nowMs);
        for (std::size_t i = 0; i < kRxBudget && serial.available() > 0; ++i)
        {
            const int value = serial.read();
            if (value < 0) break;

            const bool accept = !transaction.active() && !hasPending() &&
                rxDiscardRemaining_ == 0;
            const auto parsed = rx_.push(static_cast<uint8_t>(value), nowMs, accept);
            if (rxDiscardRemaining_ != 0) --rxDiscardRemaining_;
            if (parsed.status != DebugParseStatus::INCOMPLETE)
            {
                pending_ = parsed;
                pending_.receivedAtMs = nowMs;
            }
        }

        // Finish a live record before dispatching a pending command.
        if (liveBusy)
        {
            updateLiveEvents(false);
            return;
        }

        if (!transaction.active() && hasPending())
        {
            dispatchCommand(pending_);
            pending_ = {};
        }

        if (transaction.active())
        {
            // TX must progress even when RX remains continuously occupied.
            updateTransaction();
            if (!transaction.active())
            {
                // Quarantine the unread FIFO prefix at transaction completion.
                const int available = serial.available();
                rxDiscardRemaining_ = available > 0
                    ? static_cast<std::size_t>(available) : 0;
            }
            return;
        }

        updateLiveEvents(true);
    }

private:
    bool hasPending() const
    {
        return pending_.status != DebugParseStatus::INCOMPLETE;
    }

    DebugRxController rx_;
    ParsedDebugCommand pending_{};
    std::size_t rxDiscardRemaining_ = 0;
};
