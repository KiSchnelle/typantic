"""Help pages: what a command takes, and which commands the app and a group hold.

A page is made from the options a command gets, or the commands below a group,
and a width, as lines of styled segments; ``written`` turns it into text, with
or without escape codes and UTF-8. Each section has a label in upper case and a
hairline, and each entry a headword (its flags, an argument's name, a command's
word), its description and a line of facts under a foot (``└``):

    --width <int> · · · · · · · Width in pixels.
                              └ at least 100; default 800

A description starts at column ``STOP`` on a page of ``NARROW`` columns or
more, whatever the longest flag is; dots lead to it. A headword too long for
the stop puts its description on the next line, and a narrower page hangs
every description under its headword. Nothing a model says is interpreted: a
control character in it is shown as its escape, and moves nothing.
"""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Literal, NamedTuple

from .description import MARK, Node, branches, resolve
from .options import Option
from .reading import kinds

type Style = Literal["plain", "bold", "head", "flag", "rule", "mark", "accent"]
"""How a segment is written: ``head`` a section's label, ``flag`` a headword,
``rule`` a hairline, a leader or a foot, ``mark`` what labels a fact, ``accent``
a proviso."""

type Segment = tuple[Style, str]
"""A run of text in one style."""

type Line = tuple[Segment, ...]
"""One line of a page; spaces that indent it are a plain segment of their own."""

type Page = tuple[Line, ...]
"""A page, line by line."""

STOP = 30
"""The column a description starts at."""

NARROW = 60
"""The width below which a description hangs under its headword."""

FOOT = STOP - 2
"""The column of the foot that starts a line of facts."""

REPEATED = "repeat the flag for each value"
"""The first fact of a repeated option, whose flag takes one value per use."""

_CODES: dict[Style, str] = {
    "bold": "1",
    "head": "1",
    "flag": "1",
    "rule": "2",
    "mark": "2",
    "accent": "35",
}
"""The escape code of each style; plain text has none."""

_ASCII = str.maketrans("─·└", "-.\\")
"""The hairline, the dots and the foot where an output cannot write UTF-8."""

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
"""A control character, which a terminal would act on."""

_FORMATS = {
    "binary": "bytes",
    "date-time": "datetime",
    "directory-path": "folder",
    "file-path": "file",
    "password": "text",
    "uri": "url",
}
"""The placeholder of a text's format where it differs from the format's name."""

_TYPES = {"boolean": "bool", "integer": "int", "number": "float", "string": "text"}
"""The placeholder of each kind of JSON value."""

OPTIONAL = (
    "Not set unless one of these is given; the others then take the defaults shown."
)
"""What an optional nested model's section says before its entries."""

UNSETTABLE = "NOT SETTABLE FROM THE COMMAND LINE"
"""The label of the section of the settings no option sets."""


class Screen(NamedTuple):
    """How a page is written to one stream.

    Attributes:
        width: The width of a line, between 40 and 100 columns.
        styled: Escape codes style the text.
        encoding: What the stream writes in.
    """

    width: int
    styled: bool
    encoding: str


class Entry(NamedTuple):
    """One entry of a section: its headword, description and facts.

    Attributes:
        head: The headword with its placeholder.
        about: The description's paragraphs.
        facts: Each fact, in order.
        file: The line that says how a secret is read from a file, or none.
    """

    head: tuple[Segment, ...]
    about: tuple[str, ...] = ()
    facts: tuple[tuple[Segment, ...], ...] = ()
    file: tuple[Segment, ...] = ()


class Section(NamedTuple):
    """A section of a page: its label, the entries, the paragraphs before them."""

    label: str
    entries: tuple[Entry, ...]
    intro: tuple[tuple[Segment, ...], ...] = ()


