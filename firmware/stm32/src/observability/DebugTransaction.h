#pragma once
#include "observability/DebugTerminalResponse.h"
#include "observability/NonBlockingWriter.h"
#include "observability/PublishResult.h"

class DebugTransaction
{
public:
    enum class State { IDLE, EXECUTING, DATA, TERMINAL_PENDING, TERMINAL, FAILED };
    State state() const { return state_; }
    bool active() const { return state_ != State::IDLE; }
    bool start(DebugCommand command)
    {
        DebugCommandId commandId;
        const char* name = debugCommandName(command);
        commandId.assign(name, std::strlen(name));
        return start(commandId);
    }
    bool start(const DebugCommandId& commandId)
    {
        if (active()) return false;
        commandId_ = commandId;
        state_ = State::EXECUTING;
        return true;
    }
    void dataStarted() { if (state_ == State::EXECUTING) state_ = State::DATA; }
    void finish(DebugError error, std::size_t count)
    {
        if (state_ != State::EXECUTING && state_ != State::DATA) return;
        error_ = error;
        count_ = count;
        state_ = State::TERMINAL_PENDING;
    }
    void finishDump(PublishResult result, std::size_t count)
    {
        finish(result == PublishResult::COMPLETED ? DebugError::NONE : DebugError::INTERNAL_ERROR, count);
    }
    template<typename Transport>
    void update(Transport& transport, NonBlockingWriter& writer, char* buffer, std::size_t capacity)
    {
        if (state_ == State::DATA || state_ == State::TERMINAL)
        {
            if (writer.busy())
            {
                writer.update(transport);
                if (writer.busy()) return;
            }
            if (!writer.complete()) { state_ = State::FAILED; return; }
            writer.reset();
            if (state_ == State::TERMINAL) { state_ = State::IDLE; return; }
            finish(DebugError::NONE, 1);
        }
        if (state_ == State::TERMINAL_PENDING)
        {
            if (writer.busy()) return;
            writer.reset();
            const auto length = serializeDebugTerminal(commandId_, error_, count_, buffer, capacity);
            if (!length || !writer.begin(buffer, length)) { state_ = State::FAILED; return; }
            state_ = State::TERMINAL;
        }
    }
private:
    State state_ = State::IDLE;
    DebugCommandId commandId_{};
    DebugError error_ = DebugError::NONE;
    std::size_t count_ = 0;
};
