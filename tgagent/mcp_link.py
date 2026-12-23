"""Talking to MCP servers, read-only, through an allow-list.

An MCP server offers tools. Some read (holdings), some act (place an order). A connector
reaches the server only through `call(tool, arguments)`, which refuses any tool, argument
or argument value that the connector's manifest doesn't list. The allow-list is shown on
the consent screen, so what you approve is exactly what the code can do. The language
model never sees these tools: data comes in when you refresh a source, as plain code.

Signing in uses the server's own OAuth login in your browser (PKCE, no password is ever
typed into this tool). The tokens are stored encrypted with this machine's store key.
"""
from __future__ import annotations

import asyncio
import json
import webbrowser
from urllib.parse import urlparse

from . import audit, paths, store


class NotAllowed(Exception):
    """A call outside the connector's read-only allow-list. Its message is the plain refusal."""
    def __init__(self, detail: str):
        from .authority import refuse_call
        super().__init__(refuse_call(detail))


class MCPFailure(Exception):
    pass


def check_call(allow: dict, tool: str, arguments: dict) -> None:
    if tool not in allow:
        raise NotAllowed(f"This source may only call {', '.join(sorted(allow))}, not {tool}.")
    rules = allow[tool]
    for k, v in (arguments or {}).items():
        if k not in rules:
            raise NotAllowed(f"This source may not pass {k} to {tool}.")
        if rules[k] != "*" and v not in rules[k]:
            raise NotAllowed(f"This source may call {tool} only with {k} {' or '.join(map(str, rules[k]))}, not {v!r}.")


def parse_result(result) -> object:
    """Prefer the JSON text the tool returned; fall back to structured content."""
    if getattr(result, "is_error", False) or getattr(result, "isError", False):
        text = " ".join(getattr(c, "text", "") for c in result.content)[:300]
        raise MCPFailure(f"the server returned an error: {text}")
    for c in result.content:
        text = getattr(c, "text", None)
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                continue
    sc = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if sc is not None:
        return sc
    raise MCPFailure("the server's reply wasn't JSON")


def _auth(url: str, on_login_url):
    from mcp.client.oauth import BrowserAuth, FileOAuthStore

    async def open_url(u: str):
        on_login_url(u)
        webbrowser.open(u)

    return BrowserAuth("TeckGrow Local Agents",
                       store=FileOAuthStore(paths.OAUTH, encryption_key=store.key()),
                       open_url=open_url)


async def _run(server, allow: dict, fetch, report, conn_id: str, auth=None) -> tuple[dict, list[str]]:
    from mcp import Client

    calls: list[str] = []
    async with Client(server, auth=auth) as client:
        listed = {t.name for t in (await client.list_tools()).tools}
        missing = [t for t in allow if t not in listed]
        if missing:
            raise MCPFailure(f"the server doesn't offer {', '.join(missing)}; its tools may have changed")

        async def call(tool: str, arguments: dict | None = None):
            check_call(allow, tool, arguments or {})
            calls.append(f"{tool}({', '.join(f'{k}={v}' for k, v in (arguments or {}).items())})")
            audit.log("mcp_call", connection=conn_id, tool=tool, arguments=arguments or {})
            return parse_result(await client.call_tool(tool, arguments or {}))

        records = await fetch(call, report)
    return records, calls


def fetch(manifest: dict, module, conn: dict, report=lambda m, f=None: None, server=None) -> tuple[dict, list[str]]:
    """Run a connector's fetch() against its MCP server. `server` overrides the URL (tests use a
    local stdio server); otherwise the manifest's https URL, on a declared host, with OAuth."""
    mcp = manifest["mcp"]
    auth = None
    if server is None:
        server = mcp["url"]
        if urlparse(server).scheme != "https" or urlparse(server).hostname not in mcp.get("hosts", []):
            raise NotAllowed("This source may connect only to the server address its package declares.")

        def on_login_url(u):
            report("Log in on the page that just opened in your browser. This continues when you're done. "
                   "If no page opened, open this link: " + u, None)

        auth = _auth(server, on_login_url)
    try:
        return asyncio.run(_run(server, mcp["allow"], module.fetch, report, conn["id"], auth))
    except BaseExceptionGroup as eg:          # the MCP client's task group wraps errors: surface the real one
        raise _leaf(eg) from None


def _leaf(e: BaseException) -> BaseException:
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        ours = [x for x in e.exceptions if isinstance(x, (NotAllowed, MCPFailure))]
        e = ours[0] if ours else e.exceptions[0]
    return e


def forget_login(manifest: dict) -> None:
    """Delete (and ask the server to revoke) the stored sign-in for this connector's server."""
    mcp = manifest.get("mcp") or {}
    if not mcp.get("url") or not paths.OAUTH.exists():
        return

    async def run():
        auth = _auth(mcp["url"], lambda u: None)
        await auth.for_server(mcp["url"]).delete_tokens(revoke=True)

    try:
        asyncio.run(run())
    except Exception as e:                 # revoking is best effort; the local copy is what we control
        audit.log("mcp_logout_failed", server=mcp["url"], error=type(e).__name__)
