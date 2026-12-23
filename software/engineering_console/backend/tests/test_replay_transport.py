"""Unit tests for the in-memory replay transport."""

import asyncio
import math

import pytest
import pytest_asyncio

from tari_engineering.transport.errors import (
    TransportCommunicationError,
    TransportConnectionError,
    TransportTimeoutError,
)
from tari_engineering.transport.events import LiveEvent, LiveEventsLost
from tari_engineering.transport.replay import ReplayTransport


@pytest_asyncio.fixture
async def transport():
    """Provide an open replay transport with predefined responses."""
    instance = ReplayTransport(
        {
            "COMMAND_A": ["A1", "A2", "OK COMMAND_A 2"],
            "COMMAND_B": ["B1", "OK COMMAND_B 1"],
            "INCOMPLETE": ["A1", "A2"],
        }
    )

    await instance.open()

    try:
        yield instance
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_execute_returns_expected_response(transport):
    """Return the predefined response for a known command."""
    records = await transport.execute(
        "COMMAND_A",
        timeout_s=1.0,
    )

    assert list(records.records) == ["A1", "A2"]


@pytest.mark.asyncio
async def test_execute_multiple_commands(transport):
    """Return the appropriate response for each command."""
    first = await transport.execute(
        "COMMAND_A",
        timeout_s=1.0,
    )

    second = await transport.execute(
        "COMMAND_B",
        timeout_s=1.0,
    )

    assert list(first.records) == ["A1", "A2"]
    assert list(second.records) == ["B1"]


@pytest.mark.asyncio
async def test_execute_repeated_command(transport):
    """Return the same response for repeated requests."""
    for _ in range(3):
        records = await transport.execute(
            "COMMAND_A",
            timeout_s=1.0,
        )

        assert list(records.records) == ["A1", "A2"]


@pytest.mark.asyncio
async def test_execute_before_open():
    """Reject requests before opening the connection."""
    instance = ReplayTransport({"COMMAND_A": ["A1"]})

    with pytest.raises(TransportConnectionError):
        await instance.execute(
            "COMMAND_A",
            timeout_s=1.0,
        )


@pytest.mark.asyncio
async def test_execute_after_close(transport):
    """Reject requests after closing the connection."""
    await transport.close()

    with pytest.raises(TransportConnectionError):
        await transport.execute(
            "COMMAND_A",
            timeout_s=1.0,
        )


@pytest.mark.asyncio
async def test_reopen_transport(transport):
    """Allow requests after reopening the connection."""
    await transport.close()
    await transport.open()

    records = await transport.execute(
        "COMMAND_A",
        timeout_s=1.0,
    )

    assert list(records.records) == ["A1", "A2"]


@pytest.mark.asyncio
async def test_open_is_idempotent(transport):
    """Allow repeated open calls."""
    await transport.open()
    await transport.open()

    records = await transport.execute(
        "COMMAND_A",
        timeout_s=1.0,
    )

    assert list(records.records) == ["A1", "A2"]


@pytest.mark.asyncio
async def test_close_is_idempotent(transport):
    """Allow repeated close calls."""
    await transport.close()
    await transport.close()


@pytest.mark.asyncio
async def test_unknown_command(transport):
    """Reject commands without a predefined response."""
    with pytest.raises(
        TransportCommunicationError,
        match="No replay response",
    ):
        await transport.execute(
            "MISSING",
            timeout_s=1.0,
        )


@pytest.mark.asyncio
async def test_excess_response_records():
    """Reject a terminal with an incorrect record count."""
    instance = ReplayTransport({"COMMAND_A": ["A1", "A2", "OK COMMAND_A 1"]})
    await instance.open()
    try:
        with pytest.raises(TransportCommunicationError, match="Terminal record count mismatch"):
            await instance.execute("COMMAND_A", timeout_s=1.0)
    finally:
        await instance.close()


