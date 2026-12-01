from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
import subprocess
from mute_state import set_mic_muted, set_voice_muted, read_mute_state

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"]
)

connected_clients = []
current_state = {"status": "idle"}
_persisted = read_mute_state()
mute_state = {"mic": _persisted.get("mic", False), "voice": _persisted.get("voice", False)}


async def _broadcast(payload: dict):
    for client in connected_clients[:]:
        try:
            await client.send_json(payload)
        except Exception:
            if client in connected_clients:
                connected_clients.remove(client)

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    connected_clients.append(websocket)
    print("[Visual client connected]")
    try:
        await websocket.send_json({"type": "status", "state": current_state["status"]})
        await websocket.send_json({"type": "mute", "mic": mute_state["mic"], "voice": mute_state["voice"]})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in connected_clients:
            connected_clients.remove(websocket)
        print("[Visual client disconnected]")

@app.post("/transcript")
async def update_transcript(data: dict):
    await _broadcast({"type": "transcript", "text": data.get("text", "")})
    return {"ok": True}

@app.get("/status")
def get_status():
    return current_state

@app.post("/state")
async def update_state(data: dict):
    current_state["status"] = data.get("state", "idle")
    await _broadcast({"type": "status", "state": current_state["status"]})
    return {"ok": True}

@app.post("/mute/mic")
async def toggle_mic_mute():
    mute_state["mic"] = not mute_state["mic"]
    set_mic_muted(mute_state["mic"])  # writes to shared file read by main.py process
    await _broadcast({"type": "mute", "mic": mute_state["mic"], "voice": mute_state["voice"]})
    return {"ok": True, "mic": mute_state["mic"]}


@app.post("/mute/voice")
async def toggle_voice_mute():
    mute_state["voice"] = not mute_state["voice"]
    set_voice_muted(mute_state["voice"])  # writes to shared file read by main.py process
    if mute_state["voice"]:
        subprocess.run(["pkill", "-x", "say"], check=False)  # kill mid-sentence speech immediately
    await _broadcast({"type": "mute", "mic": mute_state["mic"], "voice": mute_state["voice"]})
    return {"ok": True, "voice": mute_state["voice"]}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")