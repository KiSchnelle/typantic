"""Reading a command line: the words after a command's words, into what was given.

The words follow the token rules. ``--`` ends the options, and every later word
is a positional value. ``--name`` and ``--name=VALUE`` are long options, matched
exactly; ``-o`` is a short one, which takes its value from the next word only. A
value word does not start with a dash, is ``-`` alone, or starts with a dash and
a digit or a dot; any other word that starts with a dash is refused, and so is
a word that starts with a dash or a minus sign that only looks like ``-``. An
option that takes a value takes the next word unless that word starts like an
option.
A switch takes no next word, and one that spells a boolean or null is refused,
since it was meant as the switch's value (``--fast=false`` says that). Options
and positional values mix in any order, and ``-h`` or ``--help`` before
``--`` asks for help whatever else the line holds. ``--config PATH`` names the
config file, and ``--generate-config PATH`` the file the template is written to,
each once.

Each option's uses are then read into its value. The last use counts, except at
a repeated option, which collects one item per use, and a fixed tuple takes its
values after one flag. A text is read into the value its place takes
(``reading.read``). A JSON option takes one JSON document; ``@PATH`` reads it
from a settings file, YAML or JSON, and ``@-`` from standard input.

A secret option reads ``@PATH`` and ``@-`` too: at one value, the text as it is
but for one line ending at its end, CR LF or LF, read as a flag's text is. A
secret typed as a flag's value works, and is warned about, since other users of
the machine can see it; a word that starts with a dash after a secret flag that needs a
value is passed over rather than quoted as a word of its own.

Every problem of the line is collected, each naming the option, the positional
values or the word it is about; no message quotes a value. A refused word is
named up to its first ``=``, and one that starts with a secret option's flag by
that flag alone, since what follows the flag can be the secret typed without
``=``. An unknown option given without ``=`` takes the next word with it,
whatever it starts with, unless that word is ``--``, a flag of the command or a
reserved flag: it is then neither a positional value nor named, since it can be
a secret given to a mistyped flag. Nothing is validated here: pydantic does that
once, with what every source gave.
"""

import difflib
import functools
import json
import typing
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple, TextIO

from pydantic_core import PydanticUndefined

from .description import Node
from .documents import document, read_file
from .options import RESERVED, Option
from .reading import NULL, ReadError, kinds, read

type Place = tuple[str, ...]
"""Where an option's value goes: its input keys from the top; none for a root
model's value."""

NOTHING: object = PydanticUndefined
"""What a root model is given when no source gives its value: pydantic's own mark
for no value, from which a root model builds its default."""

HELP = frozenset({"-h", "--help"})
"""The words that ask for help."""

_MARK = "\ufeff"
"""The byte-order mark an editor can write at the start of a UTF-8 file."""

LOOK_ALIKES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
"""The dashes and minus signs that look like ``-``, as a document pastes ``--``:
hyphens, the figure dash, the en and em dash, the horizontal bar, the minus
sign, and their small and full-width forms."""


class Misread(NamedTuple):
    """A problem of reading what a source gave.

    Attributes:
        where: The flag, the positional values, the variable or the word it is
            about.
        message: What is wrong; it never quotes a value.
    """

    where: str
    message: str


@dataclass
class Given:
    """What one source gives a command: a value per option, and its problems.

    Attributes:
        root: The command's model is a root model, whose input is its value.
        values: The value given for each option, by its key path.
        origins: Where each value came from, by its key path: its flag,
            ``argument NAME`` or ``$NAME``.
        problems: Each problem of reading, in the order found.
        warnings: What is said on standard error without refusing anything.
        help: Help was asked for; nothing else was read.
        config: The path of the config file the line names, or None.
        template: The path the line names for the config template, ``-`` for
            standard output; or None.
        file: The config file this source is, which a message names with the
            key path of a value; None for any other source.
        held: What the config file holds, as it was read: a mapping in its own
            keys, or a root model's value; ``NOTHING`` where it gives nothing.
    """

    root: bool
    values: dict[Place, object] = field(default_factory=dict)
    origins: dict[Place, str] = field(default_factory=dict)
    problems: list[Misread] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    help: bool = False
    config: str | None = None
    template: str | None = None
    file: str | None = None
    held: object = NOTHING

    @property
    def mapping(self) -> object:
        """What was given as validation takes it.

        A sparse mapping in input keys; for a root model its value, or
        ``NOTHING``.
        """
        if self.file is not None:
            return {} if self.held is NOTHING and not self.root else self.held
        if self.root:
            return self.values.get((), NOTHING)
        given: dict[str, object] = {}
        for path, value in self.values.items():
            holder = given
            for key in path[:-1]:
                holder = typing.cast("dict[str, object]", holder.setdefault(key, {}))
            holder[path[-1]] = value
        return given

    def found(self, option: Option, where: str, value: Callable[[], object]) -> None:
        """Keep an option's value, read now, or why it cannot be read."""
        try:
            read_value = value()
        except ReadError as error:
            self.problems.append(Misread(where, str(error)))
        else:
            self.values[option.path] = read_value
            self.origins[option.path] = where


