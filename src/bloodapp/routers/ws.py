"""WebSocket: live risk and request updates. Connect to /ws?token=<access token>."""
from __future__ import annotations

import asyncio

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..db import SessionLocal
from ..models import Role, User
from ..realtime import hub
from ..security import decode_token

router = APIRouter()


@router.websocket("/ws")
async def ws(websocket: WebSocket, token: str):
    try:
        payload = decode_token(token)
    except jwt.PyJWTError:
        await websocket.close(code=4401)
        return
    with SessionLocal() as db:
        user = db.get(User, payload["sub"])
        if user is None or not user.is_active or user.deleted_at is not None:
            await websocket.close(code=4401)
            return
        channels = [f"user:{user.id}"]
        if user.role == Role.staff and user.bank_id:
            channels.append(f"bank:{user.bank_id}")
        if user.role == Role.admin:
            channels.append("admin")
    await websocket.accept()
    q = hub.subscribe(channels)
    await websocket.send_json({"event": "hello", "channels": channels})
    try:
        while True:
            recv = asyncio.ensure_future(websocket.receive_text())
            send = asyncio.ensure_future(q.get())
            done, pending = await asyncio.wait({recv, send}, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            if send in done:
                await websocket.send_text(send.result())
            if recv in done:
                recv.result()  # raises WebSocketDisconnect when the client leaves; pings are ignored
    except WebSocketDisconnect:
        pass
    finally:
        hub.unsubscribe(q)
