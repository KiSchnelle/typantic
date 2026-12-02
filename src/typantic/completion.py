"""Completion scripts for bash, zsh and fish, made from the options every command gets.

A script holds everything it offers, so that a press of the key starts no
process: the shell runs its own functions and builtins. It offers the words of
the commands and groups, a hidden command's left out; after ``-`` the flags the
line takes there; a choice's values; files and folders where a path is taken;
and nothing after any other option that takes a value, a secret's included.
zsh and fish show each word and flag with the summary of its help or
description, a group's word with the summary of its text, as the page does.

Everything a model gives a script (a choice's value, a description, a summary)
is quoted for the shell it is written for, so that no value can run as code or
break the script. Each shell gets a script of its own kind: bash a function
registered with ``complete -F``, zsh ``#compdef`` and ``_arguments``, fish a
list of ``complete`` lines.
"""

import json
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from typing import NamedTuple

from .command import Command
from .description import Node, branches, describe
from .options import Option
from .pages import (
    APP_OPTIONS,
    COMMAND_HELP,
    HELP,
    Entry,
    choices,
    described,
    summary,
)

SHELLS = ("bash", "zsh", "fish")
"""The shells a script is made for."""

_PATHS = frozenset({"path", "file-path", "directory-path"})
"""The formats of a text that names a file or a folder."""

_INSTALLED = {
    "bash": ("", "~/.local/share/bash-completion/completions/{name}"),
    "zsh": (", into a folder on $fpath", "FOLDER/_{name}"),
    "fish": ("", "~/.config/fish/completions/{name}.fish"),
}
"""Where each shell's script is written to."""


_FIRST = "test (count (commandline -opc)) -eq 1"
"""The fish condition that the word being completed is the first after the name."""


class Place(NamedTuple):
    """What one value is completed with: files and folders, values, or nothing.

    Attributes:
        files: Files and folders are offered.
        values: The values offered.
    """

    files: bool = False
    values: tuple[str, ...] = ()


class Flag(NamedTuple):
    """The flags of one option, with what they take.

    Attributes:
        names: Its flags: a short flag and a long one, or one of them.
        about: The summary of its description.
        places: What each value after it takes; none for a switch.
        repeated: It may be given more than once.
        alone: It is help or an app's own option, after which the line takes
            nothing more.
        first: It is taken only as the first word after the program's name:
            an app's own option beside a root command.
    """

    names: tuple[str, ...]
    about: str
    places: tuple[Place, ...] = ()
    repeated: bool = False
    alone: bool = False
    first: bool = False


class Level(NamedTuple):
    """A command or a group, as completion sees it.

    Attributes:
        words: The words that select it.
        flags: The flags it takes.
        positional: The name, place and need of each positional setting.
        rest: The last positional setting takes every remaining value.
        below: For a group, each word offered below it, with its summary; None
            for a command.
    """

    words: tuple[str, ...]
    flags: tuple[Flag, ...]
    positional: tuple[tuple[str, Place, bool], ...] = ()
    rest: bool = False
    below: tuple[tuple[str, str], ...] | None = None


def script(
    name: str,
    version: str | None,
    groups: Mapping[tuple[str, ...], str],
    commands: Sequence[tuple[Command, Sequence[Option]]],
    shell: str,
) -> str:
    """The completion script of an app for a shell.

    Its first lines say for which program and version it was made, and how to
    make it again.

    Args:
        name: The program's name.
        version: The app's version; None where it is not known.
        groups: What each group of commands is, by its words.
        commands: Each command, hidden ones included, with its options.
        shell: ``bash``, ``zsh`` or ``fish``.
    """
    made = f"{name} {summary(version)}" if version else name
    unknown = "" if version else " (its version is not known)"
    folder, path = _INSTALLED[shell]
    asked = f"{name} --completion {shell}"
    head = [
        f"# Completion of {made} for {shell}{unknown}, made by {asked}.",
        f"# Make it again when {name} changes{folder}:",
        f"#   {asked} > {path.format(name=name)}",
    ]
    levels = list(_levels(groups, commands))
    if shell == "bash":
        return "\n".join([*head, "", *_bash(name, levels), ""])
    if shell == "zsh":
        return "\n".join([f"#compdef {name}", *head, "", *_zsh(name, levels), ""])
    return "\n".join([*head, "", *_fish(name, levels), ""])


