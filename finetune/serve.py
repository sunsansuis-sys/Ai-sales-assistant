"""OpenAI chat subset used by the sales RAG service. Loopback only."""
import argparse
import json
import re
from threading import Thread
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from runtime import configure, name


class Message(BaseModel):
    role: Literal['system', 'user', 'assistant', 'tool']
    content: str | None = Field(default=None, max_length=16000)
    tool_calls: list[dict] | None = Field(default=None, max_length=1)
    tool_call_id: str | None = Field(default=None, max_length=128)


class Request(BaseModel):
    model: str
    messages: list[Message] = Field(min_length=1, max_length=20)
    max_tokens: int = Field(256, ge=1, le=512)
    stream: bool = False
    tools: list[dict] | None = Field(default=None,min_length=1,max_length=5)
    tool_choice: Literal['auto'] = 'auto'


def extract_call(answer, tools):
    from app.services.sales_tools import decode
    m = re.fullmatch(r'\s*<tool_call>\s*(.*?)\s*</tool_call>\s*',answer,re.S)
    try:
        data = decode(m[1] if m else answer)
        if (set(data) != {'name','arguments'} or not isinstance(data['arguments'],dict)
                or data['name'] not in {t['function']['name'] for t in tools}):
            return None
        return dict(type='function',id='call_local_1',function=dict(
            name=data['name'],arguments=json.dumps(data['arguments'],ensure_ascii=False)))
    except (ValueError,TypeError,RecursionError):
        return None


def create_app(model, run):
    app = FastAPI(title='Local Qwen QLoRA', docs_url=None, redoc_url=None)

    @app.get('/health')
    def health():
        return {'adapter': run}

    @app.post('/v1/chat/completions')
    def complete(req: Request):
        if req.model != run:
            raise HTTPException(404, 'adapter not loaded')
        messages = [m.model_dump(exclude_none=True) for m in req.messages]
        routing = bool(req.tools or any(m.role=='tool' or m.tool_calls for m in req.messages))
        if routing:
            from app.services.sales_tools import schemas,decode
            if req.stream or (req.tools and req.tools!=schemas()):
                raise HTTPException(422,'Unsupported tool request')
            try:
                for msg in messages:
                    for tool in msg.get('tool_calls',[]):
                        fn = tool['function']
                        fn['arguments'] = decode(fn['arguments'])
            except (ValueError,KeyError,TypeError,RecursionError):
                raise HTTPException(422,'Invalid tool history') from None
        if any(not m.get('content') and not m.get('tool_calls') for m in messages):
            raise HTTPException(422,'Missing content')
        if len(model.prompt(messages,tools=req.tools)) > 3072:
            raise HTTPException(422, 'prompt exceeds local token budget')
        if not req.stream:
            answer = model.generate(messages, req.max_tokens,adapter=not routing,tools=req.tools)
            if req.tools:
                call = extract_call(answer,req.tools)
                if call:
                    return dict(model=run,object='chat.completion',choices=[dict(index=0,
                        message=dict(role='assistant',content=None,tool_calls=[call]),finish_reason='tool_calls')])
            return dict(model=run, object='chat.completion',
                        choices=[dict(index=0, message=dict(role='assistant', content=answer), finish_reason='stop')])

        def stream():
            from transformers import TextIteratorStreamer
            streamer = TextIteratorStreamer(model.tokenizer, skip_prompt=True, skip_special_tokens=True)
            failed = []

            def generate():
                try:
                    model.generate(messages, req.max_tokens, streamer=streamer)
                except Exception:
                    failed.append(True)
                    streamer.end()

            worker = Thread(target=generate, daemon=True)
            worker.start()
            for part in streamer:
                if part:
                    chunk = dict(model=run, object='chat.completion.chunk',
                                 choices=[dict(index=0, delta=dict(content=part), finish_reason=None)])
                    yield 'data: ' + json.dumps(chunk, ensure_ascii=False) + '\n\n'
            worker.join()
            if failed:
                yield 'data: {"error":{"message":"local generation failed"}}\n\n'
            yield 'data: [DONE]\n\n'

        return StreamingResponse(stream(), media_type='text/event-stream')

    return app


if __name__ == '__main__':
    import uvicorn
    from inference import LocalModel
    parser = argparse.ArgumentParser()
    parser.add_argument('run', type=name)
    args = parser.parse_args()
    configure()
    uvicorn.run(create_app(LocalModel(args.run), args.run), host='127.0.0.1', port=8016, access_log=False)
