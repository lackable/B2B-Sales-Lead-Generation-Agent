"""WebSocket endpoint: /ws/visualizer (live agent state graph).

The handshake requires a valid session cookie and an allowed ``Origin``; a
failure closes the socket with code 1008 (policy violation).
"""

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from leadgen.api.state import visualizer_broker
from leadgen.auth.dependencies import authenticate_websocket, get_auth_service
from leadgen.auth.service import AuthService

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/visualizer")
async def ws_visualizer(websocket: WebSocket, service: AuthService = Depends(get_auth_service)):
    """Stream live Shortlister JSONL telemetry to every connected browser."""
    if await authenticate_websocket(websocket, service) is None:
        return
    client_queue = visualizer_broker.subscribe()
    try:
        while True:
            try:
                payload = await asyncio.wait_for(client_queue.get(), timeout=25.0)
                await websocket.send_json(payload)
            except asyncio.TimeoutError:
                await websocket.send_json({
                    "stream_version": "1.0",
                    "type": "keepalive",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        visualizer_broker.unsubscribe(client_queue)