@pytest.mark.parametrize(
    "latency_s",
    [-1.0, math.inf, -math.inf, math.nan],
)
def test_invalid_latency(latency_s):
    """Reject invalid simulated latency values."""
    with pytest.raises(ValueError, match="latency_s"):
        ReplayTransport({}, latency_s=latency_s)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "expected_message"),
    [
        ("", "Invalid command length"),
        ("COMMAND\nA", "Command must contain printable ASCII only"),
        ("COMMAND\rA", "Command must contain printable ASCII only"),
        ("COMMAND\r\n", "Command must contain printable ASCII only"),
    ],
)
async def test_invalid_command(transport, command, expected_message):
    """Reject empty commands and embedded line separators."""
    with pytest.raises(ValueError, match=expected_message):
        await transport.execute(
            command,
            timeout_s=1.0,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["_BAD", " COMMAND_A", "X" * 33])
async def test_invalid_identifier(transport, command):
    """Reject invalid command identifiers."""
    with pytest.raises(ValueError, match="Invalid command identifier"):
        await transport.execute(command, timeout_s=1.0)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "timeout_s",
    [0.0, -1.0, math.inf, -math.inf, math.nan],
)
async def test_invalid_timeout(transport, timeout_s):
    """Reject invalid request timeout values."""
    with pytest.raises(ValueError, match="timeout_s"):
        await transport.execute(
            "COMMAND_A",
            timeout_s=timeout_s,
        )


@pytest.mark.asyncio
async def test_original_mapping_is_copied():
    """Prevent changes to the original response mapping."""
    responses = {"COMMAND_A": ["A1", "A2", "OK COMMAND_A 2"]}
    instance = ReplayTransport(responses)

    responses["COMMAND_A"] = ["MODIFIED"]
    responses.clear()

    await instance.open()

    try:
        records = await instance.execute(
            "COMMAND_A",
            timeout_s=1.0,
        )

        assert list(records.records) == ["A1", "A2"]
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_original_records_are_copied():
    """Prevent changes to the original response records."""
    original = ["A1", "A2", "OK COMMAND_A 2"]
    instance = ReplayTransport({"COMMAND_A": original})

    original[0] = "MODIFIED"
    original.append("A3")

    await instance.open()

    try:
        records = await instance.execute(
            "COMMAND_A",
            timeout_s=1.0,
        )

        assert list(records.records) == ["A1", "A2"]
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_returned_records_are_copied(transport):
    """Prevent callers from modifying internal response records."""
    first = await transport.execute(
        "COMMAND_A",
        timeout_s=1.0,
    )

    with pytest.raises(TypeError):
        first.records[0] = "MODIFIED"

    second = await transport.execute(
        "COMMAND_A",
        timeout_s=1.0,
    )

    assert list(second.records) == ["A1", "A2"]
    assert first is not second


@pytest.mark.asyncio
async def test_response_latency_timeout():
    """Reject responses exceeding the request deadline."""
    instance = ReplayTransport(
        {"COMMAND_A": ["A1"]},
        latency_s=1.0,
    )

    await instance.open()

    try:
        with pytest.raises(TransportTimeoutError):
            await instance.execute(
                "COMMAND_A",
                timeout_s=0.02,
            )
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_incomplete_response_timeout(transport):
    """Time out when response records are missing."""
    with pytest.raises(TransportTimeoutError):
        await transport.execute(
            "INCOMPLETE",
            timeout_s=0.02,
        )


@pytest.mark.asyncio
async def test_transport_reusable_after_timeout(transport):
    """Release exclusive access after a replay timeout."""
    with pytest.raises(TransportTimeoutError):
        await transport.execute(
            "INCOMPLETE",
            timeout_s=0.02,
        )

    records = await transport.execute(
        "COMMAND_A",
        timeout_s=1.0,
    )

    assert list(records.records) == ["A1", "A2"]