def screen(*, columns: int | None, env: Mapping[str, str], encoding: str) -> Screen:
    """How a page is written to a stream, from what is known of it.

    Args:
        columns: The width of the terminal the stream is; None where it is no
            terminal.
        env: The environment: ``COLUMNS`` sets the width at a terminal, and
            ``NO_COLOR`` set and not empty, or ``TERM`` set to ``dumb``,
            leaves the text unstyled.
        encoding: What the stream writes in.
    """
    if columns is None:
        return Screen(80, styled=False, encoding=encoding)
    given = env.get("COLUMNS", "")
    if given.isascii() and given.isdigit() and int(given) > 0:
        columns = int(given)
    styled = not env.get("NO_COLOR") and env.get("TERM") != "dumb"
    return Screen(max(40, min(columns, 100)), styled=styled, encoding=encoding)


def written(page: Page, screen: Screen) -> str:
    r"""A page as text for a screen, each line ending in a newline.

    Unstyled, the dots of a leader are spaces. Where the encoding cannot write
    the hairline, the dots and the foot, they are ``-``, ``.`` and ``\``, and
    any other character it cannot write is ``?``.
    """
    utf8 = _writes("─·└", screen.encoding)
    lines: list[str] = []
    for line in page:
        text = ""
        for style, part in line:
            shown = part
            if style == "rule":
                shown = shown if screen.styled else shown.replace("·", " ")
                shown = shown if utf8 else shown.translate(_ASCII)
            shown = shown.encode(screen.encoding, "replace").decode(screen.encoding)
            styled = screen.styled and style != "plain"
            text += f"\x1b[{_CODES[style]}m{shown}\x1b[0m" if styled else shown
        lines.append(text)
    return "".join(f"{line}\n" for line in lines)


def command_page(  # noqa: PLR0913 - a command by its line, its help and options
    usage: str,
    about: str,
    options: Sequence[Option],
    defs: Node,
    width: int,
    *,
    root: bool = False,
    file_only: bool = False,
) -> Page:
    """The page of a command.

    Args:
        usage: The program's name and the command's words.
        about: The command's help, whose first paragraph is the page's summary.
        options: The options the command's line takes; none for a command whose
            settings are given in a config file only.
        defs: The definitions of its schema, which ``$ref`` points into.
        width: The width of a line.
        root: It is the app's root command, whose options the app's join.
        file_only: Its settings are given in a config file only, which its
            usage line names.
    """
    positional = [o for o in options if o.positional]
    shown = [_argument(option) for option in positional]
    line: tuple[Segment, ...] = (
        ("flag", usage),
        ("plain", " ".join(["", "[OPTIONS]", *shown])),
    )
    if file_only:
        line = (
            ("flag", usage),
            ("plain", " "),
            ("flag", "--config"),
            ("plain", " FILE"),
        )
    sections = [
        Section("ARGUMENTS", tuple(_entry(o, options, defs) for o in positional)),
        *_settings(options, defs, APP_OPTIONS if root else ()),
        Section("HELP", COMMAND_HELP),
        Section(UNSETTABLE, tuple(_unsettable(options))),
    ]
    return _page(summary(about), line, sections, width)


def group_page(
    usage: str,
    about: str,
    commands: Sequence[tuple[str, str]],
    width: int,
    *,
    app: bool,
) -> Page:
    """The page of the app or a group: the commands below it, the app's options.

    Args:
        usage: The program's name and the group's words.
        about: The summary line: what the app or the group is; empty for none.
        commands: Each command or group below it, by its word, with its summary.
        width: The width of a line.
        app: It is the app's page, which lists the app's options.
    """
    line: tuple[Segment, ...] = (("flag", usage), ("plain", " [OPTIONS] COMMAND"))
    listed = tuple(
        Entry((("flag", word),), (about,) if about else ()) for word, about in commands
    )
    sections = [
        Section("COMMANDS", listed),
        Section("OPTIONS", APP_OPTIONS if app else ()),
        Section("HELP", (HELP,)),
    ]
    return _page(about, line, sections, width)


def summary(about: str | None) -> str:
    """The first paragraph of a help or a description, as one line of text."""
    return next(iter(paragraphs(about)), "")