def read_line(
    options: Sequence[Option],
    defs: Node,
    words: Sequence[str],
    stdin: TextIO | None,
) -> Given:
    """What a command line gives a command.

    Args:
        options: The command's options.
        defs: The definitions of its schema, which ``$ref`` points into.
        words: The words after the command's words.
        stdin: Standard input, which ``@-`` reads; None where it is closed.
    """
    words = list(words)
    given = Given(root=any(not option.path for option in options))
    ended = words.index("--") if "--" in words else len(words)
    if any(word in HELP or word.startswith("--help=") for word in words[:ended]):
        given.help = True
        return given
    scan = _Scan(options, defs, words, given)
    scan.run()
    once = _Input(stdin)
    for option in options:
        uses = scan.uses.get(option.name)
        if not uses:
            continue
        if option.secret and any(use.texts[0][:1] != "@" for use in uses):
            given.warnings.append(_visible(option))
        value = functools.partial(_value, option, uses, defs, once)
        given.found(option, named(option), value)
    return given


def named(option: Option) -> str:
    """How a message names an option.

    Its long flag; ``--window-*`` for the flags of a nested model; ``argument
    NAME`` for a positional one; its name where it has no flag.
    """
    if option.positional:
        return f"argument {option.name.upper()}"
    if option.kind == "nested":
        return f"{option.flag}-*"
    return option.flag or option.name


class _Use(NamedTuple):
    """One use of an option: the texts given, or the value its flag stands for."""

    texts: tuple[str, ...]
    value: object = None


def secret_flags(options: Iterable[Option]) -> list[str]:
    """The long flags of the secret options, the longest first."""
    return sorted(
        (o.flag for o in options if o.secret and o.kind != "nested" and o.flag),
        key=len,
        reverse=True,
    )


def secret_flag(word: str, secrets: Iterable[str]) -> str | None:
    """The secret option's long flag a word starts with and goes on from; else None.

    The word is read past its dashes and what looks like one. What follows the
    flag in it is the secret, typed without ``=``. ``secrets`` are long flags,
    the longest first, so that the longest that fits is taken.
    """
    typed = word.lstrip(f"-{LOOK_ALIKES}")
    return next(
        (f for f in secrets if typed.startswith(f[2:]) and typed != f[2:]), None
    )


def secret_short(word: str, options: Iterable[Option]) -> str | None:
    """The short flags a word runs through up to a secret option's, if it goes on.

    The word is read past its dashes and what looks like one. Short switches
    may stand before the secret option's letter, as in ``-vtVALUE``; what
    follows that letter is the secret, typed without a space. The answer is
    the word up to and with the letter, behind one dash; None where the word
    reaches no secret option's letter that way, or ends at it. ``options``
    are those of one command: a letter is another option in another command.
    """
    shorts = {o.short[1]: o for o in options if o.short and o.kind != "nested"}
    typed = word.lstrip(f"-{LOOK_ALIKES}")
    for at, letter in enumerate(typed[:-1]):
        option = shorts.get(letter)
        if option is None:
            return None
        if option.secret:
            return f"-{typed[: at + 1]}"
        if option.kind != "switch":
            return None
    return None


