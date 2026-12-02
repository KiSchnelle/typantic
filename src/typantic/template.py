"""The config template: a command's settings, each written out with its default.

Every line is a comment, so the template read back as it is sets nothing. Two
kinds of comment tell apart what a person reads and what they may switch on: a
note starts with ``##``, and a setting's line with exactly one ``#``, followed by
the key and its default as the value, so that deleting that ``#`` gives exactly
``key: value``, and deleting one ``#`` of a note leaves a comment:

.. code-block:: yaml

    ## Width in pixels.
    ## └ at least 100
    #width: 800

A header names the command and the version that wrote the file, says what the
two kinds of comment are, and lists the required settings. Each entry gives the
setting's description and its facts, in the help page's words and order without
the default and without the page's advice to repeat a flag; a required setting's
line has nothing after its colon, and where its value is a list or a mapping its
facts start with the shape it is written in (``a list, as [first, second]``). A
nested model with a flag per field is one line too, its settings in flow style,
so that every line stands alone: its settings are notes under its facts, one
each, with the setting's facts and its default in the page's words, and its line
holds those that state a default (``#window: {low: 0, high: 1}``). A setting
whose line could show no value has a note in its place and no line that could be
switched on into a null: a secret, a default computed when run or without a JSON
form, a setting that cannot be set; inside a nested model its note says so, and
the line leaves it out, as it leaves out a required one. Groups follow the
settings without one, each under its name on a hairline. A root model's template
explains what its file holds.

A value is written so that YAML 1.2 and YAML 1.1 both read it back as itself: a
text is plain only where it is a word that reads as nothing else, and is
otherwise a JSON double-quoted text with every character that is not printable
escaped; a float always has a dot (a default that is infinite or NaN is not
stated, and has a note); lists and mappings are written in flow style. An
author's text stays inside its comment: its runs of white space are one space,
and a character a YAML file may not hold, or that the YAML reader takes for a
line break (U+0085, U+2028, U+2029), is written as its escape. A model without
settings has the header alone.
"""

import re
import typing
from collections.abc import Mapping, Sequence
from typing import NamedTuple

from .command import Command
from .description import MARK, Node, among, branches, describe
from .markers import Value
from .options import Option
from .pages import described, escaped, facts, paragraphs, summary

WIDTH = 79
"""The column notes and facts are wrapped at; a word too long for a line stands
alone, and the header's first line and its Required line are not wrapped."""

ABOUT = (
    'Nothing in this file is set yet. A line that starts with one "#" is a '
    'setting, shown with its default: delete the "#" to set it, then change the '
    'value. Lines that start with "##" are notes. A setting left commented '
    "follows the tool's default, also after an upgrade; one you uncomment keeps "
    "the value you gave it."
)
"""What the header says of the file of a model whose settings have keys."""

ROOT = (
    "The command's settings are one value, which this file holds as it is, not as "
    "key: value. Nothing in this file is set yet."
)
"""What the header says of the file of a root model."""

WINS = "Flags win over this file."
"""What the header adds for a command that reads flags too."""

WINS_TOO = "Flags and environment variables win over this file."
"""What the header adds for a command one of whose settings reads a variable."""

LIST = "a list, as [first, second]"
"""The fact of a required list, whose line shows no value."""

MAPPING = "a mapping, as {key: value}"
"""The fact of a required mapping, whose line shows no value."""

OPTIONAL = "not set unless given"
"""The fact of a nested model that is not set unless it is given."""

UNWRITTEN = "A secret is not written into this file."
"""The note in place of a secret's line."""

_PLAIN = re.compile(r"[A-Za-z_/][A-Za-z0-9_./-]*")
"""A text written without quotes, where it is no word that reads as another value."""

_WORDS = frozenset({"true", "false", "yes", "no", "on", "off", "y", "n", "null"})
"""The words, in any case, that a YAML reader takes for a boolean or null."""

_UNWRITABLE = re.compile("[\x85\u2028\u2029\ufffe\uffff\ud800-\udfff]")
"""Characters a YAML file may not hold, or that its reader takes for a line break,
which a page's escapes leave as they are."""

