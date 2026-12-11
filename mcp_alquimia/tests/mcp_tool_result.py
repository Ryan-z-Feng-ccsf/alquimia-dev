"""Parse MCP tool results, shared by pytest and the container smoke script."""

import json


def payload(result) -> dict:
    """Parse a successful tool result's single compact JSON text block.

    Args:
        result: CallToolResult returned by an MCP client.

    Returns:
        dict: The parsed JSON payload.

    Raises:
        AssertionError: The tool failed, sent structured content, sent other than one
            text block, or sent JSON that is not compact.
    """
    assert not result.is_error, result
    assert result.structured_content is None, "results are sent as text only"
    text, = (block.text for block in result.content)
    parsed = json.loads(text)
    assert text == json.dumps(parsed, separators=(",", ":")), "not compact JSON"
    return parsed