def paragraphs(text: str | None) -> tuple[str, ...]:
    """A model's text in paragraphs, each on one line, every control character shown.

    Paragraphs are separated by an empty line; any other run of white space is
    one space.
    """
    if not text:
        return ()
    found = (" ".join(part.split()) for part in re.split(r"\n\s*\n", text))
    return tuple(escaped(part) for part in found if part)


HELP = Entry(
    (("flag", "-h"), ("mark", ", "), ("flag", "--help")),
    ("Show this page.",),
)
"""The entry of help, on every page."""

CONFIG = Entry(
    (("flag", "--config"), ("plain", " <file>")),
    ("Read the settings from a YAML or JSON file.",),
)
"""The entry of the config file, on a command's page."""

TEMPLATE = Entry(
    (("flag", "--generate-config"), ("plain", " <file>")),
    ("Write a config template (- for standard output).",),
)
"""The entry of the config template, on a command's page."""

COMMAND_HELP = (HELP, CONFIG, TEMPLATE)
"""The entries of a command's own flags beside its settings."""

APP_OPTIONS = (
    Entry((("flag", "--version"),), ("Show the version.",)),
    Entry(
        (("flag", "--completion"), ("plain", " <shell>")),
        ("Print a completion script for bash, zsh or fish.",),
    ),
)
"""The entries of the app's own options."""


def _page(
    about: str,
    usage: tuple[Segment, ...],
    sections: Sequence[Section],
    width: int,
) -> Page:
    blocks: list[list[Line]] = []
    if about:
        blocks.append(_flowed((("bold", about),), 0, width, 0))
    used = _flowed(usage, 2, width, 4)
    blocks.append([*_label("USAGE", width), *used])
    blocks += [
        _section(section, width)
        for section in sections
        if section.entries or section.intro
    ]
    lines: list[Line] = []
    for block in blocks:
        lines += [*([()] if lines else []), *block]
    return tuple(lines)


def _settings(
    options: Sequence[Option],
    defs: Node,
    extra: Sequence[Entry],
) -> list[Section]:
    """The sections of the settings with flags: options, groups, nested models."""
    plain: list[Entry] = []
    groups: dict[str, list[Entry]] = {}
    nested: dict[tuple[str, ...], tuple[Option, list[Entry]]] = {}
    has_flags: set[tuple[str, ...]] = set()
    for option in options:
        if option.kind == "nested":
            nested[option.path] = (option, [])
        elif option.kind != "none" and not option.positional:
            entry = _entry(option, options, defs)
            holder = next(
                (
                    nested[option.path[:n]]
                    for n in range(len(option.path) - 1, 0, -1)
                    if option.path[:n] in nested
                ),
                None,
            )
            if holder is not None:
                holder[1].append(entry)
                for n in range(1, len(option.path)):
                    has_flags.add(option.path[:n])
            elif option.group is not None:
                groups.setdefault(option.group, []).append(entry)
            else:
                plain.append(entry)
    sections = [Section("OPTIONS", (*plain, *extra))]
    sections += [
        Section(escaped(title.upper()), tuple(found)) for title, found in groups.items()
    ]
    for option, found in nested.values():
        intro = _introduced(option, options, defs)
        if found or (intro and option.path in has_flags):
            label = f"{option.name.upper()} ({option.flag}-*)"
            sections.append(Section(label, tuple(found), intro))
    return sections


def described(node: Node | None, defs: Node) -> str | None:
    """The description on ``node``, its ``$ref`` target, or its one non-null branch."""
    if node is None:
        return None
    found: str | None = node.get("description") or resolve(node, defs).get(
        "description"
    )
    if found is None:
        non_null = [b for b in branches(node, defs) if b.get("type") != "null"]
        if len(non_null) == 1:
            found = non_null[0].get("description")
    return found