def _levels(
    described: Mapping[tuple[str, ...], str],
    commands: Sequence[tuple[Command, Sequence[Option]]],
) -> Iterator[Level]:
    """The app and each group, then each command, in the order they were added.

    A group is offered with the summary of its text, a command with its help's.
    """
    paths = {command.words for command, _ in commands}
    groups: dict[tuple[str, ...], dict[str, str]] = {}
    if () not in paths:
        groups[()] = {}
    for command, _ in commands:
        for depth, word in enumerate(command.words):
            below = groups.setdefault(command.words[:depth], {})
            if "hidden" not in command.marks and word not in below:
                at = command.words[: depth + 1]
                about = command.help if at in paths else described.get(at)
                below[word] = summary(about)
    for words, below in groups.items():
        own = () if words else APP_OPTIONS
        yield Level(words, tuple(_entries((*own, HELP))), below=tuple(below.items()))
    for command, options in commands:
        yield _level(command, options)


def _level(command: Command, options: Sequence[Option]) -> Level:
    defs = describe(command.model)["schema"].get("$defs", {})
    flags: list[Flag] = []
    positional: list[tuple[str, Place, bool]] = []
    for option in options:
        about = summary(described(option.node, defs))
        if option.kind in {"none", "nested"}:
            continue
        if option.positional:
            place = _place(option.places[0], defs)
            positional.append((option.name, place, option.required))
        elif option.kind == "switch":
            short = (option.short,) if option.short else ()
            flags.append(Flag((*short, str(option.flag)), about))
            flags.append(Flag((str(option.negative),), about))
        else:
            names = tuple(name for name in (option.short, option.flag) if name)
            places = (
                (Place(),)
                if option.secret or option.kind == "json"
                else tuple(_place(place, defs) for place in option.places)
            )
            flags.append(Flag(names, about, places, option.kind == "repeated"))
    own = () if command.words else APP_OPTIONS
    rest = any(o.positional and o.kind == "repeated" for o in options)
    flags += _entries((*own, *COMMAND_HELP), root=not command.words)
    return Level(command.words, tuple(flags), tuple(positional), rest)


def _entries(entries: Sequence[Entry], *, root: bool = False) -> list[Flag]:
    """The flags of the app's options and a command's own, from their entries.

    ``--completion`` takes a shell, and a flag that takes a file a file. Help and
    the app's options end the line; beside a root command the app's options are
    taken only as its first word.
    """
    flags: list[Flag] = []
    for entry in entries:
        names = tuple(text for style, text in entry.head if style == "flag")
        placeholder = "".join(text for style, text in entry.head if style == "plain")
        places = {
            "": (),
            " <shell>": (Place(values=SHELLS),),
            " <file>": (Place(files=True),),
        }[placeholder]
        own = entry in APP_OPTIONS
        alone = own or entry is HELP
        flags.append(
            Flag(names, entry.about[0], places, alone=alone, first=own and root)
        )
    return flags


def _place(node: Node, defs: Node) -> Place:
    """What a value at a place is completed with."""
    found = choices(node, defs)
    if found is not None:
        values = tuple(
            _text(value)
            for value in found
            if not (isinstance(value, float) and not math.isfinite(value))
        )
        return Place(values=values)
    files = any(member.get("format") in _PATHS for member in branches(node, defs))
    return Place(files=files)


def _text(value: object) -> str:
    """A value as it is typed: text as it is, anything else as JSON."""
    return (
        value
        if isinstance(value, str)
        else json.dumps(value, ensure_ascii=False, allow_nan=False)
    )


def _identifier(name: str) -> str:
    """A name in letters, digits and ``_``; any other character by its number."""
    return re.sub(r"[^A-Za-z0-9]", lambda found: f"_{ord(found[0]):x}_", name)


def _sh(text: str) -> str:
    """Text as one word of bash or zsh, in single quotes."""
    return "'" + text.replace("'", "'\\''") + "'"