_BMP = 0xFFFF
"""The last character a four-digit escape writes."""


def template(
    program: str,
    version: str | None,
    command: Command,
    options: Sequence[Option],
) -> str:
    """The config template of a command.

    Args:
        program: The program's name.
        version: The app's version; None where it is not known.
        command: The command, whose words and help the header gives.
        options: The options its settings get.
    """
    of = _Of(options, describe(command.model)["schema"].get("$defs", {}))
    if "file_only" in command.marks:
        of = of._replace(file_only=True)
    root = bool(options) and not options[0].path
    usage = " ".join((program, *command.words, "--config FILE"))
    written = f"   (written by {program} {summary(version)})" if version else ""
    header = [f"## Settings for: {usage}{_safe(written)}"]
    header += _notes(summary(command.help))
    about = ROOT if root else ABOUT
    wins = WINS_TOO if any(option.envvar for option in options) else WINS
    header += ["##", *_notes(about if of.file_only else f"{about} {wins}")]
    required = [".".join(o.path) for o in options if _required(o, options)]
    if required:
        header += ["##", f"## Required: {_safe(escaped(', '.join(required)))}."]
    if root:
        value = _root(options[0], of)
        return _joined([header, value] if value else [header])
    top = [option for option in options if len(option.path) == 1]
    blocks = [header]
    blocks += [_entry(o, of) for o in top if o.group is None]
    groups = dict.fromkeys(o.group for o in top if o.group is not None)
    for title in groups:
        label = f"## {_safe(escaped(str(title).upper()))}"
        blocks.append([f"{label} {'─' * max(WIDTH - len(label) - 1, 0)}".rstrip()])
        blocks += [_entry(o, of) for o in top if o.group == title]
    return _joined(blocks)


class _Of(NamedTuple):
    """What a template is written from beside each option.

    Attributes:
        options: Every option of the command.
        defs: The definitions of its schema, which ``$ref`` points into.
        file_only: The command reads its settings from the file alone, so the
            template names no flag and no variable.
    """

    options: Sequence[Option]
    defs: Node
    file_only: bool = False

    def facts(self, option: Option, *, default: bool = False) -> list[str]:
        """An option's facts, in the page's words and order."""
        found = facts(
            option, self.options, self.defs, default=default, file_only=self.file_only
        )
        return list(found)


def _joined(blocks: Sequence[Sequence[str]]) -> str:
    """Blocks of lines, an empty line between two, the last line ending too."""
    return "\n\n".join("\n".join(block) for block in blocks) + "\n"


def _entry(option: Option, of: _Of) -> list[str]:
    """A setting's notes, facts and line; a nested model's settings as notes.

    Where the line shows no value and the value is a list or a mapping, the
    facts start with the shape it is written in.
    """
    lines = _described(option, of.defs)
    said = [*_shape(option, of.defs), *of.facts(option)]
    if option.kind == "nested" and option.default == ("stated", None):
        said.append(OPTIONAL)
    following = []
    if option.secret and option.kind not in {"nested", "none"} and not of.file_only:
        following.append(f"or {option.flag} @FILE to read it from a file")
    lines += _facts(said, following)
    if option.kind == "nested":
        lines += _inner(option, of, 1)
    return lines + _line(option, of.options)


def _line(option: Option, options: Sequence[Option]) -> list[str]:
    """A setting's line, or the note in its place."""
    key = _text(option.path[-1])
    shown, value = option.default
    lines: list[str] = []
    if option.kind == "none":
        lines += _notes(escaped(f"{key} is not settable: {option.why}"))
    elif option.secret and option.kind != "nested":
        lines += _notes(UNWRITTEN)
    elif option.kind == "nested":
        lines.append(f"#{key}: {_value(_held(option, options))}")
    elif option.required:
        lines.append(f"#{key}:")
    elif shown == "computed":
        lines += _notes(f"{key}: default computed when run, not written here.")
    elif shown == "unstated":
        lines += _notes(f"{key}: default set, not shown, not written here.")
    else:
        lines.append(f"#{key}: {_value(value)}")
    return lines