class _Scan:
    """The words of a line, gone through once: each option's uses, and the problems."""

    def __init__(
        self,
        options: Sequence[Option],
        defs: Node,
        words: list[str],
        given: Given,
    ) -> None:
        self.defs = defs
        self.words = words
        self.at = 0
        self.given = given
        self.uses: dict[str, list[_Use]] = {}
        self.flags = {
            flag: option
            for option in options
            if option.kind != "nested"
            for flag in (option.flag, option.short, option.negative)
            if flag is not None
        }
        self.secrets = secret_flags(options)
        self.options = options
        self.slots = [
            option
            for option in options
            if option.positional and option.kind in {"text", "repeated"}
        ]

    def run(self) -> None:
        positional: list[str] = []
        ended = False
        while self.at < len(self.words):
            word = self.words[self.at]
            self.at += 1
            if ended or _is_value(word):
                positional.append(word)
            elif word == "--":
                ended = True
            elif word[0] in LOOK_ALIKES:
                self.look_alike(word)
            elif word.startswith("--") and _letter(word[2:3]):
                self.long(word)
            elif _letter(word[1]):
                self.short(word)
            else:
                self.refuse(word)
        self.fill(positional)

    def long(self, word: str) -> None:
        flag, equals, text = word.partition("=")
        attached = text if equals else None
        option = self.flags.get(flag)
        if option is not None:
            self.use(option, flag, attached)
            return
        if flag == "--config":
            self.given.config = self.file(flag, attached, self.given.config)
            return
        if flag == "--generate-config":
            self.given.template = self.file(flag, attached, self.given.template)
            return
        if attached is None:
            self.pass_over()
        if not self.secret(flag):
            self.problem(flag, f"no such option{self.nearest(flag)}")

    def file(self, flag: str, attached: str | None, before: str | None) -> str | None:
        """The path a flag of a file names, which is given once; else the one before.

        Two config files could be meant merged or replacing, and a template is
        written once.
        """
        if attached is None:
            texts = self.taken(1)
            if not texts:
                self.problem(flag, _needed(flag, ended=self.at == len(self.words)))
                return before
            attached = texts[0]
        if not attached:
            self.problem(flag, "names no file")
        elif before is not None:
            self.problem(flag, "is given twice; it names one file")
        else:
            return attached
        return before

    def short(self, word: str) -> None:
        flag = word[:2]
        option = self.flags.get(flag)
        if word == flag:
            if option is None:
                self.pass_over()
                self.problem(flag, "no such option")
            else:
                self.use(option, word, None)
            return
        head, equals, _ = word.partition("=")
        if not equals:
            self.pass_over()
        letters = head[1:]
        if option is not None and option.kind != "switch":
            self.problem(flag, "a short flag takes its value from the next word")
        elif self.secret(head):
            pass
        elif len(letters) > 1 and letters.isascii() and letters.isalpha():
            if all(f"-{letter}" in self.flags for letter in letters):
                split = " ".join(f"-{letter}" for letter in letters)
                said = f"not an option (short flags are not combined; write {split})"
                self.problem(head, said)
                return
            advice = self.nearest(f"-{head}") or " (a long option starts with --)"
            self.problem(head, f"not an option{advice}")
        elif option is not None:
            self.problem(flag, "takes no value")
        else:
            self._refuse(head)

    def refuse(self, word: str) -> None:
        head, equals, _ = word.partition("=")
        if not equals:
            self.pass_over()
        self._refuse(head)

    def _refuse(self, head: str) -> None:
        if not self.secret(head):
            said = "a value that starts with a dash is written --name=VALUE"
            self.problem(head, f"not an option ({said})")

    def look_alike(self, word: str) -> None:
        """Refuse a word that starts with a dash that only looks like ``-``."""
        head, equals, _ = word.partition("=")
        if not equals:
            self.pass_over()
        if not self.secret(head):
            first = word[0]
            said = f"the {unicodedata.name(first).lower()} U+{ord(first):04X}"
            message = f"not an option (it starts with {said}; an option starts with --)"
            self.problem(head, message)

    def secret(self, head: str) -> bool:
        """Refuse a word that starts with a secret option's flag at that flag.

        What follows the flag in the word is the secret, typed without ``=``;
        the word is not named. Return whether the word was refused so.
        """
        flag = secret_flag(head, self.secrets)
        if flag is not None:
            self.problem(flag, f"a value is written {flag}=VALUE or as the next word")
            return True
        short = secret_short(head, self.options)
        if short is not None:
            self.problem(short, "a short flag takes its value from the next word")
        return short is not None

    def nearest(self, flag: str) -> str:
        """The advice that names the long flag nearest to one, or nothing."""
        known = [f for f in [*self.flags, *RESERVED] if f.startswith("--")]
        close = difflib.get_close_matches(flag, known, n=1)
        return f"; did you mean {close[0]}?" if close else ""

    def use(self, option: Option, flag: str, attached: str | None) -> None:
        if option.kind == "switch":
            self.switch(option, flag, attached)
        elif option.kind == "tuple":
            self.fixed(option, flag, attached)
        elif attached is not None:
            self.add(option, _Use((attached,)))
        else:
            texts = self.taken(1)
            if texts:
                self.add(option, _Use(texts))
            else:
                self.needs(option, flag, 1)

    def switch(self, option: Option, flag: str, attached: str | None) -> None:
        if attached is not None:
            if flag == option.negative:
                self.problem(flag, "takes no value")
            else:
                self.add(option, _Use((attached,)))
            return
        following = self.words[self.at] if self.at < len(self.words) else ""
        meant = read(following, option.places[0], self.defs)
        if meant is not None and not isinstance(meant, bool):
            self.add(option, _Use((), flag != option.negative))
            return
        # The word was meant as the switch's value, and is passed over.
        self.at += 1
        if flag == option.negative and meant is not None:
            meant = not meant
        said = f"{option.flag}={json.dumps(meant)}"
        if meant is not None:
            said += f" or {option.flag if meant else option.negative}"
        self.problem(flag, f"takes no value as the next word; write {said}")

    def fixed(self, option: Option, flag: str, attached: str | None) -> None:
        count = len(option.places)
        if attached is None:
            texts = self.taken(count)
            if len(texts) == count:
                self.add(option, _Use(texts))
            else:
                self.needs(option, flag, count)
        elif attached in NULL and _takes_null(option, self.defs):
            self.add(option, _Use((), None))
        elif count == 1:
            self.add(option, _Use((attached,)))
        else:
            self.problem(flag, f"takes {count} values, as the words after it")

    def taken(self, count: int) -> tuple[str, ...]:
        """The next words, up to ``count``, while each is a value."""
        texts: list[str] = []
        while (
            len(texts) < count
            and self.at < len(self.words)
            and _is_value(self.words[self.at])
        ):
            texts.append(self.words[self.at])
            self.at += 1
        return tuple(texts)

    def needs(self, option: Option, flag: str, count: int) -> None:
        if count > 1:
            self.problem(flag, f"needs {count} values")
            return
        ended = self.at == len(self.words)
        self.problem(flag, _needed(str(option.flag), ended=ended))
        if option.secret:
            self.pass_over()

    def pass_over(self) -> None:
        """Pass over the next word without naming it, unless the line reads it.

        It can be the value of the word before it, a secret among them, which a
        word of its own would quote. ``--``, a flag of the command and a
        reserved flag are read as themselves.
        """
        if self.at == len(self.words):
            return
        following = self.words[self.at].partition("=")[0]
        if following not in {"--", *self.flags, *RESERVED}:
            self.at += 1

    def fill(self, positional: list[str]) -> None:
        """Give the positional values to the positional options, in their order."""
        slots = list(self.slots)
        extra = 0
        for word in positional:
            if not slots:
                extra += 1
                continue
            self.add(slots[0], _Use((word,)))
            if slots[0].kind == "text":
                slots.pop(0)
        if extra:
            takes = ", ".join(o.name.upper() for o in self.slots) or "none"
            message = f"{extra} more than the command takes (it takes {takes})"
            self.problem("arguments", message)

    def add(self, option: Option, use: _Use) -> None:
        self.uses.setdefault(option.name, []).append(use)

    def problem(self, where: str, message: str) -> None:
        self.given.problems.append(Misread(where, message))


