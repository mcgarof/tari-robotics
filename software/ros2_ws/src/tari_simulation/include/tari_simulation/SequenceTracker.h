#pragma once

#include <cstdint>

class SequenceTracker
{
public:
  enum class Status
  {
    FIRST_SAMPLE,
    NEW_SESSION,
    IN_ORDER,
    GAP,
    DUPLICATE,
    OUT_OF_ORDER
  };

  struct Result
  {
    Status status;
    uint32_t missing_samples;

    bool accepted() const
    {
      return status != Status::DUPLICATE &&
             status != Status::OUT_OF_ORDER;
    }
  };

  Result update(uint32_t session_id, uint32_t sequence_id)
  {
    if (!initialized_) {
      initialized_ = true;
      session_id_ = session_id;
      last_sequence_id_ = sequence_id;

      return {Status::FIRST_SAMPLE, 0};
    }

    if (session_id != session_id_) {
      session_id_ = session_id;
      last_sequence_id_ = sequence_id;

      return {Status::NEW_SESSION, 0};
    }

    // Unsigned subtraction handles sequence wrap-around.
    const uint32_t delta = sequence_id - last_sequence_id_;

    if (delta == 0) {
      return {Status::DUPLICATE, 0};
    }

    // Reject older samples and ambiguous sequence distances.
    if (delta >= 0x80000000u) {
      return {Status::OUT_OF_ORDER, 0};
    }

    last_sequence_id_ = sequence_id;

    if (delta == 1) {
      return {Status::IN_ORDER, 0};
    }

    return {Status::GAP, delta - 1};
  }

private:
  bool initialized_ {false};
  uint32_t session_id_ {0};
  uint32_t last_sequence_id_ {0};
};