def _introduced(
    option: Option,
    options: Sequence[Option],
    defs: Node,
) -> tuple[tuple[Segment, ...], ...]:
    """What a nested model's section says before its entries.

    Its model's description, then its condition and, where it is optional,
    that it is not set unless one of its flags is given.
    """
    about = paragraphs(described(option.node, defs))
    intro: list[tuple[Segment, ...]] = [(("plain", paragraph),) for paragraph in about]
    told: list[Segment] = []
    condition = _conditions(option, options)
    if condition:
        told.append(("accent", f"Only with {condition}."))
    if option.default == ("stated", None):
        told.append(("plain", f" {OPTIONAL}" if told else OPTIONAL))
    if told:
        intro.append(tuple(told))
    return tuple(intro)


def _unsettable(options: Sequence[Option]) -> list[Entry]:
    return [
        Entry((("flag", option.name),), paragraphs(option.why))
        for option in options
        if option.kind == "none"
    ]


def _section(section: Section, width: int) -> list[Line]:
    lines = _label(section.label, width)
    for paragraph in section.intro:
        lines += _flowed(paragraph, 2, width, 2)
    shaped = [_shaped(entry, width) for entry in section.entries]
    apart = any(described > 2 for _, described in shaped)  # noqa: PLR2004 - two lines
    for index, (entry_lines, _) in enumerate(shaped):
        lines += [*([()] if apart and index else []), *entry_lines]
    return lines


def _label(label: str, width: int) -> list[Line]:
    """A section's label, followed by a hairline to the width."""
    lines = _flowed((("head", label),), 0, width, 0)
    rest = width - sum(len(text) for _, text in lines[-1]) - 1
    if rest > 0:
        lines[-1] = (*lines[-1], ("rule", " " + "─" * rest))
    return lines


def _shaped(entry: Entry, width: int) -> tuple[list[Line], int]:
    """An entry's lines, and how many of them its description takes.

    Below ``NARROW`` columns the description hangs under the headword; else it
    starts at ``STOP``, after dots where the headword ends by the column
    before the foot's, or on the next line where it does not.
    """
    end = 2 + sum(len(text) for _, text in entry.head)
    hanging = width < NARROW
    stop = 6 if hanging else STOP
    about = [
        line
        for paragraph in entry.about
        for line in _flowed((("plain", paragraph),), stop, width, stop)
    ]
    lines: list[Line]
    if not hanging and end < STOP and about:
        lines = [(_indent(2), *entry.head, ("rule", _leader(end)), *about[0][1:])]
        lines += about[1:]
    else:
        lines = [*_flowed(entry.head, 2, width, 4), *about]
    foot = stop - 2
    if entry.facts:
        facts = _packed(entry.facts, stop, width)
        lines.append((_indent(foot), ("rule", "└ "), *facts[0]))
        lines += [(_indent(stop), *line) for line in facts[1:]]
    if entry.file and not hanging:
        lines += _flowed(entry.file, stop, width, stop)
    return lines, len(about)


def _leader(end: int) -> str:
    """The dots from the end of a headword to the stop, on even columns."""
    dots = range(end + 1 + (end + 1) % 2, FOOT + 1, 2)
    if len(dots) < 2:  # noqa: PLR2004 - fewer than two dots lead nowhere
        return " " * (STOP - end)
    return "".join("·" if column in dots else " " for column in range(end, STOP))


def _packed(
    facts: Sequence[tuple[Segment, ...]],
    start: int,
    width: int,
) -> list[tuple[Segment, ...]]:
    """Facts on lines from a column: ``; `` between them, none split if it fits."""
    items: list[tuple[list[Segment], list[Segment]]] = []
    for index, fact in enumerate(facts):
        parts: list[Segment] = [*fact]
        if index < len(facts) - 1:
            parts.append(("mark", ";"))
        gap: list[Segment] = [("mark", " ")] if index else []
        if sum(len(text) for _, text in parts) <= width - start:
            items.append((gap, parts))
        else:
            words = _items(parts)
            items += [(gap, words[0][1]), *words[1:]]
    return [_merged(line) for line in _filled(items, start, width, start)]