def _bash(name: str, levels: Sequence[Level]) -> list[str]:
    """The bash script: one function that reads the line, registered for the name.

    It reads the line up to the cursor in its words, a piece that bash splits off
    at ``:``, ``@`` or ``=`` glued to the one before it where no white space
    stands between them. It walks the words that select a command, then reads
    the words after them: each flag owes the values its option takes (one given
    after ``=`` owes none), and each other word is the next positional value. At
    the word being completed it offers what is owed, a long flag's values after
    its ``=``, the flags after ``-`` (the app's options beside a root command at
    the first word only), or what the next positional setting takes. It filters
    by the text before the cursor, and offers each value as the text that
    replaces bash's own word there, which ends at the cursor.
    """
    base = f"_{_identifier(name)}"
    kinds: dict[tuple[str, ...], str] = {}

    def kind(place: Place) -> str:
        if place.files:
            return "f"
        if place.values:
            return kinds.setdefault(place.values, f"v{len(kinds)}")
        return "-"

    paths = [_sh(" ".join(level.words)) for level in levels if level.words]
    slots: list[str] = []
    for level in levels:
        at = " ".join(level.words)
        for flag in level.flags:
            if flag.places:
                keys = "|".join(_sh(f"{at}:{flag_name}") for flag_name in flag.names)
                owed = " ".join(kind(place) for place in flag.places)
                slots.append(f"        {keys}) slots=({owed}) ;;")
    cases: list[str] = []
    for level in levels:
        places = [place for _, place, _ in level.positional]
        if level.below is not None:
            places = [Place(values=tuple(word for word, _ in level.below))]
        names = [_sh(n) for flag in level.flags if not flag.first for n in flag.names]
        first = [_sh(n) for flag in level.flags if flag.first for n in flag.names]
        cases += [
            f"        {_sh(' '.join(level.words))})",
            f"            flags=({' '.join(names)})",
            *([f"            first=({' '.join(first)})"] if first else []),
            f"            positional=({' '.join(kind(place) for place in places)})",
            f"            rest={'1' if level.rest else ''} ;;",
        ]
    offers = [
        f"        {number}) {base}_offer {' '.join(map(_sh, found))} ;;"
        for found, number in kinds.items()
    ]
    walk = [f"            {'|'.join(paths)}) at=${{at:+$at }}${{words[i]}} ;;"]
    return [
        f"{base}_offer() {{",
        "    local word quoted full skip=$(( ${#prefix} + ${#typed} - ${#cur} ))",
        "    (( skip > 0 )) || skip=0",
        '    for word in "$@"; do',
        '        printf -v quoted %q "$word"',
        '        if [[ $quoted == "$typed"* ]]; then',
        "            full=${prefix}${quoted}",
        '            COMPREPLY+=("${full:skip}")',
        "        fi",
        "    done",
        "}",
        "",
        f"{base}_slots() {{",
        "    case $1 in",
        *slots,
        "        *) slots=() ;;",
        "    esac",
        "}",
        "",
        f"{base}_values() {{",
        "    case $1 in",
        "        f) compopt -o default 2>/dev/null ;;",
        *offers,
        "    esac",
        "}",
        "",
        f"{base}() {{",
        "    local cur=$2 line=${COMP_LINE:0:COMP_POINT} piece spaced typed word",
        "    local at= need=0 count=0 ended= rest= prefix= i last",
        "    local -a words=() slots=() flags=() first=() positional=()",
        "    COMPREPLY=()",
        "    for (( i = 0; i <= COMP_CWORD; i++ )); do",
        "        spaced=${line%%[![:space:]]*}",
        '        line=${line#"$spaced"}',
        "        piece=${COMP_WORDS[i]}",
        "        (( i < COMP_CWORD )) || piece=$line",
        "        if [[ -n $spaced ]] || (( ! ${#words[@]} )); then",
        '            words+=("$piece")',
        "        else",
        "            words[${#words[@]} - 1]+=$piece",
        "        fi",
        '        line=${line#"$piece"}',
        "    done",
        "    last=$(( ${#words[@]} - 1 ))",
        "    typed=${words[last]}",
        "    i=1",
        "    while (( i < last )); do",
        "        case ${at:+$at }${words[i]} in",
        *(walk if paths else []),
        "            *) break ;;",
        "        esac",
        "        (( i++ ))",
        "    done",
        "    case $at in",
        *cases,
        "    esac",
        "    while (( i < last )); do",
        "        word=${words[i]}",
        "        (( i++ ))",
        "        if (( need )); then",
        "            (( need-- ))",
        "        elif [[ -z $ended && $word == -- ]]; then",
        "            ended=1",
        "        elif [[ -z $ended && $word == -[!0-9.]* ]]; then",
        f'            {base}_slots "$at:${{word%%=*}}"',
        "            need=${#slots[@]}",
        "            [[ $word != *=* ]] || need=0",
        "        else",
        "            (( count++ ))",
        "        fi",
        "    done",
        "    if (( need )); then",
        f'        {base}_values "${{slots[${{#slots[@]}} - need]}}"',
        "    elif [[ -z $ended && $typed == --*=* ]]; then",
        f'        {base}_slots "$at:${{typed%%=*}}"',
        "        prefix=${typed%%=*}=",
        "        typed=${typed#*=}",
        f'        (( ${{#slots[@]}} != 1 )) || {base}_values "${{slots[0]}}"',
        "    elif [[ -z $ended && $typed == -* ]]; then",
        "        if [[ $typed != *=* ]]; then",
        '            (( last > 1 )) || flags+=("${first[@]}")',
        f'            {base}_offer "${{flags[@]}}"',
        "        fi",
        "    elif (( count < ${#positional[@]} )); then",
        f'        {base}_values "${{positional[count]}}"',
        "    elif [[ -n $rest ]]; then",
        f'        {base}_values "${{positional[${{#positional[@]}} - 1]}}"',
        "    fi",
        "}",
        "",
        f"complete -F {base} {_sh(name)}",
    ]


