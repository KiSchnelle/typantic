"""MCP's answer to one message, in both of its forms, apart from how it came.

A request whose ``params._meta`` holds MCP's protocol version is answered in
MCP's form of 2026-07-28, any other in its older form, that of the handshake
(2024-11-05 to 2025-11-25); nothing is kept between requests. The tools
are known here by themselves (``ai_tools``). A call of a tool is not answered
here: ``Handling`` gives it back to be passed on, and makes its result once it
is answered.

``mcp NAME`` reads a message from a line of its input and writes each answer
as a line; the server reads one from a request's body at an AI program's
address and writes each answer as the body of its own. There, a request's
headers are held to its message as MCP's form asks (``Handling.take``); the
command gives none. The module imports the standard library, pydantic, the
package's names and ``ai_tools``, and nothing else.
"""

import base64
import binascii
import functools
import json
import math
import re
import traceback
from collections.abc import Mapping, Sequence
from typing import Final, NamedTuple, NoReturn

from pydantic import JsonValue

from .._names import PACKAGE
from .ai_tools import TOOLS, named

VERSION: Final = "2026-07-28"
"""The version of MCP's form a request in its envelope is answered in."""

HANDSHAKE: Final = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
"""The versions of the older form; an ``initialize`` that asks another gets the
last."""

PROTOCOL: Final = "io.modelcontextprotocol/protocolVersion"
"""The key of ``params._meta`` that names the version of a request's form."""

CAPABILITIES: Final = "io.modelcontextprotocol/clientCapabilities"
"""The key of ``params._meta`` that holds what the AI program can do."""

SERVER_INFO: Final = "io.modelcontextprotocol/serverInfo"
"""The key of a result's ``_meta`` that names the package and its version."""

CANCELLED: Final = "notifications/cancelled"
"""The notification whose ``params.requestId`` names a call whose answer is not
written."""

MOST: Final = 512
"""The most characters of the introduction that lists the tools' names."""

PARSE_ERROR: Final = -32700
"""JSON-RPC's code for a message that is no JSON."""

INVALID_REQUEST: Final = -32600
"""JSON-RPC's code for a message that is no request."""

METHOD_NOT_FOUND: Final = -32601
"""JSON-RPC's code for a method that is not answered."""

INVALID_PARAMS: Final = -32602
"""JSON-RPC's code for a request's parameters that are refused."""

INTERNAL_ERROR: Final = -32603
"""JSON-RPC's code for a fault of the answerer's own."""

UNSUPPORTED_VERSION: Final = -32022
"""MCP's code for a version of its form that is not answered."""

HEADER_MISMATCH: Final = -32020
"""MCP's code for a request whose headers do not match its message."""

VERSION_HEADER: Final = (
    f"the MCP-Protocol-Version header does not match params._meta's {PROTOCOL}"
)
"""Why a request whose ``MCP-Protocol-Version`` does not match its form is refused."""

METHOD_HEADER: Final = "the Mcp-Method header does not match the request's method"
"""Why a request whose ``Mcp-Method`` is not its method is refused."""

NAME_HEADER: Final = "the Mcp-Name header does not match params.name"
"""Why a call whose ``Mcp-Name`` is not its tool's name is refused."""

_ENCODED: Final = re.compile(r"=\?base64\?(.*)\?=", re.DOTALL)
"""A header's value outside ASCII, as MCP sends it: base64 of its UTF-8."""

ENVELOPE: Final = f"params._meta must carry {PROTOCOL} and {CAPABILITIES}"
"""Why a request in MCP's form of 2026-07-28 without its whole envelope is
refused."""

INTRODUCTION: Final = (
    "Runs the command-line tools installed here ({tools}) as jobs on this "
    "person's own job server, and reads their state, logs, results and files. "
    "These are not CI jobs. Start with list_commands, then describe_command. "
    "launch_job answers at once; follow the job with get_job and wait_seconds 30. "
    "Give each launch its own key; repeat one that got no answer with the same "
    "key. Your launches are listed as launched by {caller}; you stop only those."
)
"""What an AI program reads first, with the tools' names and the caller's.

It names the caller once: with a name of 64 characters and the tools counted
(``9999 are installed now``) it is 511 characters, within ``MOST``."""

