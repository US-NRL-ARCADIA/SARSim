"""Exercise the event cursor across a slow write, mission reset, and idle disconnect."""
import asyncio
from unittest.mock import AsyncMock

from src.api.server import events_stream
from src.api.state import reset_engine
from src.core.events import EventType


def test_stream_keeps_events_appended_during_send_and_follows_reset() -> None:
    async def run() -> None:
        engine = reset_engine()
        engine.log_event(EventType.ACTION_COMPLETED, "before subscription")
        socket = AsyncMock()
        socket.accept.side_effect = lambda: engine.log_event(EventType.ACTION_COMPLETED, "first")
        messages = []

        async def send(event: dict) -> None:
            messages.append(event["message"])
            if event["message"] == "first":
                engine.log_event(EventType.ACTION_COMPLETED, "during write")
            elif event["message"] == "during write":
                reset_engine().log_event(EventType.ACTION_COMPLETED, "new mission")

        async def receive() -> dict:
            if messages == ["first", "during write", "new mission"]:
                return {"type": "websocket.disconnect"}
            await asyncio.sleep(1)
            return {"type": "websocket.receive", "text": ""}

        socket.send_json.side_effect = send
        socket.receive.side_effect = receive
        await asyncio.wait_for(events_stream(socket), timeout=2)
        assert messages == ["first", "during write", "new mission"]

    try:
        asyncio.run(run())
    finally:
        reset_engine()


def test_stream_handles_bounded_event_buffer_trimming() -> None:
    async def run() -> None:
        engine = reset_engine()
        engine.max_events = 2
        socket = AsyncMock()

        def on_accept() -> None:
            for idx in range(4):
                engine.log_event(EventType.ACTION_COMPLETED, f"msg-{idx}")

        socket.accept.side_effect = on_accept
        messages: list[str] = []

        async def send(event: dict) -> None:
            messages.append(event["message"])

        async def receive() -> dict:
            if messages == ["msg-2", "msg-3"]:
                return {"type": "websocket.disconnect"}
            await asyncio.sleep(1)
            return {"type": "websocket.receive", "text": ""}

        socket.send_json.side_effect = send
        socket.receive.side_effect = receive
        await asyncio.wait_for(events_stream(socket), timeout=2)
        assert messages == ["msg-2", "msg-3"]

    try:
        asyncio.run(run())
    finally:
        reset_engine()