class _Input:
    """Standard input, which one option of a line may read."""

    def __init__(self, stream: TextIO | None) -> None:
        self.stream = stream
        self.reader: str | None = None

    def text(self, path: str, reader: str) -> str:
        """The text of the file at a path, or of standard input for ``-``.

        A leading byte-order mark is dropped, as a settings file drops it. A
        file is read with its line endings as they are.

        Raises:
            ReadError: No file is named, it cannot be read as text, or standard
                input is closed or read already.
        """
        if not path:
            msg = "no file is named after @ (@PATH reads a file, @- standard input)"
            raise ReadError(msg)
        if path != "-":
            return _file_text(path).removeprefix(_MARK)
        if self.stream is None:
            msg = "standard input is closed"
            raise ReadError(msg)
        if self.reader is not None:
            msg = f"standard input is read once, and {self.reader} reads it"
            raise ReadError(msg)
        self.reader = reader
        try:
            return self.stream.read().removeprefix(_MARK)
        except (OSError, ValueError):
            msg = "standard input cannot be read as text"
            raise ReadError(msg) from None


def _value(option: Option, uses: list[_Use], defs: Node, stdin: _Input) -> object:
    """An option's value from its uses: the last one's, or each one's item."""
    last = uses[-1]
    if not last.texts:
        return last.value
    if option.kind == "repeated":
        return _items(option, [use.texts[0] for use in uses], defs)
    places = option.places
    if option.kind == "tuple":
        pairs = zip(last.texts, places, strict=True)
        return [read(text, place, defs) for text, place in pairs]
    text = last.texts[0]
    if option.kind == "json":
        return _document(option, text, stdin)
    if option.secret and text[:1] == "@":
        text = _unended(stdin.text(text[1:], named(option)))
    return read(text, places[0], defs)