NONE_INSTALLED: Final = "none is installed now"
"""What the introduction's brackets read where no tool is installed."""

type Message = dict[str, JsonValue]
"""A JSON-RPC message, as it is written."""


class Told(NamedTuple):
    """What a call answers the AI: a text, and a result's data or a refusal."""

    text: str
    data: JsonValue
    refused: bool


class Answer(NamedTuple):
    """A result or an error to write, and its form.

    ``modern`` is True for MCP's form of 2026-07-28, False for the older one,
    and None where no form is known: a message that is no JSON, or no request.
    """

    message: Message
    modern: bool | None


class Passed(NamedTuple):
    """A call of a tool to pass on: its request's id, its tool, its arguments, its form.

    ``modern`` says it is answered in MCP's form of 2026-07-28.
    """

    rid: JsonValue
    tool: str
    arguments: dict[str, JsonValue]
    modern: bool


class Notified(NamedTuple):
    """A notification, which ``mcp NAME`` reads for a call that is cancelled."""

    message: Message


def introduction(names: Sequence[str], caller: str) -> str:
    """What an AI program reads first: the tools installed and who it is.

    The tools' names are listed while the whole text stays within ``MOST``
    characters, and the rest are counted (``imgtool, formtool and 3 more``);
    where not even the first fits, the brackets count the tools alone.
    """
    if not names:
        return INTRODUCTION.format(tools=NONE_INSTALLED, caller=caller)
    for listed in range(len(names), 0, -1):
        shown = ", ".join(names[:listed])
        if listed < len(names):
            shown += f" and {len(names) - listed} more"
        text = INTRODUCTION.format(tools=shown, caller=caller)
        if len(text) <= MOST:
            return text
    counted = "1 is" if len(names) == 1 else f"{len(names)} are"
    return INTRODUCTION.format(tools=f"{counted} installed now", caller=caller)


def described() -> list[JsonValue]:
    """The tools as both forms of MCP list them, in their order.

    Each has its name, title, description, its arguments' JSON Schema as
    ``inputSchema`` and its hints as ``annotations``, and no output schema.
    """
    return [
        {
            "name": tool.name,
            "title": tool.title,
            "description": tool.description,
            "inputSchema": tool.arguments.model_json_schema(),
            "annotations": dict(tool.hints),
        }
        for tool in TOOLS
    ]


def loads(data: bytes) -> JsonValue:
    """A JSON document from UTF-8 bytes.

    Raises:
        ValueError: The bytes are no UTF-8, or no JSON: ``NaN``, the
            infinities, a number beyond a float's range (``1e400``, which
            would be written back as ``Infinity``), an object with a duplicate
            key, an integer of more than 4,300 digits, or a document nested
            too deep to read.
    """
    try:
        found: JsonValue = json.loads(
            data.decode("utf-8"),
            parse_constant=_constant,
            parse_float=_finite,
            object_pairs_hook=_once,
        )
    except RecursionError:
        msg = "the document is nested too deep"
        raise ValueError(msg) from None
    return found


def dumps(message: Message) -> bytes:
    r"""A message as compact JSON, every character beyond ASCII escaped.

    A lone surrogate a message holds is written as its escape (``\ud800``),
    as it came.
    """
    return json.dumps(message, separators=(",", ":")).encode("ascii")


def unparsed() -> Answer:
    """The answer to a message that is no JSON: a parse error, without an id."""
    return Answer(_error(None, PARSE_ERROR, "Parse error"), None)


def fault(rid: JsonValue) -> Message:
    """A request's answer where a fault of the answerer's own stopped it."""
    return _error(rid, INTERNAL_ERROR, "Internal error")