def _zsh(name: str, levels: Sequence[Level]) -> list[str]:
    """The zsh script: a function per group and command, each with ``_arguments``.

    A group's function offers the words below it and hands the rest of the line
    to the function of the word given; it reads options only before that word.
    Beside a root command, the app's options are offered at the first word only.
    """
    base = f"_{_identifier(name)}"
    numbers = {level.words: index for index, level in enumerate(levels)}
    lines: list[str] = []
    for index, level in enumerate(levels):
        values: list[tuple[str, ...]] = []
        specs = [
            _spec(flag_name, flag, base, values)
            for flag in level.flags
            if not flag.first
            for flag_name in flag.names
        ]
        first = [
            _spec(flag_name, flag, base, values)
            for flag in level.flags
            if flag.first
            for flag_name in flag.names
        ]
        if level.below is None:
            specs += _positional(level, base, values)
            lines += [f"{base}_{index}() {{", *_arrays(base, values)]
            if first:
                first_cases = [
                    "2:*",
                    *(
                        f"3:{_sh(flag_name)}"
                        for flag in level.flags
                        if flag.first and flag.places
                        for flag_name in flag.names
                    ),
                ]
                lines += [
                    f"  local -a {base}_first",
                    "  case $CURRENT:$words[2] in",
                    f"    {'|'.join(first_cases)}) {base}_first=({' '.join(first)}) ;;",
                    "  esac",
                ]
            given = f" ${base}_first" if first else ""
            lines += [f"  _arguments -S{given} \\", *_continued(specs), "}", ""]
            continue
        listed = [
            _sh(f"{word}:{_escaped(about)}" if about else word)
            for word, about in level.below
        ]
        depth = len(level.words)
        below = dict.fromkeys(
            other.words[depth]
            for other in levels
            if len(other.words) == depth + 1 and other.words[:depth] == level.words
        )
        lines += [
            f"{base}_{index}() {{",
            "  local curcontext=$curcontext state line ret=1",
            f"  local -a {base}_words",
            f"  {base}_words=({' '.join(listed)})",
            *_arrays(base, values),
            "  _arguments -C -A '-*' \\",
            *_continued([*specs, "': :->word'", "'*:: :->rest' && ret=0"]),
            "  case $state in",
            f"    word) _describe -t commands command {base}_words && ret=0 ;;",
            "    rest) case $words[1] in",
            *(
                f"      {_sh(word)}) {base}_{numbers[(*level.words, word)]} && ret=0 ;;"
                for word in below
            ),
            "    esac ;;",
            "  esac",
            "  return ret",
            "}",
            "",
        ]
    return [*lines, f'{base}_{numbers[()]} "$@"']


def _continued(specs: Sequence[str]) -> list[str]:
    """The arguments of ``_arguments``, one to a line."""
    return [*(f"    {spec} \\" for spec in specs[:-1]), f"    {specs[-1]}"]


def _arrays(base: str, values: Sequence[tuple[str, ...]]) -> list[str]:
    """The arrays of values a function's ``_arguments`` offers."""
    lines = [f"  local -a {base}_v{n}" for n in range(len(values))]
    return [
        *lines,
        *(
            f"  {base}_v{n}=({' '.join(map(_sh, found))})"
            for n, found in enumerate(values)
        ),
    ]