@pytest.mark.asyncio
async def test_concurrent_requests_are_serialized(
    transport,
    monkeypatch,
):
    """Allow only one active replay transaction at a time."""
    first_entered = asyncio.Event()
    release_first = asyncio.Event()
    second_entered = asyncio.Event()
    second_started = asyncio.Event()

    call_count = 0

    async def controlled_sleep(delay):
        nonlocal call_count
        call_count += 1

        if call_count == 1:
            first_entered.set()
            await release_first.wait()
        else:
            second_entered.set()

    monkeypatch.setattr(
        "tari_engineering.transport.replay.asyncio.sleep",
        controlled_sleep,
    )

    async def execute_second():
        second_started.set()
        return await transport.execute(
            "COMMAND_B",
            timeout_s=2.0,
        )

    first = asyncio.create_task(
        transport.execute(
            "COMMAND_A",
            timeout_s=2.0,
        )
    )

    second = None

    try:
        await asyncio.wait_for(
            first_entered.wait(),
            timeout=1.0,
        )

        second = asyncio.create_task(execute_second())

        await asyncio.wait_for(
            second_started.wait(),
            timeout=1.0,
        )

        assert not second_entered.is_set()

        release_first.set()

        assert list((await first).records) == ["A1", "A2"]
        assert list((await second).records) == ["B1"]
        assert second_entered.is_set()

    finally:
        release_first.set()

        tasks = [first]

        if second is not None:
            tasks.append(second)

        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_timeout_while_waiting_for_lock(
    transport,
    monkeypatch,
):
    """Include exclusive access waiting in the request deadline."""
    entered = asyncio.Event()
    release = asyncio.Event()

    async def controlled_sleep(delay):
        entered.set()
        await release.wait()

    monkeypatch.setattr(
        "tari_engineering.transport.replay.asyncio.sleep",
        controlled_sleep,
    )

    first = asyncio.create_task(
        transport.execute(
            "COMMAND_A",
            timeout_s=2.0,
        )
    )

    try:
        await asyncio.wait_for(
            entered.wait(),
            timeout=1.0,
        )

        with pytest.raises(TransportTimeoutError):
            await transport.execute(
                "COMMAND_B",
                timeout_s=0.02,
            )

        assert not first.done()

        release.set()

        assert list((await first).records) == ["A1", "A2"]

    finally:
        release.set()

        if not first.done():
            first.cancel()

        await asyncio.gather(
            first,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_cancellation_releases_lock(
    transport,
    monkeypatch,
):
    """Release exclusive access when a replay request is cancelled."""
    entered = asyncio.Event()
    release = asyncio.Event()

    async def controlled_sleep(delay):
        entered.set()
        await release.wait()

    monkeypatch.setattr(
        "tari_engineering.transport.replay.asyncio.sleep",
        controlled_sleep,
    )

    task = asyncio.create_task(
        transport.execute(
            "COMMAND_A",
            timeout_s=2.0,
        )
    )

    try:
        await asyncio.wait_for(
            entered.wait(),
            timeout=1.0,
        )

        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

        release.set()

        records = await transport.execute(
            "COMMAND_B",
            timeout_s=1.0,
        )

        assert list(records.records) == ["B1"]

    finally:
        release.set()

        if not task.done():
            task.cancel()

        await asyncio.gather(
            task,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_terminal_replay_variable_records():
    instance = ReplayTransport(
        {
            "GET_PARAMS": ["PARAMS kpBalance=1", "OK GET_PARAMS 1"],
            "DUMP_EVENTS": ["E,1,1", "L,1,2", "OK DUMP_EVENTS 2"],
            "EVENTS_OFF": ["OK EVENTS_OFF 0"],
            "SET_PARAMS kpBalance=1": ["OK SET_PARAMS 0"],
        }
    )
    await instance.open()
    try:
        for command, expected in (
            ("GET_PARAMS", ("PARAMS kpBalance=1",)),
            ("DUMP_EVENTS", ("E,1,1", "L,1,2")),
            ("EVENTS_OFF", ()),
            ("SET_PARAMS kpBalance=1", ()),
        ):
            result = await instance.execute(command, timeout_s=1.0)
            assert result.records == expected
            assert result.terminal.ok
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_terminal_replay_partial_error_and_recovery():
    instance = ReplayTransport(
        {
            "DUMP_FAST": ["F,1,1", "ERROR DUMP_FAST INTERNAL_ERROR 1"],
            "GET_PARAMS": ["OK GET_PARAMS 0"],
        }
    )
    await instance.open()
    try:
        result = await instance.execute("DUMP_FAST", timeout_s=1.0)
        assert result.records == ("F,1,1",)
        assert result.terminal.error_reason == "INTERNAL_ERROR"
        result = await instance.execute("GET_PARAMS", timeout_s=1.0)
        assert result.terminal.ok
    finally:
        await instance.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "records",
    [
        ["OK WRONG 0"],
        ["OK GET_PARAMS 1"],
        ["ERROR GET_PARAMS INTERNAL_ERROR 1"],
        ["OK GET_PARAMS"],
        ["OK GET_PARAMS 0", "EXTRA"],
        ["OK GET_PARAMS 0", "OK GET_PARAMS 0"],
        ["EVENT E,2,1,1,0,1", "OK GET_PARAMS 0"],
        ["é"],
        ["X" * 1024],
        ["X"] * 4097,
        ["X" * 1023] * 1025,
    ],
)
async def test_terminal_replay_protocol_violation(records):
    instance = ReplayTransport({"GET_PARAMS": records})
    await instance.open()
    try:
        with pytest.raises(TransportCommunicationError):
            await instance.execute("GET_PARAMS", timeout_s=1.0)
    finally:
        await instance.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("records", [[], ["PARAMS kpBalance=1"]])
async def test_terminal_replay_missing_terminal(records):
    instance = ReplayTransport({"GET_PARAMS": records, "EVENTS_OFF": ["OK EVENTS_OFF 0"]})
    await instance.open()
    try:
        with pytest.raises(TransportTimeoutError):
            await instance.execute("GET_PARAMS", timeout_s=0.02)

        result = await instance.execute("EVENTS_OFF", timeout_s=1.0)
        assert result.terminal.ok
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_terminal_replay_closed_and_unknown_command():
    instance = ReplayTransport({})
    with pytest.raises(TransportConnectionError):
        await instance.execute("GET_PARAMS", timeout_s=1.0)
    await instance.open()
    try:
        with pytest.raises(TransportCommunicationError):
            await instance.execute("GET_PARAMS", timeout_s=1.0)
    finally:
        await instance.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["", " GET_PARAMS", "UNKNOWN", "X" * 33])