class Handling:
    """MCP's answers to one AI program's messages.

    ``version`` is the package's, ``names`` the installed tools' names, sorted
    and once each, and ``caller`` the AI program's name, which the
    introduction names. The tools' list is ``tools`` where it is given, so that
    whoever makes many takes one list made once; else it is made here.
    """

    def __init__(
        self,
        version: str,
        names: Sequence[str],
        caller: str,
        *,
        tools: list[JsonValue] | None = None,
    ) -> None:
        """Take the version, the tools' names, the caller, and the tools' list."""
        self.version = version
        self.names = names
        self.caller = caller
        self.tools = described() if tools is None else tools

    @functools.cached_property
    def introduction(self) -> str:
        """What the AI program reads first, made where it is first asked for."""
        return introduction(self.names, self.caller)

    def take(
        self, message: JsonValue, headers: Mapping[str, str] | None = None
    ) -> Answer | Passed | Notified | None:
        """What a message asks for: an answer, a call to pass on, or nothing.

        A notification is given back to be read, and an answer from the AI
        program is None. A request's ``params`` of null is read as none given,
        and one that is no object is refused. A fault while a request is
        handled answers ``Internal error``, with the traceback on standard
        error. ``headers``, by their
        lower-cased names, are a request's at an address, held to its message
        as its form asks; None passes over the rules on headers.
        """
        if not isinstance(message, dict):
            return Answer(_error(None, INVALID_REQUEST, "Invalid Request"), None)
        refused = _invalid(message)
        if refused is not None:
            return Answer(refused, None)
        if "id" not in message:
            return Notified(message)
        method = message.get("method")
        if not isinstance(method, str):
            return None
        rid = message["id"]
        asked = message.get("params")
        if asked is None:
            asked = {}
        elif not isinstance(asked, dict):
            return Answer(
                _error(rid, INVALID_PARAMS, "params must be an object"),
                None,
            )
        return self._answered(rid, method, asked, headers)

    def _answered(
        self,
        rid: JsonValue,
        method: str,
        asked: dict[str, JsonValue],
        headers: Mapping[str, str] | None,
    ) -> Answer | Passed:
        """Answer a validated request, catching any internal fault."""
        meta = _envelope(asked)
        try:
            return self._requested(rid, method, asked, meta, headers)
        except Exception:  # noqa: BLE001 - one request's fault, told; the next is read
            traceback.print_exc()
            return Answer(fault(rid), meta is not None)

    def result(self, rid: JsonValue, told: Told, *, modern: bool) -> Message:
        """A call's answer as MCP's result of ``tools/call``, in its form."""
        result = _result(told)
        return _answer(rid, self._complete(result) if modern else result)

    def _requested(
        self,
        rid: JsonValue,
        method: str,
        params: dict[str, JsonValue],
        meta: dict[str, JsonValue] | None,
        headers: Mapping[str, str] | None,
    ) -> Answer | Passed:
        """A request's answer in the form its envelope asks for, or its call."""
        if meta is not None:
            return self._modern(rid, method, params, meta, headers)
        return self._older(rid, method, params, headers)

    def _modern(
        self,
        rid: JsonValue,
        method: str,
        params: dict[str, JsonValue],
        meta: dict[str, JsonValue],
        headers: Mapping[str, str] | None,
    ) -> Answer | Passed:
        """A request's answer in MCP's form of 2026-07-28, or its call.

        At an address its version's header must be ``_meta``'s version, and
        ``Mcp-Method`` and ``Mcp-Name``, where sent, its method and its tool.
        """
        if CAPABILITIES not in meta:
            return Answer(_error(rid, INVALID_PARAMS, ENVELOPE), modern=True)
        if headers is not None:
            sent = headers.get("mcp-protocol-version")
            mismatch = (
                VERSION_HEADER
                if sent is None or sent != meta[PROTOCOL]
                else _unnamed(method, params, headers)
            )
            if mismatch is not None:
                return Answer(_error(rid, HEADER_MISMATCH, mismatch), modern=True)
        if meta[PROTOCOL] != VERSION:
            data: JsonValue = {"supported": [VERSION], "requested": meta[PROTOCOL]}
            refused = _error(
                rid, UNSUPPORTED_VERSION, "Unsupported protocol version", data
            )
            return Answer(refused, modern=True)
        if method == "tools/call":
            return self._call(rid, params, modern=True)
        if method == "server/discover":
            found: Message = {
                "supportedVersions": [VERSION],
                "capabilities": {"tools": {}},
                "instructions": self.introduction,
                "ttlMs": 0,
                "cacheScope": "private",
            }
        elif method == "tools/list":
            found = {"tools": self.tools, "ttlMs": 60_000, "cacheScope": "private"}
        elif method == "ping":
            found = {}
        else:
            return Answer(_unknown(rid, method), modern=True)
        return Answer(_answer(rid, self._complete(found)), modern=True)

    def _older(
        self,
        rid: JsonValue,
        method: str,
        params: dict[str, JsonValue],
        headers: Mapping[str, str] | None,
    ) -> Answer | Passed:
        """A request's answer in the older form, or its call.

        At an address a version's header, where sent, must name a version of
        the handshake, and ``Mcp-Method`` and ``Mcp-Name``, where sent, its
        method and its tool.
        """
        if headers is not None:
            refused = _older_headers(rid, method, params, headers)
            if refused is not None:
                return Answer(refused, modern=False)
        if method == "tools/call":
            return self._call(rid, params, modern=False)
        if method == "initialize":
            asked = params.get("protocolVersion")
            found: Message = {
                "protocolVersion": asked if asked in HANDSHAKE else HANDSHAKE[-1],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": self._info(),
                "instructions": self.introduction,
            }
        elif method == "tools/list":
            found = {"tools": self.tools}
        elif method == "ping":
            found = {}
        else:
            return Answer(_unknown(rid, method), modern=False)
        return Answer(_answer(rid, found), modern=False)

    def _info(self) -> JsonValue:
        """The package's name and version, as MCP names a server."""
        return {"name": PACKAGE, "version": self.version}

    def _complete(self, result: Message) -> Message:
        """A result in MCP's form of 2026-07-28: complete, with who answered it."""
        return {
            **result,
            "resultType": "complete",
            "_meta": {SERVER_INFO: self._info()},
        }

    def _call(
        self, rid: JsonValue, params: dict[str, JsonValue], *, modern: bool
    ) -> Answer | Passed:
        """A call of a tool to pass on; why not, where not.

        The tool must be one of the tools and its arguments an object, ``{}``
        where none are given; the server reads them.
        """
        name = params.get("name")
        if not isinstance(name, str) or named(name) is None:
            told = name if isinstance(name, str) else json.dumps(name)
            return Answer(_error(rid, INVALID_PARAMS, f"Unknown tool: {told}"), modern)
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            refused = _error(rid, INVALID_PARAMS, "arguments must be an object")
            return Answer(refused, modern)
        return Passed(rid, name, arguments, modern)


