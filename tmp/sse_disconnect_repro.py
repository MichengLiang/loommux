"""最小复现：SSE 客户端在还有积压时断开，服务端是否报错。用法：python sse_disconnect_repro.py native|starlette"""
import json, sys
import anyio, httpx, uvicorn
from fastapi import FastAPI
from fastapi.sse import EventSourceResponse as Native, ServerSentEvent
from httpx_sse import aconnect_sse
from sse_starlette import EventSourceResponse as Starlette

app = FastAPI()

@app.get("/native", response_class=Native)
async def native():
    for number in range(200):
        yield ServerSentEvent(id=str(number), data={"n": number})

@app.get("/starlette")
async def starlette():
    async def events():
        for number in range(200):
            yield {"id": str(number), "data": json.dumps({"n": number})}
    return Starlette(events())

async def main(path):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(server.serve)
        while not server.started:
            await anyio.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            async with aconnect_sse(client, "GET", path) as source:
                async for event in source.aiter_sse():
                    print("client read", event.id, "then disconnects")
                    break
        await anyio.sleep(0.5)
        server.should_exit = True

anyio.run(main, "/" + sys.argv[1])