async def test_terminal_replay_invalid_command(command):
    instance = ReplayTransport({})
    await instance.open()
    try:
        with pytest.raises(ValueError):
            await instance.execute(command, timeout_s=1.0)
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_terminal_replay_timeout_waiting_for_request():
    instance = ReplayTransport(
        {"FIRST": ["DATA", "OK FIRST 1"], "EVENTS_OFF": ["OK EVENTS_OFF 0"]},
        latency_s=0.05,
    )
    await instance.open()
    try:
        first = asyncio.create_task(instance.execute("FIRST", timeout_s=1.0))
        async with asyncio.timeout(1.0):
            while not instance._lock.locked():
                await asyncio.sleep(0)
        with pytest.raises(TransportTimeoutError):
            await instance.execute("EVENTS_OFF", timeout_s=0.01)
        assert list((await first).records) == ["DATA"]
        result = await instance.execute("EVENTS_OFF", timeout_s=1.0)
        assert result.terminal.ok
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_terminal_replay_cancelled_missing_terminal():
    instance = ReplayTransport({"FIRST": ["DATA"], "SECOND": ["OK SECOND 0"]})
    await instance.open()
    try:
        first = asyncio.create_task(instance.execute("FIRST", timeout_s=1.0))
        async with asyncio.timeout(1.0):
            while not instance._lock.locked():
                await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        result = await instance.execute("SECOND", timeout_s=1.0)
        assert result.terminal.ok
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_replay_interleaved_live_events():
    instance = ReplayTransport(
        {
            "DUMP_EVENTS": [
                "EVENT E,1,100,2,0,1",
                "E,1,100,2,0,1",
                "EVENT L,1,3,7",
                "OK DUMP_EVENTS 1",
                "EVENT E,1,200,7,0,1",
            ]
        }
    )
    await instance.open()
    try:
        result = await instance.execute("DUMP_EVENTS", timeout_s=1)
        assert result.records == ("E,1,100,2,0,1",)
        assert result.terminal.ok
        assert await instance.receive_event() == LiveEvent(1, 100, 2, 0, 1)
        assert await instance.receive_event() == LiveEventsLost(1, 3, 7)
        assert await instance.receive_event() == LiveEvent(1, 200, 7, 0, 1)
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_replay_independent_event_wakes_consumer():
    instance = ReplayTransport({})
    await instance.open()
    try:
        task = asyncio.create_task(instance.receive_event())
        await asyncio.sleep(0)
        instance.inject_event("EVENT E,1,100,2,0,1")
        assert await asyncio.wait_for(task, 1) == LiveEvent(1, 100, 2, 0, 1)
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_replay_injection_during_transaction():
    instance = ReplayTransport({"TEST": ["OK TEST 0"]}, latency_s=0.1)
    await instance.open()
    try:
        task = asyncio.create_task(instance.execute("TEST", timeout_s=1))
        async with asyncio.timeout(1):
            while not instance._lock.locked():
                await asyncio.sleep(0)
        instance.inject_event("EVENT L,1,0,1")
        assert await asyncio.wait_for(instance.receive_event(), 1) == LiveEventsLost(1, 0, 1)
        assert (await task).terminal.ok
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_replay_event_queue_overflow():
    instance = ReplayTransport({}, event_queue_capacity=2)
    assert instance.event_queue_stats().capacity == 2
    await instance.open()
    try:
        for sequence in range(5):
            instance.inject_event(f"EVENT E,1,0,{sequence},0,1")
        stats = instance.event_queue_stats()
        assert (stats.received, stats.pending, stats.dropped) == (5, 2, 3)
        assert await instance.receive_event() == LiveEvent(1, 0, 3, 0, 1)
        assert await instance.receive_event() == LiveEvent(1, 0, 4, 0, 1)
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_replay_close_wakes_consumer_and_reopen_resets():
    instance = ReplayTransport({})
    await instance.open()
    task = asyncio.create_task(instance.receive_event())
    await asyncio.sleep(0)
    await instance.close()
    with pytest.raises(TransportConnectionError):
        await asyncio.wait_for(task, 1)
    with pytest.raises(TransportConnectionError):
        instance.inject_event("EVENT L,1,0,1")
    await instance.open()
    instance.inject_event("EVENT L,1,0,1")
    await instance.close()
    await instance.open()
    try:
        assert instance.event_queue_stats().received == 0
        assert instance.event_queue_stats().pending == 0
    finally:
        await instance.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("record", ["DATA", "EVENT E,2,0,0,0,0", "EVENT L,1,0", "EVENT\n"])
async def test_replay_invalid_injected_event(record):
    instance = ReplayTransport({"TEST": ["OK TEST 0"]})
    await instance.open()
    try:
        with pytest.raises(TransportCommunicationError):
            instance.inject_event(record)
        assert instance.event_queue_stats().received == 0
        assert (await instance.execute("TEST", timeout_s=1)).terminal.ok
    finally:
        await instance.close()


@pytest.mark.asyncio
async def test_replay_events_preserved_on_transaction_timeout():
    instance = ReplayTransport({"TEST": ["EVENT L,1,0,1"]})
    await instance.open()
    try:
        with pytest.raises(TransportTimeoutError):
            await instance.execute("TEST", timeout_s=0.02)
        assert await instance.receive_event() == LiveEventsLost(1, 0, 1)
    finally:
        await instance.close()


@pytest.mark.parametrize("capacity", [0, -1, True])
def test_invalid_replay_event_queue_capacity(capacity):
    with pytest.raises(ValueError, match="event_queue_capacity"):
        ReplayTransport({}, event_queue_capacity=capacity)