def _older_headers(
    rid: JsonValue,
    method: str,
    params: dict[str, JsonValue],
    headers: Mapping[str, str],
) -> Message | None:
    """The error of an older request whose headers do not match it; else None.

    A version's header of the newer form does not match; one of no form
    answered names the handshake's versions.
    """
    sent = headers.get("mcp-protocol-version")
    if sent == VERSION:
        return _error(rid, HEADER_MISMATCH, VERSION_HEADER)
    if sent is not None and sent not in HANDSHAKE:
        data: JsonValue = {"supported": list(HANDSHAKE), "requested": sent}
        return _error(rid, UNSUPPORTED_VERSION, "Unsupported protocol version", data)
    mismatch = _unnamed(method, params, headers)
    return None if mismatch is None else _error(rid, HEADER_MISMATCH, mismatch)


def _unnamed(
    method: str, params: dict[str, JsonValue], headers: Mapping[str, str]
) -> str | None:
    """Why ``Mcp-Method`` or, for a call, ``Mcp-Name`` does not match; else None.

    Each is compared only where it is sent.
    """
    sent = headers.get("mcp-method")
    if sent is not None and _decoded(sent) != method:
        return METHOD_HEADER
    sent = headers.get("mcp-name")
    if method == "tools/call" and sent is not None:
        decoded = _decoded(sent)
        if decoded is None or decoded != params.get("name"):
            return NAME_HEADER
    return None


