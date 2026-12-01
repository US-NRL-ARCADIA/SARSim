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
