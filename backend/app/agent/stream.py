import json
import logging
from langchain_core.runnables import RunnableConfig


def tool_status(result):
    if getattr(result, "status", None) == "error":
        return "failed"
    result = getattr(result, "content", result)
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            return "unknown"
    if not isinstance(result, dict):
        return "failed"
    if result.get("found") is False:
        return "empty"
    if result.get("error"):
        return "failed"
    if result.get("count") == 0:
        return "empty"
    return "complete"


def tool_end(run_id, name, status):
    data = {"id": str(run_id), "tool": name, "status": status}
    return f"event: thinking_end\ndata: {json.dumps(data)}\n\n"


async def streaming(
    graph,
    payload: dict,
    config: RunnableConfig,
    evaluation_dict: dict,
):
    total_usage = {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
    }

    pending = {}
    try:
        async for event in graph.astream_events(payload, config=config, version="v2"):
            kind = event["event"]

            if kind == "on_chat_model_stream":
                if event.get("metadata", {}).get("langgraph_node") == "compressor":
                    continue
                chunk = event["data"]["chunk"]
                if chunk.text:
                    yield f"event: message\ndata: {json.dumps({'text': str(chunk.text)})}\n\n"

            elif kind == "on_tool_start":
                tool_args = event["data"]["input"]
                tool_name = event["name"]
                run_id = str(event["run_id"])
                pending[run_id] = tool_name
                data = {"id": run_id, "tool": tool_name, "args": tool_args}
                yield f"event: thinking_start\ndata: {json.dumps(data)}\n\n"

            elif kind in ("on_tool_end", "on_tool_error"):
                run_id = str(event["run_id"])
                name = pending.pop(run_id, event["name"])
                status = "failed" if kind == "on_tool_error" else tool_status(event["data"].get("output"))
                yield tool_end(run_id, name, status)

            elif kind == "on_chain_end" and event["name"] == "tools":
                # A caught tool exception can leave a start event without an end.
                for run_id, name in pending.items():
                    yield tool_end(run_id, name, "failed")
                pending.clear()

            elif kind == "on_chat_model_end":
                output = event["data"].get("output")
                usage = getattr(output, "usage_metadata", None)
                if usage:
                    total_usage["input_tokens"] += usage.get("input_tokens", 0)
                    total_usage["output_tokens"] += usage.get("output_tokens", 0)
                    total_usage["total_tokens"] += usage.get("total_tokens", 0)

        # Report compression state after the final graph event.
        final_state = await graph.aget_state(config)
        is_compressed = False
        if final_state and isinstance(final_state.values, dict):
            is_compressed = final_state.values.get("is_compressed", False)

        # Yield a event carrying the final usage & state metadata
        yield f"event: metadata\ndata: {json.dumps({'usage_metadata': total_usage, 'is_compressed': is_compressed})}\n\n"

    except Exception as exc:
        logging.getLogger(__name__).error("Answer stream failed (%s)", type(exc).__name__)
        yield "event: error\ndata: " + json.dumps({"error": "Could not complete the answer. Please retry."}) + "\n\n"