def _spec(flag_name: str, flag: Flag, base: str, values: list[tuple[str, ...]]) -> str:
    """The ``_arguments`` spec of one flag."""
    alone = "(- *)" if flag.alone else ""
    star = "*" if flag.repeated else ""
    equals = "=" if flag_name.startswith("--") and len(flag.places) == 1 else ""
    message = flag.names[-1].lstrip("-")
    actions = "".join(
        f":{message}:{_action(place, base, values)}" for place in flag.places
    )
    return _sh(f"{alone}{star}{flag_name}{equals}[{_escaped(flag.about)}]{actions}")


def _escaped(text: str) -> str:
    """A summary as zsh reads a description: a backslash and a bracket escaped."""
    return re.sub(r"([\\\[\]])", r"\\\1", text)


def _positional(level: Level, base: str, values: list[tuple[str, ...]]) -> list[str]:
    """The ``_arguments`` specs of a command's positional settings."""
    specs = []
    for index, (name, place, required) in enumerate(level.positional, 1):
        last = index == len(level.positional) and level.rest
        position = "*" if last else str(index)
        optional = "" if required or last else ":"
        specs.append(_sh(f"{position}:{optional}{name}:{_action(place, base, values)}"))
    return specs


def _action(place: Place, base: str, values: list[tuple[str, ...]]) -> str:
    """How zsh completes a value: files, the values of an array, or nothing."""
    if place.files:
        return "_files"
    if place.values:
        values.append(place.values)
        return f"compadd -a {base}_v{len(values) - 1}"
    return " "


def _fish(name: str, levels: Sequence[Level]) -> list[str]:
    """The fish script: a function that tells where the line is, and its lines.

    A short flag is an old-style option, which fish neither combines with
    another nor offers with a value in its word, as the line takes neither.
    Beside a root command, the app's options are offered at the first word only.
    """
    at = f"__{_identifier(name)}_at"
    paths = " ".join(_fq(" ".join(level.words)) for level in levels if level.words)
    lines = [
        f"function {at} --description 'Whether the words typed select these'",
        "    set -l typed (commandline -opc)",
        "    set -e typed[1]",
        "    set -l words",
        "    for word in $typed",
        f"        contains -- (string join ' ' -- $words $word) {paths}; or break",
        "        set -a words $word",
        "    end",
        '    test "$words" = "$argv"',
        "end",
        "",
        f"complete -c {_fq(name)} -f",
    ]
    for level in levels:
        when = " ".join([at, *map(_fq, level.words)])
        start = f"complete -c {_fq(name)} -n {_fq(when)}"
        for word, about in level.below or ():
            lines.append(f"{start} -a {_fq(_fq(word))}{_described(about)}")
        for flag in level.flags:
            names = " ".join(
                f"-l {n[2:]}" if n.startswith("--") else f"-o {n[1:]}"
                for n in flag.names
            )
            rule = f"complete -c {_fq(name)} -n {_fq(_fish_when(when, flag))}"
            lines.append(f"{rule} {names}{_takes(flag.places)}{_described(flag.about)}")
        for _, place, _ in level.positional:
            if place.files:
                lines.append(f"{start} -F")
            elif offered := _fish_values(place.values):
                lines.append(f"{start} -a {offered}")
    return lines


def _fish_when(when: str, flag: Flag) -> str:
    """The fish condition for one flag: first-word-only where it is an app option."""
    if not flag.first:
        return when
    if not flag.places:
        return f"{when}; and {_FIRST}"
    takes = " ".join(_fq(name) for name in flag.names)
    return (
        f"{when}; and begin; set -l t (commandline -opc); "
        f"test (count $t) -eq 1; or begin; test (count $t) -eq 2; "
        f'and contains -- "$t[2]" {takes}; end; end'
    )


def _takes(places: Sequence[Place]) -> str:
    """What fish's ``complete`` says of the value after an option."""
    if not places:
        return ""
    if places[0].files:
        return " -r -F"
    if offered := _fish_values(places[0].values):
        return f" -x -a {offered}"
    return " -x"


def _fish_values(values: Sequence[str]) -> str:
    """The fish ``-a`` argument string for choices fish can offer without splitting.

    Fish splits any argument candidate at a tab into completion and description,
    so choices holding a tab are left out there.
    """
    offered = [value for value in values if "\t" not in value]
    return _fq(" ".join(map(_fq, offered))) if offered else ""


def _described(about: str) -> str:
    return f" -d {_fq(about)}" if about else ""


def _fq(text: str) -> str:
    """Text as one word of fish, in single quotes."""
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"