def _shape(option: Option, defs: Node) -> list[str]:
    """How a value is written, as a fact, where its line shows none; else nothing.

    A required setting's line ends at its colon. Its value is told as a list or
    a mapping where every shape it takes besides null is that one.
    """
    if option.secret or not option.required:
        return []
    if option.kind in {"repeated", "tuple"}:
        return [LIST]
    if option.kind != "json" or option.node is None:
        return []
    shapes: set[object] = set()
    for member in branches(option.node, defs):
        if MARK not in member:
            kind = member.get("type")
            shapes.update(kind if isinstance(kind, list) else (kind,))
    shapes.discard("null")
    if shapes == {"array"}:
        return [LIST]
    return [MAPPING] if shapes == {"object"} else []


def _held(option: Option, options: Sequence[Option]) -> dict[str, object]:
    """What a nested model's line holds: each setting that states its default.

    A nested model inside it is a mapping inside the mapping, unless it is not
    set unless given; a setting that does not count at its siblings' defaults,
    or that is required, secret, computed when run, without a JSON form or not
    settable, is left out.
    """
    children = _below(option, options)
    by_name = {each.name.rpartition(".")[2]: each for each in children}
    held: dict[str, object] = {}
    for each in children:
        if not _counts(each, by_name):
            continue
        if each.kind == "nested":
            if each.default != ("stated", None):
                held[each.path[-1]] = _held(each, options)
        elif _stated(each):
            held[each.path[-1]] = each.default.value
    return held


def _counts(option: Option, by_name: Mapping[str, Option]) -> bool:
    """Whether a nested setting counts at its siblings' defaults."""
    alternatives = option.applies_when
    return alternatives is None or any(
        all(
            _holds(by_name[control], allowed) for control, allowed in conditions.items()
        )
        for conditions in alternatives
    )


def _holds(control: Option, allowed: Sequence[Value]) -> bool:
    """Whether a control's stated default is among ``allowed``, or none is stated."""
    shown, value = control.default
    return shown != "stated" or among(value, allowed)


def _stated(option: Option) -> bool:
    """Whether a setting's line, or its place in a line, holds its default."""
    written = option.kind != "none" and not option.secret and not option.required
    return written and option.default.shown == "stated"


def _below(option: Option, options: Sequence[Option]) -> list[Option]:
    """The settings of a nested model, without theirs."""
    return [each for each in options if each.path[:-1] == option.path]


def _inner(option: Option, of: _Of, depth: int) -> list[str]:
    """The notes of a nested model's settings, one each, further in at each depth.

    A note gives the setting's key, its description where it has one, and its
    facts in the page's words with its default, or why its model's line leaves
    it out; the settings of a nested model follow its own note.
    """
    start = "##" + "  " * depth + " "
    lines: list[str] = []
    for each in _below(option, of.options):
        nested = each.kind == "nested"
        said = of.facts(each, default=each.kind not in {"nested", "none"})
        if nested and each.default == ("stated", None):
            said.append(OPTIONAL)
        said += _left_out(each)
        head = f"{_text(each.path[-1])}:"
        about = paragraphs(described(each.node, of.defs))
        deeper = f"{start}  "
        if about:
            lines += _block(start, deeper, [head, *" ".join(about).split(" ")])
        if about and said:
            room = WIDTH - len(deeper) - 4
            lines += _block(deeper, f"{deeper}  ", ["└", *_words(said, room)])
        elif not about:
            lines += _block(start, deeper, [head, *_words(said, WIDTH - len(deeper))])
        if nested:
            lines += _inner(each, of, depth + 1)
    return lines


def _left_out(option: Option) -> list[str]:
    """Why a setting inside a nested model is left out of its line, as a fact."""
    if option.kind == "none":
        return [escaped(f"not settable: {option.why}")]
    if option.secret and option.kind != "nested":
        return ["not written into this file"]
    if option.default.shown in {"computed", "unstated"}:
        return ["not written here"]
    return []