def _flowed(
    segments: Sequence[Segment],
    start: int,
    width: int,
    indent: int,
) -> list[Line]:
    """Segments on lines, broken only at spaces: the first from ``start``.

    The first line holds no indent, so that it can follow other text; every
    later line is indented to ``indent``.
    """
    lines = _filled(_items(segments), start, width, indent)
    first = _merged(lines[0])
    if start and first:
        first = (_indent(start), *first)
    return [first, *((_indent(indent), *_merged(line)) for line in lines[1:])]


def _items(segments: Sequence[Segment]) -> list[tuple[list[Segment], list[Segment]]]:
    """Segments as words, each with the spaces before it."""
    items: list[tuple[list[Segment], list[Segment]]] = []
    gap: list[Segment] = []
    word: list[Segment] = []
    for style, text in segments:
        for part in re.split(r"( +)", text):
            if part.startswith(" "):
                if word:
                    items.append((gap, word))
                    gap, word = [], []
                gap.append((style, part))
            elif part:
                word.append((style, part))
    if word:
        items.append((gap, word))
    return items


def _filled(
    items: Sequence[tuple[list[Segment], list[Segment]]],
    start: int,
    width: int,
    indent: int,
) -> list[list[Segment]]:
    """Words on lines, as many as fit; a word longer than a line stands alone."""
    lines: list[list[Segment]] = [[]]
    column = start
    for gap, word in items:
        size = sum(len(text) for _, text in word)
        spaces = sum(len(text) for _, text in gap)
        if lines[-1] and column + spaces + size > width:
            lines.append([])
            column = indent
        if lines[-1]:
            lines[-1] += gap
            column += spaces
        lines[-1] += word
        column += size
    return lines


def _merged(segments: Sequence[Segment]) -> Line:
    """Segments with each run of one style joined."""
    merged: list[Segment] = []
    for style, text in segments:
        if merged and merged[-1][0] == style:
            merged[-1] = (style, merged[-1][1] + text)
        else:
            merged.append((style, text))
    return tuple(merged)


def _indent(columns: int) -> Segment:
    return ("plain", " " * columns)


def _entry(option: Option, options: Sequence[Option], defs: Node) -> Entry:
    """The entry of an option: its flags or name, placeholder, description, facts."""
    if option.positional:
        names: list[Segment] = [("flag", option.name.upper())]
    elif option.kind == "switch":
        names = [
            ("flag", str(option.flag)),
            ("mark", " / "),
            ("flag", str(option.negative)),
        ]
    else:
        names = [("flag", str(option.flag))]
    if option.short is not None:
        names = [("flag", option.short), ("mark", ", "), *names]
    choices = _choices(option, defs)
    placeholder = _placeholder(option, defs)
    long = 2 + sum(len(text) for _, text in names) + len(placeholder) >= STOP
    one_of: list[tuple[Segment, ...]] = []
    if choices is not None and long:
        placeholder = _placeholder(option, defs, choice=True)
        one_of = [(("mark", "one of "), ("plain", ", ".join(choices)))]
    facts: list[tuple[Segment, ...]] = []
    if option.kind == "repeated" and not option.positional:
        facts.append((("plain", REPEATED),))
    facts += [
        *_provisos(option, options),
        *_ranges(option, defs),
        *one_of,
        *_default(option),
        *_none(option, defs),
    ]
    if option.envvar:
        facts.append((("mark", "env "), ("plain", option.envvar)))
    file: tuple[Segment, ...] = ()
    if option.secret:
        file = (
            ("mark", "or "),
            ("plain", f"{option.flag} @FILE"),
            ("mark", " to read it from a file"),
        )
    if placeholder:
        names.append(("plain", placeholder))
    about = paragraphs(described(option.node, defs))
    return Entry(tuple(names), about, tuple(facts), file)