def _decoded(value: str) -> str | None:
    """A header's value; one of the form ``=?base64?…?=`` decoded from base64 of UTF-8.

    A value of that form that does not decode is None, which matches nothing.
    """
    encoded = _ENCODED.fullmatch(value)
    if encoded is None:
        return value
    try:
        return base64.b64decode(encoded[1], validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None


def _envelope(params: dict[str, JsonValue]) -> dict[str, JsonValue] | None:
    """``params._meta`` where it names MCP's version: the newer form; else None."""
    meta = params.get("_meta")
    return meta if isinstance(meta, dict) and PROTOCOL in meta else None


def _once(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """Build a JSON object while refusing duplicate keys.

    Raises:
        ValueError: An object holds a key twice.
    """
    found: dict[str, JsonValue] = {}
    for name, value in pairs:
        if name in found:
            msg = f"duplicate key: {name!r}"
            raise ValueError(msg)
        found[name] = value
    return found


def _constant(name: str) -> NoReturn:
    """Refuse ``NaN``, ``Infinity`` and ``-Infinity``, which are no JSON.

    Raises:
        ValueError: Always.
    """
    msg = f"{name} is no JSON"
    raise ValueError(msg)


def _finite(text: str) -> float:
    """A number with a fraction or an exponent; one beyond a float's range is none.

    Raises:
        ValueError: The number is read as an infinity.
    """
    number = float(text)
    if math.isinf(number):
        msg = f"{text} is beyond a float's range"
        raise ValueError(msg)
    return number


def _result(told: Told) -> Message:
    """A call's answer as MCP's result of ``tools/call``."""
    content: JsonValue = [{"type": "text", "text": told.text}]
    if told.refused:
        return {"content": content, "isError": True}
    return {"content": content, "structuredContent": told.data, "isError": False}


def _answer(rid: JsonValue, result: Message) -> Message:
    """A request's answer: its result."""
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _error(rid: JsonValue, code: int, message: str, data: JsonValue = None) -> Message:
    """A request's answer: an error, with its data where it has any."""
    error: Message = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": error}


def _unknown(rid: JsonValue, method: str) -> Message:
    """A request's answer where its method is not answered: the method as data."""
    return _error(rid, METHOD_NOT_FOUND, "Method not found", method)


def _invalid(message: dict[str, JsonValue]) -> Message | None:
    """The answer to an object that is no request, notification or answer.

    None for one that is. The answer names the object's id where that is a
    text or a number.
    """
    given = message.get("id")
    rid = given if is_id(given) else None
    if message.get("jsonrpc") != "2.0":
        return _error(rid, INVALID_REQUEST, "Invalid Request")
    if "method" in message:
        if not isinstance(message["method"], str):
            return _error(rid, INVALID_REQUEST, "Invalid Request")
        if "id" in message and not is_id(given):
            return _error(None, INVALID_REQUEST, "Invalid Request")
        return None
    if "id" in message and ("result" in message) != ("error" in message):
        return None
    return _error(rid, INVALID_REQUEST, "Invalid Request")


def is_id(value: JsonValue) -> bool:
    """Whether a value may be a request's id: a text or a number."""
    return isinstance(value, str | int | float) and not isinstance(value, bool)


def key(rid: JsonValue) -> str:
    """A request's id as a key: ``1`` and ``"1"`` are two."""
    return json.dumps(rid)