def _root(option: Option, of: _Of) -> list[str]:
    """The entry of a root model's value: its description and facts, and no line.

    Its default is a fact, as on its page.
    """
    said = of.facts(option)
    shown, value = option.default
    if not option.secret:
        if shown == "stated":
            said.append(f"default {_value(value)}")
        elif shown == "computed":
            said.append("default computed when run")
        elif shown == "unstated":
            said.append("default set, not shown")
    return _described(option, of.defs) + _facts(said, [])


def _described(option: Option, defs: Node) -> list[str]:
    """A setting's description as notes, a ``##`` line between two paragraphs."""
    lines: list[str] = []
    for index, paragraph in enumerate(paragraphs(described(option.node, defs))):
        lines += ["##"] * bool(index) + _notes(paragraph)
    return lines


def _required(option: Option, options: Sequence[Option]) -> bool:
    """Whether a setting must be given: it is required, and every model above it."""
    above = [o for o in options if o.path == option.path[: len(o.path)]]
    return bool(option.path) and all(o.required for o in above)


def _notes(text: str) -> list[str]:
    """A paragraph as notes, wrapped at ``WIDTH``; none for no text."""
    return _block("## ", "## ", _safe(text).split(" ")) if text else []


def _facts(said: Sequence[str], following: Sequence[str]) -> list[str]:
    """The facts after a foot, packed onto lines, then each line that follows them."""
    if not said:
        return []
    lines = _block("## └ ", "##   ", _words(said, WIDTH - 5))
    return lines + [f"##   {_safe(line)}" for line in following]


def _words(said: Sequence[str], room: int) -> list[str]:
    """Facts as the words a line of ``room`` columns is filled with, ``;`` after each.

    A fact is never split, unless it is longer than a line by itself.
    """
    words: list[str] = []
    for index, fact in enumerate(said):
        text = _safe(fact) + (";" if index < len(said) - 1 else "")
        words += [text] if len(text) <= room else text.split(" ")
    return words


def _block(first: str, rest: str, words: Sequence[str]) -> list[str]:
    """Words on lines after a start, ``first`` on the first and ``rest`` after it."""
    lines = _filled([_safe(word) for word in words], WIDTH - len(rest))
    return [f"{rest if index else first}{line}" for index, line in enumerate(lines)]


def _filled(words: Sequence[str], room: int) -> list[str]:
    """Words on lines of at most ``room`` columns; a longer word stands alone."""
    lines = [""]
    for word in words:
        joined = f"{lines[-1]} {word}" if lines[-1] else word
        if len(joined) <= room or not lines[-1]:
            lines[-1] = joined
        else:
            lines.append(word)
    return lines


def _safe(text: str) -> str:
    """A text with each character a YAML file may not hold as its escape."""
    return _UNWRITABLE.sub(lambda found: f"\\u{ord(found[0]):04x}", text)


def _value(value: object) -> str:  # noqa: PLR0911 - one form per kind of value
    """A value as YAML 1.2 and YAML 1.1 both read it back."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _float(value)
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, list):
        return f"[{', '.join(_value(item) for item in value)}]"
    mapping = typing.cast("dict[str, object]", value)
    pairs = (f"{_text(key)}: {_value(item)}" for key, item in mapping.items())
    return f"{{{', '.join(pairs)}}}"


def _float(number: float) -> str:
    """A float with a dot in its mantissa; the description states no other."""
    written = repr(number)
    mantissa, e, exponent = written.partition("e")
    return written if "." in mantissa else f"{mantissa}.0{e}{exponent}"


def _text(text: str) -> str:
    """A text plain where it reads as itself, else a JSON double-quoted text."""
    if _PLAIN.fullmatch(text) and text.lower() not in _WORDS:
        return text
    return '"' + "".join(_character(char) for char in text) + '"'


def _character(char: str) -> str:
    if char in '"\\':
        return f"\\{char}"
    if char.isprintable():
        return char
    escapes = {"\n": "\\n", "\t": "\\t"}
    if char in escapes:
        return escapes[char]
    code = ord(char)
    return f"\\u{code:04x}" if code <= _BMP else f"\\U{code:08x}"
