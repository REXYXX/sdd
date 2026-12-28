"""Server-side integration. Only the fixed routes in the service config are callable."""
import asyncio
import json
import os
import urllib.request as http
from urllib.parse import urlsplit
from protocol import check, encode, LIMIT


def lookup(obj, path):
    for part in path.split(".") if path else []:
        obj = obj[part]
    return obj


def bind(template, values):
    if isinstance(template, dict):
        return {k: bind(v, values) for k, v in template.items()}
    if isinstance(template, list):
        return [bind(x, values) for x in template]
    if isinstance(template, str) and template.startswith("$"):
        return lookup(values, template[1:].lstrip("."))
    return template


class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


async def call_mcp(url, headers, name, args, timeout):
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async with httpx.AsyncClient(headers=headers, timeout=timeout, trust_env=False,
                                 follow_redirects=False) as client:
        async with streamable_http_client(url, http_client=client) as (rx, tx, _):
            async with ClientSession(rx, tx) as session:
                await session.initialize()
                reply = await session.call_tool(name, arguments=args)
                check(not reply.isError, "TOOL_FAILED")
                obj = reply.structuredContent
                if obj is None:
                    check(len(reply.content) == 1 and reply.content[0].type == "text")
                    obj = json.loads(reply.content[0].text)
                check(len(encode(obj)) <= LIMIT)
                return obj


def invoke(cfg, action, args):
    route = cfg["routes"][action]
    url = route.get("url") or cfg.get("url")
    dest = urlsplit(url)
    check(not dest.username and not dest.password and dest.hostname and
          (dest.scheme == "https" or (dest.scheme == "http" and
           dest.hostname in ("localhost", "127.0.0.1", "::1"))), "CHECK_ENDPOINT")
    body = bind(route.get("args", "$"), args)
    check(isinstance(body, dict))
    headers = {}
    if cfg.get("token_env"):
        token = os.environ[cfg["token_env"]]
        check(token.strip(), "NO_TOKEN")
        headers["Authorization"] = "Bearer " + token
    timeout = int(cfg.get("timeout", 45))
    if cfg["type"] == "http":
        headers.update({"Content-Type": "application/json",
                        "Idempotency-Key": args["id"] + "-" + action})
        req = http.Request(url, data=encode(body), headers=headers, method="POST")
        if action == "poll":
            req.remove_header("Idempotency-key")
        opener = http.build_opener(http.ProxyHandler({}), NoRedirect())
        with opener.open(req, timeout=timeout) as res:
            raw = res.read(LIMIT + 1)
            check(len(raw) <= LIMIT)
            result = json.loads(raw)
    elif cfg["type"] == "mcp":
        async def request():
            return await asyncio.wait_for(
                call_mcp(url, headers, route["tool"], body, timeout), timeout=timeout)
        result = asyncio.run(request())
    else:
        raise ValueError("unsupported adapter")
    obj = lookup(result, route.get("result_path", ""))
    check(isinstance(obj, dict))
    fields = route.get("fields", cfg.get("fields", {}))
    mapped = {}
    for k in ("state", "ticket", "revision", "answer"):
        try:
            mapped[k] = lookup(obj, fields.get(k, k))
        except KeyError:
            pass
    state = mapped["state"]
    mapped["state"] = route.get("states", cfg.get("states", {})).get(state, state)
    return mapped