def _document(option: Option, text: str, stdin: _Input) -> object:
    """A JSON option's value: its document, a settings file's or standard input's.

    Raises:
        ReadError: It cannot be read, or the file holds no document.
    """
    if text[:1] != "@":
        return document(text)
    if text[1:] in {"", "-"}:
        return document(stdin.text(text[1:], named(option)))
    contents = read_file(text[1:])
    if contents.empty is not None:
        msg = f"the file holds no value; {contents.empty}"
        raise ReadError(msg)
    return contents.value


def _unended(text: str) -> str:
    """A text without one line ending at its end, CR LF or LF; a lone CR stays."""
    if text.endswith("\r\n"):
        return text[:-2]
    return text.removesuffix("\n")


def _visible(option: Option) -> str:
    """The warning for a secret typed as a flag's value, with the other ways."""
    flag = named(option)
    ways = [f"{flag} @FILE", f"{flag} @- (standard input)"]
    if option.envvar is not None:
        ways.append(f"${option.envvar}")
    if option.kind == "text" and option.required:
        ways.append("at the prompt")
    said = f"{', '.join(ways[:-1])} or {ways[-1]}"
    return (
        f"{flag}: a secret given on the command line is visible to other users of "
        f"this machine; give it as {said}"
    )


def _items(option: Option, texts: list[str], defs: Node) -> list[object] | None:
    """A repeated option's list; ``[]`` alone is the empty list, null alone None."""
    if len(texts) == 1:
        if texts[0] == "[]":
            return []
        if texts[0] in NULL and _takes_null(option, defs):
            return None
    else:
        item = kinds(option.places[0], defs)
        null_alone = _takes_null(option, defs) and not (item & {"null", "string"})
        if any(text == "[]" or (null_alone and text in NULL) for text in texts):
            msg = "[] and null stand alone; they are not given beside items"
            raise ReadError(msg)
    return [read(text, option.places[0], defs) for text in texts]


def _needed(flag: str, *, ended: bool) -> str:
    """Why an option that takes a value has none: the line ended, or a dash came."""
    if ended:
        return "needs a value"
    return f"needs a value (a value that starts with a dash is written {flag}=VALUE)"


def _takes_null(option: Option, defs: Node) -> bool:
    return "null" in kinds(typing.cast("Node", option.node), defs)


def _is_value(word: str) -> bool:
    """Whether a word is a value: no dash first, a lone dash, or a dash and a digit.

    A word that starts with a dash that looks like ``-`` is none.
    """
    first = word[:1]
    if first == "-":
        return word == "-" or word[1] in "0123456789."
    return not first or first not in LOOK_ALIKES


def _letter(char: str) -> bool:
    return char.isascii() and char.isalpha()


def _file_text(path: str) -> str:
    try:
        with Path(path).open(encoding="utf-8", newline="") as stream:
            return stream.read()
    except UnicodeDecodeError:
        msg = "the file is not UTF-8 text"
    except OSError as error:
        msg = f"the file cannot be read: {error.strerror or type(error).__name__}"
    raise ReadError(msg)