def facts(
    option: Option,
    options: Sequence[Option],
    defs: Node,
    *,
    default: bool = False,
    file_only: bool = False,
) -> tuple[str, ...]:
    """The facts of an option as a config template states them, as plain text.

    They are the page's, in its words and order, but for the advice to repeat a
    flag, since a file writes a list; the default only with ``default``, since
    a setting's line writes it as the value; a choice's
    values are always a fact (``one of a, b``), and none is said as a file says
    it (``null for none``). With ``file_only``, for a command that reads its
    settings from the file alone, a condition names a setting by its key
    (``only with format jpeg``) and no variable is named.
    """
    listed = _choices(option, defs)
    one_of = [(("mark", "one of "), ("plain", ", ".join(listed)))] if listed else []
    none = [(("plain", "null"), ("mark", " for none"))] if _none(option, defs) else []
    named = None if file_only else option.envvar
    env = [(("mark", "env "), ("plain", named))] if named else []
    found = [
        *_provisos(option, options, keyed=file_only),
        *_ranges(option, defs),
        *one_of,
        *(_default(option) if default else []),
        *none,
        *env,
    ]
    return tuple("".join(text for _, text in fact) for fact in found)


def _placeholder(option: Option, defs: Node, *, choice: bool = False) -> str:
    """What an option's values look like: `` <int>``, `` <png|jpeg>``, none.

    A repeated option shows the one value each use of its flag takes; a
    positional list ends in `` ...``, since it takes every value that follows.
    """
    if option.kind == "switch":
        return ""
    if option.kind == "json":
        return " <json|@file>"
    words = ["choice" if choice else _words(place, defs) for place in option.places]
    if option.secret:
        words[0] += "|@file"
    shown = " ".join(f"<{word}>" for word in words)
    listed = option.kind == "repeated" and option.positional
    return f" {shown} ..." if listed else f" {shown}"


def _words(node: Node, defs: Node) -> str:
    """The kinds or values a place takes, joined by ``|``; null left out."""
    words: list[str] = []
    for member in branches(node, defs):
        if MARK in member:
            continue
        if "enum" in member or "const" in member:
            values = member["enum"] if "enum" in member else [member["const"]]
            words += [_value(value) for value in values if value is not None]
            continue
        written = member.get("type", "value")
        for kind in written if isinstance(written, list) else [written]:
            if kind == "string" and "format" in member:
                said = str(member["format"])
                words.append(escaped(_FORMATS.get(said, said)))
            elif kind != "null":
                words.append(_TYPES.get(kind, "value"))
    return "|".join(dict.fromkeys(words)) or "null"


def _choices(option: Option, defs: Node) -> list[str] | None:
    """The values of a choice, as a page shows them; None for any other option."""
    if option.kind not in {"text", "repeated"}:
        return None
    found = choices(option.places[0], defs)
    return None if found is None else [_value(value) for value in found]


def choices(node: Node, defs: Node) -> list[object] | None:
    """The values a place lists, where it lists every value besides null; else None."""
    values: list[object] = []
    for member in branches(node, defs):
        if MARK in member:
            continue
        if "enum" in member or "const" in member:
            listed = member["enum"] if "enum" in member else [member["const"]]
            values += [value for value in listed if value is not None]
        elif member.get("type") != "null":
            return None
    return values or None


def _provisos(
    option: Option,
    options: Sequence[Option],
    *,
    keyed: bool = False,
) -> list[tuple[Segment, ...]]:
    provisos: list[tuple[Segment, ...]] = []
    if option.required:
        provisos.append((("accent", "required"),))
    condition = _conditions(option, options, keyed=keyed)
    if condition:
        provisos.append((("accent", f"only with {condition}"),))
    if option.secret and option.kind != "nested":
        provisos.append((("accent", "secret, never shown"),))
    return provisos


def _conditions(
    option: Option, options: Sequence[Option], *, keyed: bool = False
) -> str:
    """An option's conditions in words, ``--format jpeg and --fast``; empty for none.

    Alternatives are joined by ``, or with ``: ``--fast, or with --format png``.
    """
    if not option.applies_when:
        return ""
    within = option.name.rpartition(".")[0]
    by_name = {other.name: other for other in options}
    said = [
        " and ".join(
            _condition(
                by_name[f"{within}.{name}" if within else name], values, keyed=keyed
            )
            for name, values in conditions.items()
        )
        for conditions in option.applies_when
    ]
    return ", or with ".join(said)


