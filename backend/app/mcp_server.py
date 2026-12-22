"""Standalone MCP stdio server. Keep it under app so the Docker scripts mount cannot hide it."""
import asyncio
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from app.services.mcp_contract import NAME, DESCRIPTIONS, EXAMPLES, dispatch, input_type, output_type

# The API sets this per child process. Independent local calculators have no database access.
enabled = set(os.environ.get('AIWXCHAT_MCP_TOOLS', ','.join(DESCRIPTIONS)).split(',')) & DESCRIPTIONS.keys()
server = Server(NAME, version='1.0.0')


@server.list_tools()
async def tools():
    return [types.Tool(
        name=name, description=desc+' 示例：'+EXAMPLES[name]['question'],
        inputSchema=input_type(name).model_json_schema(),
        outputSchema=output_type(name).model_json_schema(),
        annotations=types.ToolAnnotations(readOnlyHint=True,destructiveHint=False,
                                          idempotentHint=True,openWorldHint=False),
    ) for name,desc in DESCRIPTIONS.items() if name in enabled]


# Pydantic checks the exact schema inside dispatch. Never echo invalid arguments.
@server.call_tool(validate_input=False)
async def call(name, arguments):
    try:
        if name not in enabled:
            raise ValueError('not authorized')
        return dispatch(name,arguments)
    except (ValueError,ArithmeticError):
        code = 'rejected'
        error = '请核对工具名、单项问题和完整计算条件，移除个人信息。'
    except Exception:
        code = 'unavailable'
        error = '销售工具暂不可用。'
    return types.CallToolResult(isError=True,_meta={'aiwxchat/error':code},
                                content=[types.TextContent(type='text',text=error)])


async def main():
    async with stdio_server() as (reader,writer):
        await server.run(reader,writer,server.create_initialization_options())


def run():
    asyncio.run(main())


if __name__=='__main__':
    run()
