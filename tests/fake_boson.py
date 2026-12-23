"""A stand-in for Boson's realtime service, following its public documentation, so that voice can be tested
without a key and without cost. It understands nothing: it plays a tone and calls one tool when asked to "plan".

`python -m tests.fake_boson` starts the whole app against it on port 8010."""

import base64
import json
import math
import threading

from websockets.sync.server import serve


class FakeBoson:
    def __init__(self):
        self.seen, self.auth = [], None
        self.server = serve(self.handle, "127.0.0.1", 0)
        self.url = f"ws://127.0.0.1:{self.server.socket.getsockname()[1]}/v1/realtime"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def handle(self, ws):
        self.auth = ws.request.headers.get("Authorization")
        if self.auth == "Bearer wrong":
            return ws.close(3000, "Invalid API key")
        n, last, called = 0, {}, False
        for raw in ws:
            e = json.loads(raw)
            self.seen.append(e)
            say = lambda **k: ws.send(json.dumps(k))
            if e["type"] == "session.update":
                say(type="session.created", session={"id": "sess_1", "instructions": e["session"]["instructions"]})
            elif e["type"] == "conversation.item.create":
                last = e["item"]
            elif e["type"] == "response.create":
                n += 1
                say(type="response.created", response={"id": f"r{n}", "status": "in_progress"})
                text = last["content"][0]["text"] if last.get("type") == "message" else ""
                if text == "no credit":
                    say(type="error", error={"type": "insufficient_quota", "code": "x", "message": "secret billing detail"})
                    return ws.close(4429)
                if text.startswith("plan") and not called:
                    called = True
                    say(type="response.done", response={"id": f"r{n}", "status": "completed", "output": [
                        {"type": "function_call", "call_id": "c1", "name": "plan_campaign", "executor": "client",
                         "arguments": json.dumps({"product": "running shoes", "audience": "people who run marathons", "budget": 90000})}]})
                    continue
                say(type="response.output_audio_transcript.delta", item_id=f"i{n}", delta=f"Test reply {n}, after a {last.get('type')}.")
                tone = b"".join(int(3000 * math.sin(i * 0.06)).to_bytes(2, "little", signed=True) for i in range(12000))
                say(type="response.output_audio.delta", item_id=f"i{n}", delta=base64.b64encode(tone).decode())
                say(type="response.done", response={"id": f"r{n}", "status": "completed", "output": []})


if __name__ == "__main__":
    import os

    import uvicorn
    os.environ.update(BOSON_URL=FakeBoson().url, BOSON_API_KEY="fake")
    from engine.api import app
    uvicorn.run(app, host="127.0.0.1", port=8010)