def _condition(control: Option, values: Sequence[object], *, keyed: bool) -> str:
    """A condition in words: ``--format jpeg or png``, ``--fast``, ``--no-fast``.

    ``keyed`` names the setting by its key in the config file: ``format jpeg``,
    ``fast true``.
    """
    if keyed:
        key = escaped(".".join(control.path))
        return f"{key} {' or '.join(_value(value) for value in values)}"
    if control.kind == "switch":
        return " or ".join(
            str(control.flag if value is True else control.negative)
            if isinstance(value, bool)
            else f"{control.flag}=null"
            for value in values
        )
    said = control.flag or control.name.upper()
    return f"{said} {' or '.join(_value(value) for value in values)}"


def _ranges(option: Option, defs: Node) -> list[tuple[Segment, ...]]:
    """The range of a number, or the length of a text, where the place states one."""
    if option.kind not in {"text", "repeated"}:
        return []
    found: list[tuple[Segment, ...]] = []
    for member in branches(option.places[0], defs):
        fact = _range(member)
        if fact and fact not in found:
            found.append(fact)
    return found


def _range(member: Node) -> tuple[Segment, ...]:
    keys = ("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum")
    unit: tuple[Segment, ...] = ()
    if not any(key in member for key in keys):
        if member.get("type") != "string" or "format" in member:
            return ()
        keys = ("minLength", "", "maxLength", "")
        unit = (("mark", " characters"),)
    low, above, high, below = (member.get(key) for key in keys)
    if low is not None and high is not None and above is None and below is None:
        return (
            ("plain", _value(low)),
            ("mark", " to "),
            ("plain", _value(high)),
            *unit,
        )
    parts: list[Segment] = []
    for bound, said in (
        (low, "at least "),
        (above, "more than "),
        (high, "at most "),
        (below, "less than "),
    ):
        if bound is not None:
            parts += [
                ("mark", f"{' and ' if parts else ''}{said}"),
                ("plain", _value(bound)),
            ]
    return (*_merged(parts), *unit) if parts else ()


def _default(option: Option) -> list[tuple[Segment, ...]]:
    """The default as a fact: as the description states it, or how it is made."""
    shown, value = option.default
    if shown == "none" or option.secret:
        return []
    if shown == "computed":
        text = "computed when run"
    elif shown == "unstated":
        text = "set, not shown"
    elif option.kind == "switch" and isinstance(value, bool):
        text = "on" if value else "off"
    elif value is None:
        text = "none"
    elif isinstance(value, str):
        text = value or '""'
    else:
        text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return [(("mark", "default "), ("plain", escaped(text)))]


def _none(option: Option, defs: Node) -> list[tuple[Segment, ...]]:
    """How to give none, where null is taken and is not the default."""
    takes = option.node is not None and "null" in kinds(option.node, defs)
    if not takes or option.secret or option.default == ("stated", None):
        return []
    said = "null" if option.positional else f"{option.flag}=null"
    return [(("plain", said), ("mark", " for none"))]


def _argument(option: Option) -> str:
    """A positional setting in a usage line: ``NAME``, ``NAME ...``, ``[NAME]``."""
    name = option.name.upper()
    shown = f"{name} ..." if option.kind == "repeated" else name
    return shown if option.required else f"[{shown}]"


def _value(value: object) -> str:
    """A value as a line takes it: text as it is, anything else as JSON; shown.

    A value with no JSON form, which an author's schema can hold as a bound or a
    choice, is shown as its text.
    """
    if isinstance(value, str):
        return escaped(value) or '""'
    try:
        text = json.dumps(value, ensure_ascii=False)
    except TypeError:
        text = str(value)
    return escaped(text)


def escaped(text: str) -> str:
    r"""A text with each control character as its escape, ``\x1b``.

    A page writes a model's text so, and the command line its messages.
    """
    return _CONTROL.sub(lambda found: f"\\x{ord(found[0]):02x}", text)


def _writes(text: str, encoding: str) -> bool:
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return False
    return True
