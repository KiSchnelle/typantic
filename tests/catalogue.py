"""Pydantic field types, each with inputs it takes and inputs it turns down.

An ``Entry`` declares one field, or one whole model, the way a model author
writes it, and states what pydantic does with it under
``Model.model_validate(given, strict=False)``: samples that validate, the Python
value each becomes, and inputs that are rejected. ``test_catalogue.py`` holds
every statement against the installed pydantic.

Iterate ``ALL`` (``ENTRIES`` for the hand-written entries alone), build the model
with ``model_for`` and the input with ``given_for``, read the result with
``value_of`` and compare it with ``same``.
"""

import base64
import dataclasses
import enum
import functools
import math
import numbers
import re
from collections import Counter, OrderedDict, defaultdict, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import KW_ONLY, InitVar, dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from ipaddress import IPv4Address, IPv4Network, IPv6Address
from pathlib import Path
from typing import (
    Annotated,
    Any,
    Final,
    Literal,
    NamedTuple,
    NewType,
    Protocol,
    Self,
    TypedDict,
    get_args,
    get_origin,
    runtime_checkable,
)
from uuid import UUID

from pydantic import (
    AfterValidator,
    AliasChoices,
    AliasPath,
    AnyUrl,
    AwareDatetime,
    Base64Bytes,
    Base64Str,
    BaseModel,
    BeforeValidator,
    ByteSize,
    ConfigDict,
    DirectoryPath,
    Discriminator,
    EncodedBytes,
    EncoderProtocol,
    Field,
    FilePath,
    FiniteFloat,
    FutureDatetime,
    HttpUrl,
    InstanceOf,
    Json,
    NaiveDatetime,
    NegativeInt,
    NewPath,
    NonNegativeInt,
    PastDatetime,
    PlainValidator,
    PositiveFloat,
    PositiveInt,
    PostgresDsn,
    RootModel,
    Secret,
    SecretBytes,
    SecretStr,
    SkipValidation,
    Strict,
    StrictInt,
    StringConstraints,
    Tag,
    ValidationError,
    ValidationInfo,
    WithJsonSchema,
    WrapValidator,
    create_model,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel
from pydantic.dataclasses import dataclass as pydantic_dataclass
from pydantic.json_schema import SkipJsonSchema
from pydantic.networks import IPvAnyAddress
from pydantic_core import core_schema

from typantic.markers import AppliesWhen


class _Sentinel(enum.Enum):
    REQUIRED = "required"
    UNSET = "unset"


# The default of a field that has none.
REQUIRED: Final = _Sentinel.REQUIRED
# "Not stated", where None is a value of its own.
UNSET: Final = _Sentinel.UNSET

# The name of the one field of a field entry's model.
FIELD: Final = "value"

# Samples of entries tagged `filesystem` are paths relative to this directory:
# validate them with it as the working directory.
FILESYSTEM_ROOT: Final = Path(__file__).parent


@dataclass(frozen=True)
class Factory:
    """A default made by calling ``fn``: the field's ``default_factory``."""

    fn: Callable[[], Any]


@dataclass(frozen=True)
class Sample:
    """An input that validates.

    Attributes:
        given: What a config file or a web form can send: None, bool, int, float,
            str, list and dict with string keys, nothing else. A non-finite float
            only in an entry tagged ``non-finite``.
        expect: The Python value pydantic makes of it, when stated.
    """

    given: Any
    expect: Any = UNSET


@dataclass(frozen=True)
class Bad:
    """An input pydantic rejects.

    Attributes:
        given: The input, built from the same types as a sample's.
        client: Whether the declared type and constraints alone predict the
            rejection: a wrong JSON type, a bound, a pattern, a value that is not
            a member, a datetime on the wrong side of now. False when only a
            validator function or the filesystem decides.
    """

    given: Any
    client: bool


@dataclass(frozen=True, eq=False)
class Entry:
    """One field, or one whole model, with what pydantic does with its input.

    A field entry gives ``annotation`` (and ``default``, ``config``); its model has
    the single field ``value``. An entry about a whole model gives ``build``.

    Attributes:
        id: Unique, stable, lowercase kebab-case; ``<wrapper>/<base id>`` for a
            composed entry.
        annotation: The field's annotation, exactly as a model author writes it.
        default: ``REQUIRED``, a ``Factory``, or the default value itself.
        config: The ``ConfigDict`` entries the one-field model needs.
        build: Returns the model class of an entry about a whole model. Its
            samples give the whole input, and state ``expect`` as the mapping of
            field name to value, or as the root value of a root model.
        valid: Samples that validate.
        invalid: Inputs that are rejected.
        no_input: What validating no input yields, where ``default`` does not say
            it: the validated form of a default, or the fields of a whole model.
            A whole model that leaves it unset rejects empty input.
        tags: Words from ``TAGS``.
        note: What pydantic does here that the declaration does not show.
    """

    id: str
    annotation: Any = UNSET
    _: KW_ONLY
    default: Any = REQUIRED
    config: Mapping[str, Any] = field(default_factory=dict)
    build: Callable[[], type[BaseModel]] | None = None
    valid: tuple[Sample, ...] = ()
    invalid: tuple[Bad, ...] = ()
    no_input: Any = UNSET
    tags: tuple[str, ...] = ()
    note: str = ""


def client_side(*givens: Any) -> tuple[Bad, ...]:
    """Inputs the declared type and constraints alone rule out."""
    return tuple(Bad(given, client=True) for given in givens)


def server_side(*givens: Any) -> tuple[Bad, ...]:
    """Inputs only a validator function or the filesystem rules out."""
    return tuple(Bad(given, client=False) for given in givens)


@functools.cache
def model_for(entry: Entry) -> type[BaseModel]:
    """The model an entry describes: built once, with the one field ``value``."""
    if entry.build is not None:
        return entry.build()
    if entry.default is REQUIRED:
        default = ...
    elif isinstance(entry.default, Factory):
        default = Field(default_factory=entry.default.fn)
    else:
        default = entry.default
    name = "".join(part.title() for part in re.split(r"[-/]", entry.id))
    return create_model(
        name,
        __config__=ConfigDict(**entry.config),
        **{FIELD: (entry.annotation, default)},
    )


def given_for(entry: Entry, sample: Sample | Bad) -> Any:
    """The whole input of a sample: what ``model_validate`` receives.

    A mapping, except for a whole model that takes another shape (the root value
    of a root model, a string a model validator parses).
    """
    return sample.given if entry.build is not None else {FIELD: sample.given}


_SPELLINGS: Final[Mapping[str, Callable[[bytes], str]]] = {
    "utf8": bytes.decode,
    "hex": bytes.hex,
    "base64": lambda raw: base64.b64encode(raw).decode(),
}


def as_given(entry: Entry, value: Any) -> Any:
    """A value of an entry in the form input that validates to it takes.

    A dict with bytes keys has each key spelled as the string the entry's
    ``val_json_bytes`` reads as those bytes, and a dataclass instance is the
    mapping of the fields input sets: one declared with ``init=False`` takes
    none. Any other value is itself.
    """
    if isinstance(value, dict) and any(isinstance(key, bytes) for key in value):
        spell = _SPELLINGS[entry.config.get("val_json_bytes", "utf8")]
        return {
            (spell(key) if isinstance(key, bytes) else key): as_given(entry, item)
            for key, item in value.items()
        }
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            part.name: as_given(entry, getattr(value, part.name))
            for part in dataclasses.fields(value)
            if part.init
        }
    return value


def value_of(entry: Entry, instance: BaseModel) -> Any:
    """What a validated instance holds, in the form a sample's ``expect`` states."""
    if entry.build is None:
        return getattr(instance, FIELD)
    if isinstance(instance, RootModel):
        return instance.root
    return dict(instance)


def no_input_for(entry: Entry) -> Any:
    """What validating no input yields: ``REQUIRED`` when it must fail."""
    if entry.no_input is not UNSET:
        return entry.no_input
    if entry.build is not None:
        return REQUIRED
    if isinstance(entry.default, Factory):
        return entry.default.fn()
    return entry.default


def same(left: Any, right: Any) -> bool:
    """Whether two values are equal and of the same types, all the way down.

    ``==`` alone blurs what the catalogue pins: ``1 == 1.0 == True``, NaN differs
    from itself, ``0.0 == -0.0``, ``Decimal("1.5") == Decimal("1.50")`` and an
    aware datetime equals any other spelling of its instant. Mappings compare in
    order.
    """
    if type(left) is not type(right):
        return False
    if isinstance(left, (set, frozenset)):
        return left == right and _types(left) == _types(right)
    parts = _parts(left)
    if parts is None:
        return _exact(left) == _exact(right)
    others = _parts(right)
    return len(parts) == len(others) and all(map(same, parts, others))


def _types(values: Iterable[Any]) -> Counter[type]:
    return Counter(type(value) for value in values)


def _parts(value: Any) -> list[Any] | None:
    """The ordered parts of a structured value; None for a leaf."""
    if isinstance(value, BaseModel):
        return list(dict(value).items())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return [getattr(value, part.name) for part in dataclasses.fields(value)]
    if isinstance(value, Mapping):
        return list(value.items())
    if isinstance(value, (list, tuple, deque)):
        return list(value)
    return None


def _exact(value: Any) -> Any:
    """A stand-in for a leaf whose ``==`` tells apart what the leaf's own blurs."""
    if isinstance(value, float):
        return "NaN" if math.isnan(value) else (value, math.copysign(1.0, value))
    if isinstance(value, Decimal):
        return value.as_tuple()
    if isinstance(value, (datetime, time)):
        return (value, value.utcoffset())
    return value


# What an entry is about: the sections below, and `composed` for a generated one.
SECTIONS: Final = frozenset(
    {
        "scalar",
        "enum",
        "literal",
        "constraint",
        "container",
        "structure",
        "union",
        "alias",
        "validator",
        "schema",
        "default",
        "secret",
        "encoding",
        "opaque",
        "composed",
    }
)

# What a consumer must know before it uses an entry's samples. A composed entry
# keeps these from its base entry.
TRAITS: Final = frozenset(
    {
        "clock",  # the verdict depends on the current time
        "filesystem",  # samples are paths relative to FILESYSTEM_ROOT
        "loose",  # a validator function takes input outside the declared type
        "non-finite",  # samples or the default hold infinity or NaN
        "not-understood",  # pydantic's JSON schema does not say how input is read
        "secret",  # the value is a secret
        "strict",  # declared strict: lax input passes only through strict=False
    }
)

# How a field or model is declared beyond its plain type.
MARKS: Final = frozenset(
    {
        "use-enum-values",
        "ge",
        "gt",
        "le",
        "lt",
        "multiple-of",
        "allow-inf-nan",
        "min-length",
        "max-length",
        "pattern",
        "transform",
        "min-items",
        "max-items",
        "max-digits",
        "decimal-places",
        "field-strict",
        "model-strict",
        "constrained-key",
        "root-model",
        "extra-allow",
        "extra-forbid",
        "extra-ignore",
        "typed-extra",
        "frozen",
        "applies-when",
        "discriminator",
        "nested-discriminator",
        "callable-discriminator",
        "left-to-right",
        "field-alias",
        "validation-alias",
        "alias-choices",
        "alias-path",
        "alias-generator",
        "populate-by-name",
        "validate-by-name",
        "by-name-only",
        "annotated-validator",
        "field-validator",
        "model-validator",
        "before",
        "after",
        "wrap",
        "plain",
        "custom-type",
        "json-schema-info",
        "with-json-schema",
        "skip-json-schema",
        "factory-data",
        "validate-default",
        "with-info",  # a validator function takes ValidationInfo
        "init-var",  # a dataclass that takes an InitVar
        "copied-default",  # no input yields a copy of the default, not the object
    }
)

# Where a composed entry puts its base entry.
WRAPPERS: Final = frozenset(
    {
        "in-list",
        "in-set",
        "in-dict",
        "in-tuple",
        "in-variadic-tuple",
        "in-optional",
        "in-union",
        "in-model",
        "in-list-of-models",
        "in-dict-of-models",
    }
)

# `rep`: the representative of a kind of node, the base of composed entries.
# `python-only`: no input a config file or a web form can send validates.
TAGS: Final = SECTIONS | TRAITS | MARKS | WRAPPERS | {"rep", "python-only"}


class Mirrored(EncoderProtocol):
    """An encoder of the author's own: the bytes are given reversed."""

    @classmethod
    def decode(cls, data: bytes) -> bytes:
        return data[::-1]

    @classmethod
    def encode(cls, value: bytes) -> bytes:
        return value[::-1]

    @classmethod
    def get_json_format(cls) -> str:
        return "mirrored"


MIRRORED_BYTES: Final = Annotated[bytes, EncodedBytes(encoder=Mirrored)]
BASE64_BY_NAME: Final = Annotated[str, Field(json_schema_extra={"format": "base64"})]


# Scalars.
_SCALARS = (
    Entry(
        "bool",
        bool,
        valid=(
            Sample(True, True),
            Sample(False, False),
            Sample("yes", True),
            Sample(0, False),
        ),
        invalid=client_side("maybe", 2, 0.5, None, []),
        tags=("scalar", "rep"),
        note=(
            "Lax mode reads 0 and 1, also as floats, and the words true, false, "
            "yes, no, on, off, y, n, t, f in any case."
        ),
    ),
    Entry(
        "int",
        int,
        valid=(
            Sample(5, 5),
            Sample("7", 7),
            Sample(" 5.0 ", 5),
            Sample("1_000", 1000),
            Sample(3.0, 3),
            Sample(True, 1),
        ),
        invalid=client_side("abc", "1e3", 1.5, None, [1]),
        tags=("scalar", "rep"),
        note=(
            "Lax mode reads whole floats, booleans and numeric strings, with "
            "surrounding spaces, underscores or a zero fraction."
        ),
    ),
    Entry(
        "float",
        float,
        valid=(
            Sample(1.5, 1.5),
            Sample(2, 2.0),
            Sample("3.5", 3.5),
            Sample("1e3", 1000.0),
        ),
        invalid=client_side("abc", None, [1.0]),
        tags=("scalar", "rep"),
    ),
    Entry(
        "float-non-finite",
        float,
        valid=(
            Sample(math.inf, math.inf),
            Sample(-math.inf, -math.inf),
            Sample(math.nan, math.nan),
            Sample("Infinity", math.inf),
            Sample("-Infinity", -math.inf),
            Sample("NaN", math.nan),
            Sample("1e400", math.inf),
        ),
        tags=("scalar", "non-finite"),
        note="A float takes infinity and NaN, also spelled as strings.",
    ),
    Entry(
        "float-edge-values",
        float,
        valid=(
            Sample(-0.0, -0.0),
            Sample("-0", -0.0),
            Sample(1e300, 1e300),
            Sample(5e-324, 5e-324),
            Sample(2**53 + 1, float(2**53)),
        ),
        invalid=client_side("1,5"),
        tags=("scalar",),
        note="The sign of zero survives; an integer beyond 2**53 is rounded.",
    ),
    Entry(
        "str",
        str,
        valid=(Sample("abc", "abc"), Sample("", "")),
        invalid=client_side(5, 1.5, True, None, ["a"]),
        tags=("scalar", "rep"),
        note="Lax mode never makes a string of a number or a boolean.",
    ),
    Entry(
        "bytes",
        bytes,
        valid=(Sample("abc", b"abc"), Sample("", b"")),
        invalid=client_side(5, None, ["a"]),
        tags=("scalar", "rep"),
        note="A string becomes its UTF-8 encoding.",
    ),
    Entry(
        "bytes-output-base64",
        bytes,
        config={"ser_json_bytes": "base64"},
        valid=(Sample("abc", b"abc"), Sample("/wA=", b"/wA=")),
        invalid=client_side(5, None),
        tags=("scalar",),
        note="The setting is about output: a string is still read as UTF-8.",
    ),
    Entry(
        "bytes-input-hex",
        bytes,
        config={"val_json_bytes": "hex"},
        valid=(Sample("ff00", b"\xff\x00"), Sample("", b"")),
        invalid=client_side("xyz", "f", 5),
        tags=("scalar",),
        note="A string is read as pairs of hexadecimal digits.",
    ),
    Entry(
        "bytes-input-base64",
        bytes,
        config={"val_json_bytes": "base64"},
        valid=(Sample("/wA=", b"\xff\x00"), Sample("aGk", b"hi")),
        invalid=client_side("not base64!", 5),
        tags=("scalar",),
        note="A string is read as Base64, with or without its padding.",
    ),
    Entry(
        "bytes-input-hex-output-base64",
        bytes,
        config={"val_json_bytes": "hex", "ser_json_bytes": "base64"},
        valid=(Sample("ff00", b"\xff\x00"),),
        invalid=client_side("/wA=", 5),
        tags=("scalar",),
        note="Input and output each follow their own setting.",
    ),
    Entry(
        "decimal",
        Decimal,
        valid=(
            Sample("1.50", Decimal("1.50")),
            Sample(5, Decimal(5)),
            Sample(2.5, Decimal("2.5")),
            Sample("1E+30", Decimal("1E+30")),
        ),
        invalid=client_side("abc", "NaN", True, None),
        tags=("scalar", "rep"),
        note=(
            "A float goes through its repr, so 5.0 gives Decimal('5.0'). NaN and "
            "infinity are rejected, and so is a boolean, which int accepts."
        ),
    ),
    Entry(
        "complex",
        complex,
        valid=(
            Sample("1+2j", complex(1, 2)),
            Sample(5, complex(5, 0)),
            Sample(1.5, complex(1.5, 0)),
        ),
        invalid=client_side("abc", "1 + 2j", None, [1, 2]),
        tags=("scalar",),
    ),
    Entry(
        "uuid",
        UUID,
        valid=(
            Sample(
                "12345678-1234-5678-1234-567812345678",
                UUID("12345678-1234-5678-1234-567812345678"),
            ),
            Sample(
                "12345678123456781234567812345678",
                UUID("12345678-1234-5678-1234-567812345678"),
            ),
        ),
        invalid=client_side("not-a-uuid", 5, None),
        tags=("scalar",),
    ),
    Entry(
        "path",
        Path,
        valid=(
            Sample("/tmp/x", Path("/tmp/x")),
            Sample("relative/x", Path("relative/x")),
            Sample("", Path()),
        ),
        invalid=client_side(5, None, ["a"]),
        tags=("scalar", "rep"),
        note="The empty string is the current directory.",
    ),
    Entry(
        "file-path",
        FilePath,
        valid=(Sample("catalogue.py", Path("catalogue.py")),),
        invalid=server_side("absent.txt", ".") + client_side(5),
        tags=("scalar", "filesystem"),
        note="Only the filesystem knows whether the path is a file.",
    ),
    Entry(
        "directory-path",
        DirectoryPath,
        valid=(Sample(".", Path()),),
        invalid=server_side("catalogue.py", "absent") + client_side(5),
        tags=("scalar", "filesystem"),
    ),
    Entry(
        "new-path",
        NewPath,
        valid=(Sample("absent.txt", Path("absent.txt")),),
        invalid=server_side("catalogue.py", "absent/absent.txt") + client_side(5),
        tags=("scalar", "filesystem"),
        note="The path must not exist, and its parent must.",
    ),
    Entry(
        "date",
        date,
        valid=(
            Sample("2024-01-02", date(2024, 1, 2)),
            Sample("2024-01-02T00:00:00", date(2024, 1, 2)),
            Sample(0, date(1970, 1, 1)),
        ),
        invalid=client_side("2024-13-01", "2024-01-02T10:00:00", 1700000000, None),
        tags=("scalar",),
        note="A datetime string or a unix timestamp passes when it is midnight.",
    ),
    Entry(
        "datetime",
        datetime,
        valid=(
            Sample("2024-01-02T03:04:05", datetime(2024, 1, 2, 3, 4, 5)),
            Sample("2024-01-02T03:04:05Z", datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)),
            Sample("2024-01-02", datetime(2024, 1, 2)),
            Sample(1700000000, datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC)),
        ),
        invalid=client_side("not a date", None, []),
        tags=("scalar", "rep"),
        note="A number is a unix timestamp and gives an aware datetime.",
    ),
    Entry(
        "datetime-aware",
        AwareDatetime,
        valid=(
            Sample(
                "2024-01-02T03:04:05+01:00",
                datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=1))),
            ),
            Sample(1700000000, datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC)),
        ),
        invalid=client_side("2024-01-02T03:04:05"),
        tags=("scalar",),
    ),
    Entry(
        "datetime-naive",
        NaiveDatetime,
        valid=(Sample("2024-01-02T03:04:05", datetime(2024, 1, 2, 3, 4, 5)),),
        invalid=client_side("2024-01-02T03:04:05Z", 1700000000),
        tags=("scalar",),
        note="A number is rejected: a unix timestamp is always aware.",
    ),
    Entry(
        "datetime-past",
        PastDatetime,
        valid=(Sample("2000-01-01T00:00:00", datetime(2000, 1, 1)),),
        invalid=client_side("2999-01-01T00:00:00"),
        tags=("scalar", "clock"),
    ),
    Entry(
        "datetime-future",
        FutureDatetime,
        valid=(Sample("2999-01-01T00:00:00", datetime(2999, 1, 1)),),
        invalid=client_side("2000-01-01T00:00:00"),
        tags=("scalar", "clock"),
    ),
    Entry(
        "time",
        time,
        valid=(
            Sample("03:04:05", time(3, 4, 5)),
            Sample("03:04", time(3, 4)),
            Sample(3600, time(1, 0, tzinfo=UTC)),
        ),
        invalid=client_side("25:00:00", 86400, None),
        tags=("scalar",),
        note="A number is seconds since midnight and gives an aware time.",
    ),
    Entry(
        "timedelta",
        timedelta,
        valid=(
            Sample("P1DT2H", timedelta(days=1, hours=2)),
            Sample("01:30:00", timedelta(hours=1, minutes=30)),
            Sample(90, timedelta(seconds=90)),
            Sample(1.5, timedelta(seconds=1.5)),
            Sample(True, timedelta(seconds=1)),
        ),
        invalid=client_side("soon", "90", None),
        tags=("scalar",),
        note="A number is seconds, a boolean too; a numeric string is rejected.",
    ),
    Entry(
        "byte-size",
        ByteSize,
        valid=(
            Sample("1 KiB", ByteSize(1024)),
            Sample("1.5MB", ByteSize(1_500_000)),
            Sample(5, ByteSize(5)),
            Sample("5", ByteSize(5)),
        ),
        invalid=client_side("1 parsec", -1, 1.5, None),
        tags=("scalar",),
    ),
    Entry(
        "url",
        AnyUrl,
        valid=(
            Sample("https://example.com/a?b=1", AnyUrl("https://example.com/a?b=1")),
            Sample("HTTPS://EXAMPLE.com", AnyUrl("https://example.com/")),
        ),
        invalid=client_side("not a url", "example.com", 5),
        tags=("scalar",),
        note="Scheme and host are lowercased and an empty path becomes '/'.",
    ),
    Entry(
        "url-http",
        HttpUrl,
        valid=(Sample("http://example.com", HttpUrl("http://example.com/")),),
        invalid=client_side("ftp://example.com", "", 5),
        tags=("scalar",),
    ),
    Entry(
        "url-postgres",
        PostgresDsn,
        valid=(
            Sample(
                "postgres://user:pw@host:5432/db",
                PostgresDsn("postgres://user:pw@host:5432/db"),
            ),
            Sample("postgres://u@h1,h2/db", PostgresDsn("postgres://u@h1,h2/db")),
        ),
        invalid=client_side("mysql://x", 5),
        tags=("scalar",),
        note="A multi-host URL: several hosts share one path.",
    ),
    Entry(
        "ipv4-address",
        IPv4Address,
        valid=(
            Sample("192.168.0.1", IPv4Address("192.168.0.1")),
            Sample(1, IPv4Address("0.0.0.1")),
        ),
        invalid=client_side("256.1.1.1", "::1", None),
        tags=("scalar",),
        note="An integer is the address as a number.",
    ),
    Entry(
        "ipv6-address",
        IPv6Address,
        valid=(Sample("::1", IPv6Address("::1")),),
        invalid=client_side("192.168.0.1", "x"),
        tags=("scalar",),
    ),
    Entry(
        "ip-any-address",
        IPvAnyAddress,
        valid=(
            Sample("192.168.0.1", IPv4Address("192.168.0.1")),
            Sample("::1", IPv6Address("::1")),
        ),
        invalid=client_side("x", None),
        tags=("scalar",),
    ),
    Entry(
        "ipv4-network",
        IPv4Network,
        valid=(
            Sample("192.168.0.0/24", IPv4Network("192.168.0.0/24")),
            Sample("192.168.0.1", IPv4Network("192.168.0.1/32")),
        ),
        invalid=client_side("192.168.0.1/24", "x"),
        tags=("scalar",),
        note="Host bits must be zero; a bare address is a /32 network.",
    ),
    Entry(
        "pattern",
        re.Pattern[str],
        valid=(Sample("^a+$", re.compile("^a+$")),),
        invalid=client_side("(", 5, None),
        tags=("scalar",),
    ),
    Entry(
        "base64-bytes",
        Base64Bytes,
        valid=(Sample("aGVsbG8=", b"hello"),),
        invalid=client_side("not base64!", "aGVsbG8", 5),
        tags=("scalar",),
        note="The input is decoded; padding is required.",
    ),
    Entry(
        "base64-str",
        Base64Str,
        valid=(Sample("aGVsbG8=", "hello"),),
        invalid=client_side("not base64!", 5),
        tags=("scalar",),
    ),
    Entry(
        "format-by-name",
        BASE64_BY_NAME,
        valid=(Sample("aGVsbG8=", "aGVsbG8="), Sample("not base64!", "not base64!")),
        invalid=client_side(5),
        tags=("scalar", "json-schema-info"),
        note="The format is a name the author gives: pydantic decodes nothing.",
    ),
    Entry(
        "bytes-encoded-by-the-author",
        MIRRORED_BYTES,
        valid=(Sample("cba", b"abc"),),
        invalid=client_side(5),
        tags=("encoding", "not-understood"),
        note="The author's encoder decodes the string: here it is reversed.",
    ),
    Entry(
        "any",
        Any,
        valid=(
            Sample(5, 5),
            Sample("x", "x"),
            Sample(None, None),
            Sample([1, {"a": None}], [1, {"a": None}]),
        ),
        tags=("scalar",),
        note="Required, yet None is a value: nothing is invalid.",
    ),
    Entry(
        "object",
        object,
        valid=(Sample(5, 5), Sample(None, None), Sample({"a": [1]}, {"a": [1]})),
        tags=("scalar",),
    ),
)


# Enums and literals.
class Color(enum.Enum):
    RED = "red"
    GREEN = "green"


class Level(enum.Enum):
    LOW = 1
    HIGH = 2


class Priority(enum.IntEnum):
    LOW = 1
    HIGH = 2


class Speed(enum.StrEnum):
    FAST = "fast"
    SLOW = "slow"


class Permission(enum.Flag):
    READ = 1
    WRITE = 2
    EXECUTE = 4


class Bits(enum.IntFlag):
    A = 1
    B = 2
    C = 4


class Corner(enum.Enum):
    TOP_LEFT = (0, 0)
    BOTTOM_RIGHT = (1, 1)


class Padding(enum.Enum):
    NONE = "none"
    EVEN = (1, 1)


_ENUMS = (
    Entry(
        "enum-str",
        Color,
        valid=(Sample("red", Color.RED), Sample("green", Color.GREEN)),
        invalid=client_side("purple", "RED", 1, None),
        tags=("enum", "rep"),
        note="A member is given by its value, never by its name.",
    ),
    Entry(
        "enum-int",
        Level,
        valid=(Sample(1, Level.LOW), Sample(2.0, Level.HIGH), Sample(True, Level.LOW)),
        invalid=client_side("1", 9, None),
        tags=("enum",),
        note="A whole float or a boolean equal to a value passes; '1' does not.",
    ),
    Entry(
        "int-enum",
        Priority,
        valid=(Sample(1, Priority.LOW), Sample("2", Priority.HIGH)),
        invalid=client_side(9, "x"),
        tags=("enum",),
        note="Unlike a plain Enum with int values, a numeric string is read.",
    ),
    Entry(
        "str-enum",
        Speed,
        valid=(Sample("fast", Speed.FAST),),
        invalid=client_side("FAST", 1),
        tags=("enum",),
    ),
    Entry(
        "flag",
        Permission,
        valid=(
            Sample(1, Permission.READ),
            Sample(3, Permission.READ | Permission.WRITE),
            Sample(0, Permission(0)),
        ),
        invalid=client_side(8, "1", "READ"),
        tags=("enum",),
        note="A combination of members is one integer, 0 the empty one.",
    ),
    Entry(
        "int-flag",
        Bits,
        valid=(
            Sample(1, Bits.A),
            Sample(3, Bits.A | Bits.B),
            Sample(8, Bits(8)),
            Sample("1", Bits.A),
        ),
        invalid=client_side("3", "x"),
        tags=("enum",),
        note=(
            "An IntFlag keeps unknown bits, so 8 passes. A string is read only "
            "when it spells one member's value: '1' passes and '3' does not."
        ),
    ),
    Entry(
        "enum-tuple-values",
        Corner,
        invalid=client_side([0, 0], "TOP_LEFT", 0),
        tags=("enum", "python-only"),
        note="A member that holds a tuple equals no JSON value: [0, 0] is a list.",
    ),
    Entry(
        "enum-mixed-values",
        Padding,
        valid=(Sample("none", Padding.NONE),),
        invalid=client_side([1, 1], "EVEN"),
        tags=("enum",),
        note="Only the member that holds a JSON value can be given.",
    ),
    Entry(
        "enum-use-values",
        Color,
        default=Color.GREEN,
        config={"use_enum_values": True},
        valid=(Sample("red", "red"),),
        invalid=client_side("purple"),
        tags=("enum", "use-enum-values"),
        note="The field holds the value, but an unvalidated default stays a member.",
    ),
    Entry(
        "literal-one",
        Literal["only"],
        valid=(Sample("only", "only"),),
        invalid=client_side("other", None),
        tags=("literal",),
    ),
    Entry(
        "literal-several",
        Literal["a", "b", "c"],
        valid=(Sample("a", "a"), Sample("c", "c")),
        invalid=client_side("d", 1, None),
        tags=("literal", "rep"),
    ),
    Entry(
        "literal-mixed",
        Literal["auto", 5, False],
        valid=(
            Sample("auto", "auto"),
            Sample(5, 5),
            Sample(False, False),
            Sample(0, False),
            Sample(5.0, 5),
        ),
        invalid=client_side("5", True, "false", None),
        tags=("literal",),
        note="Members match by equality: 0 gives False and 5.0 gives 5.",
    ),
    Entry(
        "literal-enum-member",
        Literal[Color.RED],
        invalid=client_side("red", "green"),
        tags=("literal", "python-only"),
        note="Python mode takes the member itself only, not its value.",
    ),
    Entry(
        "literal-enum-member-or-str",
        Literal[Color.RED, "auto"],
        valid=(Sample("auto", "auto"),),
        invalid=client_side("red", "green"),
        tags=("literal",),
        note="The member is taken as itself only; the string beside it is given.",
    ),
)


# Constraints.
class StrictInner(BaseModel):
    model_config = ConfigDict(strict=True)

    x: int


_CONSTRAINTS = (
    Entry(
        "int-ge-le",
        Annotated[int, Field(ge=1, le=10)],
        valid=(Sample(1, 1), Sample(10, 10), Sample("5", 5)),
        invalid=client_side(0, 11, "x", None),
        tags=("constraint", "ge", "le", "rep"),
    ),
    Entry(
        "float-gt-lt",
        Annotated[float, Field(gt=0, lt=1)],
        valid=(Sample(0.5, 0.5), Sample("0.25", 0.25)),
        invalid=client_side(0, 1, 1.5),
        tags=("constraint", "gt", "lt"),
    ),
    Entry(
        "int-multiple-of",
        Annotated[int, Field(multiple_of=5)],
        valid=(Sample(10, 10), Sample(0, 0), Sample(-5, -5)),
        invalid=client_side(7),
        tags=("constraint", "multiple-of"),
    ),
    Entry(
        "float-multiple-of",
        Annotated[float, Field(multiple_of=0.1)],
        valid=(Sample(0.3, 0.3), Sample(0.7, 0.7), Sample(2, 2.0)),
        invalid=client_side(0.25),
        tags=("constraint", "multiple-of"),
        note="The check tolerates rounding: 0.3 is no exact multiple of 0.1.",
    ),
    Entry(
        "float-finite",
        Annotated[float, Field(allow_inf_nan=False)],
        valid=(Sample(1.5, 1.5),),
        invalid=client_side(math.inf, math.nan, "Infinity", "nan"),
        tags=("constraint", "allow-inf-nan", "non-finite"),
    ),
    Entry(
        "float-finite-type",
        FiniteFloat,
        valid=(Sample(1.5, 1.5), Sample("2", 2.0)),
        invalid=client_side(math.inf, -math.inf, "NaN"),
        tags=("constraint", "allow-inf-nan", "non-finite"),
        note="The type that stands for allow_inf_nan=False.",
    ),
    Entry(
        "float-finite-model",
        float,
        config={"allow_inf_nan": False},
        valid=(Sample(1.5, 1.5),),
        invalid=client_side(math.nan, "Infinity"),
        tags=("constraint", "allow-inf-nan", "non-finite"),
        note="The configuration of the model refuses infinity and NaN.",
    ),
    Entry(
        "date-ge-lt",
        Annotated[date, Field(ge=date(2024, 1, 1), lt=date(2025, 1, 1))],
        valid=(
            Sample("2024-01-01", date(2024, 1, 1)),
            Sample("2024-12-31", date(2024, 12, 31)),
        ),
        invalid=client_side("2023-12-31", "2025-01-01"),
        tags=("constraint", "ge", "lt"),
    ),
    Entry(
        "datetime-gt-le",
        Annotated[
            datetime,
            Field(
                gt=datetime(2024, 1, 1, tzinfo=UTC),
                le=datetime(2025, 1, 1, tzinfo=UTC),
            ),
        ],
        valid=(
            Sample(
                "2024-01-01T00:00:01Z",
                datetime(2024, 1, 1, 0, 0, 1, tzinfo=UTC),
            ),
            Sample("2025-01-01T00:00:00Z", datetime(2025, 1, 1, tzinfo=UTC)),
        ),
        invalid=client_side("2024-01-01T00:00:00Z", "2025-01-01T00:00:01Z"),
        tags=("constraint", "gt", "le"),
    ),
    Entry(
        "time-ge-lt",
        Annotated[time, Field(ge=time(9), lt=time(17, 30))],
        valid=(Sample("09:00:00", time(9)), Sample("17:29", time(17, 29))),
        invalid=client_side("08:59:59", "17:30:00"),
        tags=("constraint", "ge", "lt"),
    ),
    Entry(
        "timedelta-gt-le",
        Annotated[timedelta, Field(gt=timedelta(0), le=timedelta(days=1))],
        valid=(
            Sample("PT1S", timedelta(seconds=1)),
            Sample("P1D", timedelta(days=1)),
            Sample(60, timedelta(minutes=1)),
        ),
        invalid=client_side("PT0S", "P1DT1S", 0),
        tags=("constraint", "gt", "le"),
    ),
    Entry(
        "str-length",
        Annotated[str, Field(min_length=2, max_length=4)],
        valid=(
            Sample("ab", "ab"),
            Sample("abcd", "abcd"),
            Sample("abc\U0001f600", "abc\U0001f600"),
        ),
        invalid=client_side("a", "abcde"),
        tags=("constraint", "min-length", "max-length"),
        note="Length counts code points: a character beyond the BMP is one.",
    ),
    Entry(
        "str-pattern",
        Annotated[str, Field(pattern=r"^[a-z]+\d$")],
        valid=(Sample("abc1", "abc1"), Sample("abc٣", "abc٣")),
        invalid=client_side("ABC1", "abc", "abc1\n"),
        tags=("constraint", "pattern"),
        note=r"\d matches any Unicode digit; $ does not match before a newline.",
    ),
    Entry(
        "str-pattern-unanchored",
        Annotated[str, Field(pattern=r"\d")],
        valid=(Sample("a1b", "a1b"),),
        invalid=client_side("abc"),
        tags=("constraint", "pattern"),
        note="A pattern is searched for, not matched against the whole string.",
    ),
    Entry(
        "str-pattern-inline-flag",
        Annotated[str, Field(pattern=r"(?i)\Aabc\z")],
        valid=(Sample("ABC", "ABC"),),
        invalid=client_side("abcd", "abc\n"),
        tags=("constraint", "pattern"),
        note=r"An inline flag, \A and \z are valid here and not in JavaScript.",
    ),
    Entry(
        "str-strip-lower",
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, to_lower=True, min_length=1),
        ],
        valid=(Sample("  ABC ", "abc"),),
        invalid=client_side("   "),
        tags=("constraint", "transform", "min-length"),
        note="Whitespace is stripped before the length is checked.",
    ),
    Entry(
        "list-min-max-items",
        Annotated[list[int], Field(min_length=1, max_length=3)],
        valid=(Sample([1], [1]), Sample([1, 2, 3], [1, 2, 3])),
        invalid=client_side([], [1, 2, 3, 4]),
        tags=("constraint", "min-items", "max-items"),
    ),
    Entry(
        "positive-int",
        PositiveInt,
        valid=(Sample(1, 1), Sample("3", 3)),
        invalid=client_side(0, -1),
        tags=("constraint",),
    ),
    Entry(
        "negative-int",
        NegativeInt,
        valid=(Sample(-1, -1),),
        invalid=client_side(0),
        tags=("constraint",),
    ),
    Entry(
        "non-negative-int",
        NonNegativeInt,
        valid=(Sample(0, 0),),
        invalid=client_side(-1),
        tags=("constraint",),
    ),
    Entry(
        "positive-float",
        PositiveFloat,
        valid=(Sample(0.1, 0.1), Sample(math.inf, math.inf)),
        invalid=client_side(0, -0.1),
        tags=("constraint", "non-finite"),
        note="Infinity is positive.",
    ),
    Entry(
        "decimal-digits",
        Annotated[Decimal, Field(max_digits=5, decimal_places=2)],
        valid=(
            Sample("123.45", Decimal("123.45")),
            Sample("0.10", Decimal("0.10")),
            Sample("1E+2", Decimal("1E+2")),
        ),
        invalid=client_side("1234.567", "123456", "1.234"),
        tags=("constraint", "max-digits", "decimal-places"),
    ),
    Entry(
        "strict-int",
        StrictInt,
        valid=(Sample(5, 5), Sample("5", 5)),
        invalid=client_side("abc"),
        tags=("constraint", "strict"),
        note="The strict=False call overrides the declared strictness.",
    ),
    Entry(
        "int-strict-annotation",
        Annotated[int, Strict()],
        valid=(Sample(5, 5), Sample(5.0, 5)),
        invalid=client_side("abc"),
        tags=("constraint", "strict"),
        note="The annotation StrictInt stands for.",
    ),
    Entry(
        "int-field-strict",
        Annotated[int, Field(strict=True)],
        valid=(Sample(5, 5), Sample("5", 5)),
        invalid=client_side("abc"),
        tags=("constraint", "strict", "field-strict"),
    ),
    Entry(
        "model-strict",
        int,
        config={"strict": True},
        valid=(Sample(5, 5), Sample("5", 5)),
        invalid=client_side("abc"),
        tags=("constraint", "strict", "model-strict"),
    ),
    Entry(
        "model-strict-nested",
        StrictInner,
        valid=(
            Sample({"x": 1}, StrictInner(x=1)),
            Sample({"x": "1"}, StrictInner(x=1)),
        ),
        invalid=client_side({"x": "a"}, {}),
        tags=("constraint", "strict", "model-strict"),
        note="The strict=False call reaches a strict model nested in a lax one.",
    ),
    Entry(
        "complex-strict",
        Annotated[complex, Strict()],
        valid=(Sample("1+2j", complex(1, 2)), Sample(5, complex(5, 0))),
        invalid=client_side("x"),
        tags=("constraint", "strict"),
        note=(
            "The strict=False call takes text and a number for it, as for every "
            "strict type; without that call only a complex instance validates."
        ),
    ),
    Entry(
        "complex-model-strict",
        complex,
        config={"strict": True},
        valid=(Sample("1+2j", complex(1, 2)), Sample(5, complex(5, 0))),
        invalid=client_side("x"),
        tags=("constraint", "strict", "model-strict"),
    ),
    Entry(
        "complex-strict-relaxed",
        Annotated[complex, Field(strict=False)],
        config={"strict": True},
        valid=(Sample("1+2j", complex(1, 2)), Sample(5, complex(5, 0))),
        invalid=client_side("x"),
        tags=("constraint", "model-strict"),
        note="A field declared lax inside a strict model takes text again.",
    ),
)


# Containers.
_CONTAINERS = (
    Entry(
        "list-of-int",
        list[int],
        valid=(Sample([1, "2", 3.0], [1, 2, 3]), Sample([], [])),
        invalid=client_side("abc", [1, "x"], {"a": 1}, None),
        tags=("container", "rep"),
    ),
    Entry(
        "list-of-path",
        list[Path],
        valid=(Sample(["/a", "b"], [Path("/a"), Path("b")]),),
        invalid=client_side([1], "/a"),
        tags=("container",),
    ),
    Entry(
        "list-nested",
        list[list[int]],
        valid=(Sample([[1], [2, "3"]], [[1], [2, 3]]), Sample([[]], [[]])),
        invalid=client_side([1], [["x"]]),
        tags=("container",),
    ),
    Entry(
        "set-of-int",
        set[int],
        valid=(Sample([1, 2, 2], {1, 2}), Sample([1, "1"], {1})),
        invalid=client_side([1, "x"], "ab", {"a": 1}),
        tags=("container",),
        note="Items that validate to the same value collapse.",
    ),
    Entry(
        "frozenset-of-str",
        frozenset[str],
        valid=(Sample(["a", "b", "a"], frozenset({"a", "b"})),),
        invalid=client_side([1], "ab"),
        tags=("container",),
    ),
    Entry(
        "deque-of-int",
        deque[int],
        valid=(Sample([1, "2"], deque([1, 2])),),
        invalid=client_side(["x"], "ab"),
        tags=("container",),
    ),
    Entry(
        "sequence-of-int",
        Sequence[int],
        valid=(Sample([1, "2"], [1, 2]),),
        invalid=client_side("12", ["x"], {"a": 1}),
        tags=("container",),
        note="The result is a list; a string is not taken as a sequence.",
    ),
    Entry(
        "tuple-fixed",
        tuple[int, str],
        valid=(Sample([1, "a"], (1, "a")), Sample(["2", "b"], (2, "b"))),
        invalid=client_side([1], [1, "a", 2], ["x", "a"], "1a", None),
        tags=("container", "rep"),
    ),
    Entry(
        "tuple-variadic",
        tuple[int, ...],
        valid=(Sample([], ()), Sample([1, "2", 3], (1, 2, 3))),
        invalid=client_side(["x"], 5),
        tags=("container",),
    ),
    Entry(
        "tuple-empty",
        tuple[()],
        valid=(Sample([], ()),),
        invalid=client_side([1], None),
        tags=("container",),
    ),
    Entry(
        "dict-str-int",
        dict[str, int],
        valid=(Sample({"a": 1, "b": "2"}, {"a": 1, "b": 2}), Sample({}, {})),
        invalid=client_side({"a": "x"}, [], "x", None),
        tags=("container", "rep"),
    ),
    Entry(
        "dict-int-key",
        dict[int, str],
        valid=(
            Sample({"1": "a"}, {1: "a"}),
            Sample({"1": "a", " 1": "b"}, {1: "b"}),
        ),
        invalid=client_side({"x": "a"}),
        tags=("container",),
        note="Keys that validate to the same value collide: the last one wins.",
    ),
    Entry(
        "dict-enum-key",
        dict[Color, int],
        valid=(Sample({"red": 1}, {Color.RED: 1}),),
        invalid=client_side({"purple": 1}),
        tags=("container",),
    ),
    Entry(
        "dict-literal-key",
        dict[Literal["a", "b"], int],
        valid=(Sample({"a": 1}, {"a": 1}),),
        invalid=client_side({"c": 1}),
        tags=("container",),
    ),
    Entry(
        "dict-constrained-key",
        dict[Annotated[str, StringConstraints(pattern="^[a-z]+$", max_length=3)], int],
        valid=(Sample({"abc": 1}, {"abc": 1}),),
        invalid=client_side({"ABC": 1}, {"abcd": 1}),
        tags=("container", "constrained-key", "pattern", "max-length"),
    ),
    Entry(
        "dict-tuple-key",
        dict[tuple[int, int], int],
        valid=(Sample({}, {}),),
        invalid=client_side({"1,2": 1}, {"[1, 2]": 1}),
        tags=("container",),
        note="No string spells a tuple key: only the empty mapping validates.",
    ),
    Entry(
        "mapping-str-int",
        Mapping[str, int],
        valid=(Sample({"a": "1"}, {"a": 1}),),
        invalid=client_side({"a": "x"}, []),
        tags=("container",),
        note="The result is a dict.",
    ),
    Entry(
        "ordered-dict",
        OrderedDict[str, int],
        valid=(Sample({"b": 1, "a": 2}, OrderedDict(b=1, a=2)),),
        invalid=client_side({"a": "x"}, []),
        tags=("container",),
    ),
    Entry(
        "default-dict",
        defaultdict[str, list[int]],
        valid=(Sample({"a": [1]}, defaultdict(list, {"a": [1]})),),
        invalid=client_side({"a": 1}, []),
        tags=("container",),
        note="The factory for missing keys comes from the value type.",
    ),
    Entry(
        "counter",
        Counter[str],
        valid=(Sample({"a": 2}, Counter(a=2)), Sample({"a": "3"}, Counter(a=3))),
        invalid=client_side({"a": "x"}, ["a", "a"]),
        tags=("container",),
        note="Only a mapping of counts is taken, not a list of items to count.",
    ),
    Entry(
        "list-bare",
        list,
        valid=(Sample([1, "a", None], [1, "a", None]),),
        invalid=client_side("x", {"a": 1}),
        tags=("container",),
    ),
    Entry(
        "dict-bare",
        dict,
        valid=(Sample({"a": [1]}, {"a": [1]}),),
        invalid=client_side([], "x"),
        tags=("container",),
    ),
    Entry(
        "tuple-bare",
        tuple,
        valid=(Sample([1, "a"], (1, "a")),),
        invalid=client_side("x", None),
        tags=("container",),
    ),
)


# Structures.
class Point(TypedDict):
    x: int
    y: int


class PartialPoint(TypedDict, total=False):
    x: int
    y: int


class Reading(NamedTuple):
    x: int
    unit: str = "m"


@dataclass
class Marker:
    x: int
    label: str = "d"


@pydantic_dataclass
class CheckedMarker:
    x: int
    label: str = "d"


@dataclass
class Stamped:
    name: str
    revision: int = field(default=1, init=False)


class Inner(BaseModel):
    x: int
    label: str = "d"


class Tree(BaseModel):
    name: str
    children: list["Tree"] = []


class Author(BaseModel):
    name: str
    books: list["Book"] = []


class Book(BaseModel):
    title: str
    author: "Author | None" = None


class Box[T](BaseModel):
    content: T


Names = RootModel[list[str]]


class IntList(RootModel[list[int]]):
    pass


class Open(BaseModel):
    model_config = ConfigDict(extra="allow")

    x: int


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: int


class Forgiving(BaseModel):
    model_config = ConfigDict(extra="ignore")

    x: int


class Counted(BaseModel):
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, int] = Field(init=False)

    x: int


class EitherRuled(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    compress: bool = False
    level: Annotated[
        int, AppliesWhen(format="parquet") | AppliesWhen(compress=True)
    ] = 5


class StackedRuled(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    compress: bool = False
    level: Annotated[int, AppliesWhen(format="parquet"), AppliesWhen(compress=True)] = 5


_STRUCTURES = (
    Entry(
        "typed-dict",
        Point,
        valid=(
            Sample({"x": 1, "y": "2"}, {"x": 1, "y": 2}),
            Sample({"x": 1, "y": 2, "z": 3}, {"x": 1, "y": 2}),
        ),
        invalid=client_side({"x": 1}, [1, 2], "x"),
        tags=("structure",),
        note="An unknown key is dropped.",
    ),
    Entry(
        "typed-dict-partial",
        PartialPoint,
        valid=(Sample({}, {}), Sample({"x": "1"}, {"x": 1})),
        invalid=client_side({"x": "a"}, []),
        tags=("structure",),
    ),
    Entry(
        "named-tuple",
        Reading,
        valid=(
            Sample([1, "km"], Reading(1, "km")),
            Sample([1], Reading(1)),
            Sample({"x": "2"}, Reading(2)),
        ),
        invalid=client_side([], ["a"], [1, "km", 3], "1m"),
        tags=("structure",),
        note="A mapping of field names is taken as well as a list.",
    ),
    Entry(
        "dataclass-stdlib",
        Marker,
        valid=(Sample({"x": "1"}, Marker(1)), Sample({"x": 1, "z": 2}, Marker(1))),
        invalid=client_side({"label": "a"}, [1], "x"),
        tags=("structure",),
        note="An unknown key is dropped.",
    ),
    Entry(
        "dataclass-pydantic",
        CheckedMarker,
        valid=(Sample({"x": "1", "label": "l"}, CheckedMarker(1, "l")),),
        invalid=client_side({"label": "a"}, [1]),
        tags=("structure",),
    ),
    Entry(
        "dataclass-init-false",
        Stamped,
        valid=(
            Sample({"name": "a"}, Stamped("a")),
            Sample({"name": "a", "revision": 5}, Stamped("a")),
        ),
        invalid=client_side({}, [1]),
        tags=("structure",),
        note="Input for a field declared with init=False is ignored.",
    ),
    Entry(
        "model-nested",
        Inner,
        valid=(
            Sample({"x": 1}, Inner(x=1)),
            Sample({"x": "2", "label": "l"}, Inner(x=2, label="l")),
        ),
        invalid=client_side({}, {"x": "a"}, 5, None),
        tags=("structure", "rep"),
    ),
    Entry(
        "model-optional",
        Inner | None,
        default=None,
        valid=(Sample(None, None), Sample({"x": 1}, Inner(x=1))),
        invalid=client_side({}, 5),
        tags=("structure",),
    ),
    Entry(
        "model-default-instance",
        Inner,
        default=Inner(x=1),
        valid=(Sample({"x": 2}, Inner(x=2)),),
        invalid=client_side({}),
        tags=("structure", "copied-default"),
        note="No input yields a copy of the default instance.",
    ),
    Entry(
        "model-default-factory",
        Inner,
        default=Factory(lambda: Inner(x=2)),
        valid=(Sample({"x": 3}, Inner(x=3)),),
        invalid=client_side({}),
        tags=("structure",),
    ),
    Entry(
        "list-of-models",
        list[Inner],
        valid=(Sample([{"x": 1}, {"x": 2}], [Inner(x=1), Inner(x=2)]), Sample([], [])),
        invalid=client_side([{}], {"x": 1}),
        tags=("structure",),
    ),
    Entry(
        "dict-of-models",
        dict[str, Inner],
        valid=(Sample({"a": {"x": 1}}, {"a": Inner(x=1)}),),
        invalid=client_side({"a": {}}, [{"x": 1}]),
        tags=("structure",),
    ),
    Entry(
        "model-recursive",
        Tree,
        valid=(
            Sample(
                {"name": "a", "children": [{"name": "b", "children": [{"name": "c"}]}]},
                Tree(name="a", children=[Tree(name="b", children=[Tree(name="c")])]),
            ),
        ),
        invalid=client_side({"name": "a", "children": [{}]}),
        tags=("structure",),
    ),
    Entry(
        "model-mutually-recursive",
        Author,
        valid=(
            Sample(
                {"name": "a", "books": [{"title": "t", "author": {"name": "b"}}]},
                Author(name="a", books=[Book(title="t", author=Author(name="b"))]),
            ),
        ),
        invalid=client_side({"name": "a", "books": [{"author": None}]}),
        tags=("structure",),
    ),
    Entry(
        "model-generic",
        Box[int],
        valid=(Sample({"content": "1"}, Box[int](content=1)),),
        invalid=client_side({"content": "x"}, {}),
        tags=("structure",),
    ),
    Entry(
        "root-model-field",
        Names,
        valid=(Sample(["a", "b"], Names(["a", "b"])),),
        invalid=client_side([1], "x", {"root": ["a"]}),
        tags=("structure",),
        note="The input is the root value itself, not a mapping with a root key.",
    ),
    Entry(
        "root-model-whole",
        build=lambda: IntList,
        valid=(Sample([1, "2"], [1, 2]), Sample([], [])),
        invalid=client_side(["x"], {"root": [1]}),
        tags=("structure", "root-model"),
        note="The whole input is the root value: an empty mapping is no list.",
    ),
    Entry(
        "extra-allow",
        build=lambda: Open,
        valid=(
            Sample({"x": 1, "other": "k"}, {"x": 1, "other": "k"}),
            Sample({"x": 1}, {"x": 1}),
        ),
        invalid=client_side({"other": 1}),
        tags=("structure", "extra-allow"),
    ),
    Entry(
        "extra-forbid",
        build=lambda: Closed,
        valid=(Sample({"x": 1}, {"x": 1}),),
        invalid=client_side({"x": 1, "other": "k"}),
        tags=("structure", "extra-forbid"),
    ),
    Entry(
        "extra-ignore",
        build=lambda: Forgiving,
        valid=(Sample({"x": 1, "other": "k"}, {"x": 1}),),
        invalid=client_side({"other": "k"}),
        tags=("structure", "extra-ignore"),
    ),
    Entry(
        "extra-typed",
        build=lambda: Counted,
        valid=(Sample({"x": 1, "n": "5"}, {"x": 1, "n": 5}),),
        invalid=client_side({"x": 1, "n": "abc"}),
        tags=("structure", "extra-allow", "typed-extra"),
        note="A key the model does not declare is validated as an integer.",
    ),
    Entry(
        "model-frozen",
        int,
        config={"frozen": True},
        valid=(Sample("5", 5),),
        invalid=client_side("x"),
        tags=("structure", "frozen"),
    ),
    Entry(
        "applies-when-either",
        build=lambda: EitherRuled,
        valid=(
            Sample(
                {"format": "parquet", "level": 7},
                {"format": "parquet", "compress": False, "level": 7},
            ),
            Sample(
                {"compress": True, "level": 3},
                {"format": "csv", "compress": True, "level": 3},
            ),
            Sample({"format": "csv"}, {"format": "csv", "compress": False, "level": 5}),
        ),
        invalid=client_side({"format": "parquet", "level": "x"}, {"format": "xml"}),
        no_input={"format": "csv", "compress": False, "level": 5},
        tags=("structure", "applies-when"),
        note="A rule is no part of validation: pydantic keeps every value given.",
    ),
    Entry(
        "applies-when-stacked",
        build=lambda: StackedRuled,
        valid=(
            Sample(
                {"format": "parquet", "compress": True, "level": 9},
                {"format": "parquet", "compress": True, "level": 9},
            ),
            Sample(
                {"format": "parquet"},
                {"format": "parquet", "compress": False, "level": 5},
            ),
        ),
        invalid=client_side({"format": "parquet", "compress": True, "level": "x"}),
        no_input={"format": "csv", "compress": False, "level": 5},
        tags=("structure", "applies-when"),
        note="A rule is no part of validation: pydantic keeps every value given.",
    ),
)


# Unions.
class Cat(BaseModel):
    name: str
    lives: int = 9


class Dog(BaseModel):
    name: str
    breed: str = "mutt"


class Circle(BaseModel):
    kind: Literal["circle"] = "circle"
    radius: float


class Square(BaseModel):
    kind: Literal["square"] = "square"
    side: float


class BlackCat(BaseModel):
    species: Literal["cat"]
    color: Literal["black"]


class WhiteCat(BaseModel):
    species: Literal["cat"]
    color: Literal["white"]


class Lizard(BaseModel):
    species: Literal["lizard", "reptile"]


class Pie(BaseModel):
    fruit: str


class Quiche(BaseModel):
    cheese: str = "brie"


def dish_kind(value):
    if isinstance(value, dict):
        return "pie" if "fruit" in value else "quiche"
    return None


_UNIONS = (
    Entry(
        "optional-int",
        int | None,
        valid=(Sample(None, None), Sample(5, 5), Sample("5", 5)),
        invalid=client_side("x", [1]),
        tags=("union",),
        note="Nullable and still required.",
    ),
    Entry(
        "union-int-str",
        int | str,
        valid=(
            Sample(1, 1),
            Sample("1", "1"),
            Sample("abc", "abc"),
            Sample(1.0, 1),
            Sample(True, 1),
        ),
        invalid=client_side(None, [1], 1.5),
        tags=("union", "rep"),
        note="The member that takes the input as it is wins: '1' stays a string.",
    ),
    Entry(
        "union-float-int",
        float | int,
        valid=(
            Sample(1, 1),
            Sample(1.0, 1.0),
            Sample("1", 1.0),
            Sample("1.5", 1.5),
            Sample(True, 1.0),
        ),
        invalid=client_side("x", None),
        tags=("union",),
        note=(
            "An int stays an int and a float a float. What neither member takes "
            "as it is goes to the first that converts it."
        ),
    ),
    Entry(
        "union-float-or-tuple",
        float | tuple[float, float],
        valid=(Sample(1, 1.0), Sample("3", 3.0), Sample([1, 2], (1.0, 2.0))),
        invalid=client_side([1], [1, 2, 3], "x"),
        tags=("union",),
    ),
    Entry(
        "union-models-smart",
        Cat | Dog,
        valid=(
            Sample({"name": "x"}, Cat(name="x")),
            Sample({"name": "x", "breed": "lab"}, Dog(name="x", breed="lab")),
            Sample({"name": "x", "lives": 3, "breed": "lab"}, Cat(name="x", lives=3)),
        ),
        invalid=client_side({}, {"breed": "lab"}, 5),
        tags=("union",),
        note=(
            "The member with the most fields set wins, the first on a tie; the "
            "keys only the other member knows are dropped."
        ),
    ),
    Entry(
        "union-tagged-models",
        Annotated[Circle | Square, Field(discriminator="kind")],
        valid=(
            Sample({"kind": "circle", "radius": 1}, Circle(radius=1.0)),
            Sample({"kind": "square", "side": "2"}, Square(side=2.0)),
        ),
        invalid=client_side(
            {"kind": "triangle"},
            {"radius": 1},
            {"kind": "circle", "side": 1},
            5,
            None,
        ),
        tags=("union", "discriminator", "rep"),
        note="The tag is required in the input although the field has a default.",
    ),
    Entry(
        "union-tagged-nested",
        Annotated[
            Annotated[BlackCat | WhiteCat, Field(discriminator="color")] | Lizard,
            Field(discriminator="species"),
        ],
        valid=(
            Sample(
                {"species": "cat", "color": "black"},
                BlackCat(species="cat", color="black"),
            ),
            Sample({"species": "reptile"}, Lizard(species="reptile")),
        ),
        invalid=client_side(
            {"species": "cat", "color": "red"},
            {"species": "cat"},
            {"species": "dog"},
        ),
        tags=("union", "discriminator", "nested-discriminator"),
    ),
    Entry(
        "union-callable-discriminator",
        Annotated[
            Annotated[Pie, Tag("pie")] | Annotated[Quiche, Tag("quiche")],
            Discriminator(dish_kind),
        ],
        valid=(
            Sample({"fruit": "apple"}, Pie(fruit="apple")),
            Sample({"cheese": "feta"}, Quiche(cheese="feta")),
            Sample({}, Quiche()),
        ),
        invalid=server_side(5, {"fruit": 1}),
        tags=("union", "callable-discriminator"),
        note="Only the function knows which member an input belongs to.",
    ),
    Entry(
        "union-left-to-right",
        Annotated[int | str, Field(union_mode="left_to_right")],
        valid=(Sample("5", 5), Sample(5, 5), Sample("abc", "abc")),
        invalid=client_side(1.5, None),
        tags=("union", "left-to-right"),
        note="The first member that converts the input wins: '5' becomes 5.",
    ),
    Entry(
        "union-with-structures",
        int | list[int] | str,
        valid=(
            Sample(1, 1),
            Sample([1, "2"], [1, 2]),
            Sample("a", "a"),
            Sample("1", "1"),
        ),
        invalid=client_side(["a"], None, {"a": 1}),
        tags=("union",),
    ),
    Entry(
        "union-path-str",
        Path | str,
        valid=(Sample("/tmp/x", "/tmp/x"), Sample("", "")),
        invalid=client_side(5, None),
        tags=("union",),
        note="A string stays a string: the Path member never wins from text.",
    ),
    Entry(
        "union-of-lists",
        list[int] | list[str],
        valid=(
            Sample([], []),
            Sample([1], [1]),
            Sample(["a"], ["a"]),
            Sample(["1"], ["1"]),
        ),
        invalid=client_side([1, "a"], [None], "a"),
        tags=("union",),
        note="An empty list fits both members; a list mixing both fits neither.",
    ),
    Entry(
        "union-default-taken-as-another-member",
        Path | date | int,
        default=date(2020, 1, 1),
        valid=(Sample("x", Path("x")), Sample(5, 5)),
        invalid=client_side(None, [1]),
        tags=("union", "default"),
        note="The text of the date is taken as a path first.",
    ),
    Entry(
        "union-default-stand-in",
        InstanceOf[date] | date | int,
        default=date(2020, 1, 1),
        valid=(Sample("2020-01-02", date(2020, 1, 2)), Sample(5, 5)),
        invalid=client_side("x"),
        tags=("union", "default"),
        note="The date member stands in for the one that takes instances alone.",
    ),
    Entry(
        "union-default-smart",
        int | str,
        default="5",
        valid=(Sample(7, 7), Sample("7", "7")),
        invalid=client_side(None, 1.5),
        tags=("union", "default"),
        note="Validated, the default stays a string: the str member takes it.",
    ),
    Entry(
        "union-default-left-to-right",
        Annotated[int | str, Field(union_mode="left_to_right")],
        default="5",
        valid=(Sample("7", 7), Sample("abc", "abc")),
        invalid=client_side(1.5, None),
        tags=("union", "default", "left-to-right"),
        note="Validated, the default becomes 5: the int member converts it.",
    ),
    Entry(
        "union-default-optional",
        int | str | None,
        default=5,
        valid=(Sample(None, None), Sample("a", "a"), Sample(7, 7)),
        invalid=client_side(1.5, [1]),
        tags=("union", "default"),
    ),
    Entry(
        "union-default-none",
        int | str | None,
        default=None,
        valid=(Sample(None, None), Sample("a", "a")),
        invalid=client_side(1.5),
        tags=("union", "default"),
        note="None is no member of the union: it is what makes it optional.",
    ),
    Entry(
        "union-default-instance",
        Cat | Dog,
        default=Dog(name="rex"),
        valid=(Sample({"name": "x"}, Cat(name="x")),),
        invalid=client_side({}, 5),
        tags=("union", "default", "copied-default"),
        note="The default is a Dog; the input {'name': 'rex'} gives a Cat.",
    ),
    Entry(
        "union-default-tagged",
        Annotated[Circle | Square, Field(discriminator="kind")],
        default=Square(side=2.0),
        valid=(Sample({"kind": "circle", "radius": 1}, Circle(radius=1.0)),),
        invalid=client_side({"radius": 1}, None),
        tags=("union", "default", "discriminator", "copied-default"),
    ),
    Entry(
        "union-default-tagged-nested",
        Annotated[
            Annotated[BlackCat | WhiteCat, Field(discriminator="color")] | Lizard,
            Field(discriminator="species"),
        ],
        default=WhiteCat(species="cat", color="white"),
        valid=(Sample({"species": "lizard"}, Lizard(species="lizard")),),
        invalid=client_side({"species": "cat"}),
        tags=(
            "union",
            "default",
            "discriminator",
            "nested-discriminator",
            "copied-default",
        ),
        note="The default belongs to the union that is the first member.",
    ),
    Entry(
        "union-default-callable-discriminator",
        Annotated[
            Annotated[Pie, Tag("pie")] | Annotated[Quiche, Tag("quiche")],
            Discriminator(dish_kind),
        ],
        default={"fruit": "apple"},
        valid=(Sample({"cheese": "feta"}, Quiche(cheese="feta")),),
        invalid=server_side(5),
        tags=("union", "default", "callable-discriminator", "copied-default"),
        note="The default is a mapping, which the function reads a tag from.",
    ),
    Entry(
        "union-default-untagged-instance",
        Annotated[
            Annotated[Pie, Tag("pie")] | Annotated[Quiche, Tag("quiche")],
            Discriminator(dish_kind),
        ],
        default=Quiche(),
        valid=(Sample({"fruit": "apple"}, Pie(fruit="apple")),),
        invalid=server_side(5),
        tags=("union", "default", "callable-discriminator", "copied-default"),
        note=(
            "The function reads no tag from an instance: validated, the default "
            "is rejected."
        ),
    ),
)


# Aliases.
class Aliased(BaseModel):
    user_name: str = Field(alias="userName")


class ValidationAliased(BaseModel):
    user_name: str = Field(validation_alias="userName")


class ChoiceAliased(BaseModel):
    user_name: str = Field(validation_alias=AliasChoices("userName", "user"))


class PathAliased(BaseModel):
    first: str = Field(validation_alias=AliasPath("user", "names", 0))


class CamelAliased(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel)

    user_name: str
    is_active: bool = True


class NameOrAlias(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    user_name: str = Field(alias="userName")


class NameOrAliasValidated(BaseModel):
    model_config = ConfigDict(validate_by_name=True)

    user_name: str = Field(alias="userName")


class NameOnly(BaseModel):
    model_config = ConfigDict(validate_by_name=True, validate_by_alias=False)

    user_name: str = Field(alias="userName")


_ALIASES = (
    Entry(
        "alias",
        build=lambda: Aliased,
        valid=(
            Sample({"userName": "x"}, {"user_name": "x"}),
            Sample({"userName": "x", "user_name": "y"}, {"user_name": "x"}),
        ),
        invalid=client_side({"user_name": "x"}),
        tags=("alias", "field-alias"),
        note="The field name is not an input key: beside the alias it is ignored.",
    ),
    Entry(
        "alias-validation",
        build=lambda: ValidationAliased,
        valid=(Sample({"userName": "x"}, {"user_name": "x"}),),
        invalid=client_side({"user_name": "x"}),
        tags=("alias", "validation-alias"),
    ),
    Entry(
        "alias-choices",
        build=lambda: ChoiceAliased,
        valid=(
            Sample({"userName": "x"}, {"user_name": "x"}),
            Sample({"user": "y"}, {"user_name": "y"}),
            Sample({"user": "y", "userName": "x"}, {"user_name": "x"}),
        ),
        invalid=client_side({"user_name": "x"}),
        tags=("alias", "validation-alias", "alias-choices"),
        note="With several choices present, the first one declared wins.",
    ),
    Entry(
        "alias-path",
        build=lambda: PathAliased,
        valid=(Sample({"user": {"names": ["x", "y"]}}, {"first": "x"}),),
        invalid=client_side(
            {"user": {"names": []}},
            {"user": {"name": ["x"]}},
            {"first": "x"},
        ),
        tags=("alias", "validation-alias", "alias-path"),
    ),
    Entry(
        "alias-generator",
        build=lambda: CamelAliased,
        valid=(
            Sample({"userName": "x"}, {"user_name": "x", "is_active": True}),
            Sample(
                {"userName": "x", "isActive": False},
                {"user_name": "x", "is_active": False},
            ),
        ),
        invalid=client_side({"user_name": "x"}),
        tags=("alias", "alias-generator"),
    ),
    Entry(
        "alias-populate-by-name",
        build=lambda: NameOrAlias,
        valid=(
            Sample({"userName": "x"}, {"user_name": "x"}),
            Sample({"user_name": "x"}, {"user_name": "x"}),
            Sample({"userName": "x", "user_name": "y"}, {"user_name": "x"}),
        ),
        invalid=client_side({"username": "x"}),
        tags=("alias", "field-alias", "populate-by-name"),
        note="With both keys present, the alias wins.",
    ),
    Entry(
        "alias-validate-by-name",
        build=lambda: NameOrAliasValidated,
        valid=(
            Sample({"userName": "x"}, {"user_name": "x"}),
            Sample({"user_name": "x"}, {"user_name": "x"}),
        ),
        invalid=client_side({"username": "x"}),
        tags=("alias", "field-alias", "validate-by-name"),
    ),
    Entry(
        "alias-by-name-only",
        build=lambda: NameOnly,
        valid=(Sample({"user_name": "x"}, {"user_name": "x"}),),
        invalid=client_side({"userName": "x"}),
        tags=("alias", "field-alias", "validate-by-name", "by-name-only"),
    ),
)


# Validators and custom schemas.
def count_items(value):
    return len(value) if isinstance(value, list) else value


def must_be_even(value):
    if value % 2:
        raise ValueError("odd")
    return value


def or_minus_one(value, handler):
    try:
        return handler(value)
    except ValidationError:
        return -1


def digits_of(value):
    found = re.search(r"\d+", str(value))
    if found is None:
        raise ValueError("no digits")
    return int(found.group())


class BeforeChecked(BaseModel):
    value: int

    @field_validator("value", mode="before")
    @classmethod
    def count(cls, value):
        return count_items(value)


class AfterChecked(BaseModel):
    value: int

    @field_validator("value", mode="after")
    @classmethod
    def even(cls, value):
        return must_be_even(value)


class WrapChecked(BaseModel):
    value: int

    @field_validator("value", mode="wrap")
    @classmethod
    def fall_back(cls, value, handler):
        return or_minus_one(value, handler)


class PlainChecked(BaseModel):
    value: int

    @field_validator("value", mode="plain")
    @classmethod
    def digits(cls, value):
        return digits_of(value)


class CommaPoint(BaseModel):
    x: int
    y: int

    @model_validator(mode="before")
    @classmethod
    def split(cls, data):
        if isinstance(data, str):
            x, _, y = data.partition(",")
            return {"x": x, "y": y}
        return data


class Ordered(BaseModel):
    low: int
    high: int

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.low > self.high:
            raise ValueError("low above high")
        return self


@dataclass(frozen=True)
class Version:
    major: int
    minor: int

    @classmethod
    def parse(cls, value):
        major, _, minor = str(value).partition(".")
        return cls(int(major), int(minor))

    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        """Validate with ``parse`` alone: the schema names no input type."""
        return core_schema.no_info_plain_validator_function(cls.parse)


class DocumentedVersion(Version):
    @classmethod
    def __get_pydantic_json_schema__(cls, schema, handler):
        """Describe the input ``parse`` takes."""
        return {"type": "string", "pattern": r"^\d+\.\d+$"}


type UserId = int
type Pair[T] = tuple[T, T]
type IntTree = int | list[IntTree]
type BytesTree = bytes | list[BytesTree]
UserName = NewType("UserName", str)


class Branching(BaseModel):
    model_config = ConfigDict(val_json_bytes="base64")

    tree: BytesTree


class Size(enum.Enum):
    """Sizes, each with a key a user types."""

    SMALL = "small"
    LARGE = "large"
    HUGE = "huge"


def size_named(value: object) -> object:
    """Read the key of a size as the size."""
    return Size(value) if isinstance(value, str) else value


type SizeMembers = Literal[Size.SMALL, Size.LARGE]


def sizes_named(value: object) -> object:
    """Read the keys of two sizes as the sizes."""
    return tuple(map(size_named, value)) if isinstance(value, list) else value


_VALIDATORS = (
    Entry(
        "validator-before-shared-choice",
        Annotated[tuple[SizeMembers, SizeMembers], BeforeValidator(sizes_named)],
        default=(Size.SMALL, Size.LARGE),
        valid=(
            Sample(["large", "small"], (Size.LARGE, Size.SMALL)),
            Sample(["small", "small"], (Size.SMALL, Size.SMALL)),
        ),
        invalid=server_side(["huge", "small"]),
        tags=("validator", "annotated-validator", "before", "loose"),
        note="The keys of two members are read as the members of a shared Literal.",
    ),
    Entry(
        "validator-before-choice",
        Annotated[Literal[Size.SMALL, Size.LARGE], BeforeValidator(size_named)],
        default=Size.SMALL,
        valid=(Sample("large", Size.LARGE), Sample("small", Size.SMALL)),
        invalid=server_side("huge", "tiny"),
        tags=("validator", "annotated-validator", "before", "loose"),
        note="The keys of two members are read as the members by the validator.",
    ),
    Entry(
        "validator-before",
        Annotated[int, BeforeValidator(count_items)],
        valid=(Sample([1, 2, 3], 3), Sample([], 0), Sample("5", 5)),
        invalid=server_side("abc", None),
        tags=("validator", "annotated-validator", "before", "loose"),
        note="A list validates although the field is declared an integer.",
    ),
    Entry(
        "validator-after",
        Annotated[int, AfterValidator(must_be_even)],
        valid=(Sample(4, 4), Sample("6", 6)),
        invalid=server_side(3) + client_side("x"),
        tags=("validator", "annotated-validator", "after"),
    ),
    Entry(
        "validator-wrap",
        Annotated[int, WrapValidator(or_minus_one)],
        valid=(Sample(5, 5), Sample("junk", -1), Sample(None, -1)),
        tags=("validator", "annotated-validator", "wrap", "loose"),
        note="The validator swallows the rejection, so nothing is invalid.",
    ),
    Entry(
        "validator-plain",
        Annotated[int, PlainValidator(digits_of)],
        valid=(Sample("x7x", 7), Sample(12, 12), Sample([3], 3)),
        invalid=server_side("none", None),
        tags=("validator", "annotated-validator", "plain", "loose"),
        note="The function replaces the integer validation altogether.",
    ),
    Entry(
        "validator-plain-constrained",
        Annotated[int, PlainValidator(digits_of), Field(ge=10)],
        valid=(Sample("x70x", 70), Sample(12, 12)),
        invalid=server_side("x7x", "none"),
        tags=("validator", "annotated-validator", "plain", "loose"),
        note="The bound applies to what the function returns.",
    ),
    Entry(
        "field-validator-before",
        build=lambda: BeforeChecked,
        valid=(Sample({"value": [1, 2]}, {"value": 2}),),
        invalid=server_side({"value": "abc"}) + client_side({}),
        tags=("validator", "field-validator", "before", "loose"),
    ),
    Entry(
        "field-validator-after",
        build=lambda: AfterChecked,
        valid=(Sample({"value": "4"}, {"value": 4}),),
        invalid=server_side({"value": 3}) + client_side({"value": "x"}),
        tags=("validator", "field-validator", "after"),
    ),
    Entry(
        "field-validator-wrap",
        build=lambda: WrapChecked,
        valid=(
            Sample({"value": 2}, {"value": 2}),
            Sample({"value": "junk"}, {"value": -1}),
        ),
        invalid=client_side({}),
        tags=("validator", "field-validator", "wrap", "loose"),
    ),
    Entry(
        "field-validator-plain",
        build=lambda: PlainChecked,
        valid=(Sample({"value": "x7x"}, {"value": 7}),),
        invalid=server_side({"value": "none"}) + client_side({}),
        tags=("validator", "field-validator", "plain", "loose"),
    ),
    Entry(
        "model-validator-before",
        build=lambda: CommaPoint,
        valid=(
            Sample("3,4", {"x": 3, "y": 4}),
            Sample({"x": 1, "y": "2"}, {"x": 1, "y": 2}),
        ),
        invalid=server_side("3", {"x": 1}, 5),
        tags=("validator", "model-validator", "before", "loose"),
        note="A string validates although the model declares two fields.",
    ),
    Entry(
        "model-validator-after",
        build=lambda: Ordered,
        valid=(Sample({"low": 1, "high": "2"}, {"low": 1, "high": 2}),),
        invalid=server_side({"low": 2, "high": 1}) + client_side({"low": 1}),
        tags=("validator", "model-validator", "after"),
    ),
    Entry(
        "custom-type",
        Version,
        valid=(Sample("1.2", Version(1, 2)),),
        invalid=server_side("x", 5),
        tags=("schema", "custom-type", "loose"),
        note="The default JSON schema generator raises for this field.",
    ),
    Entry(
        "custom-type-json-schema",
        DocumentedVersion,
        valid=(Sample("1.2", DocumentedVersion(1, 2)),),
        invalid=client_side("x", 5),
        tags=("schema", "custom-type", "json-schema-info"),
    ),
    Entry(
        "with-json-schema",
        Annotated[int, WithJsonSchema({"type": "integer", "examples": [1]})],
        valid=(Sample(5, 5), Sample("7", 7)),
        invalid=client_side("x"),
        tags=("schema", "with-json-schema"),
    ),
    Entry(
        "skip-json-schema",
        int | SkipJsonSchema[None],
        default=None,
        valid=(Sample(None, None), Sample(5, 5)),
        invalid=client_side("x"),
        tags=("schema", "skip-json-schema"),
        note="None validates although the JSON schema leaves it out.",
    ),
    Entry(
        "type-alias",
        UserId,
        valid=(Sample("5", 5),),
        invalid=client_side("x"),
        tags=("schema",),
    ),
    Entry(
        "type-alias-generic",
        Pair[int],
        valid=(Sample([1, "2"], (1, 2)),),
        invalid=client_side([1], ["a", 1]),
        tags=("schema",),
    ),
    Entry(
        "type-alias-recursive",
        IntTree,
        valid=(Sample(4, 4), Sample([1, ["2", [3]]], [1, [2, [3]]])),
        invalid=client_side(["a"], [1, ["x"]], None),
        tags=("schema",),
    ),
    Entry(
        "type-alias-recursive-in-another-configuration",
        Branching,
        config={"val_json_bytes": "hex"},
        valid=(
            Sample({"tree": "aGk="}, Branching(tree=b"hi")),
            Sample({"tree": ["aGk=", ["aGk="]]}, Branching(tree=[b"hi", [b"hi"]])),
        ),
        invalid=client_side({"tree": 5}, {"tree": [5]}),
        tags=("schema", "not-understood"),
        note=(
            "The model reads the alias with its own configuration where pydantic "
            "reuses the model's validator, and with that of the holder where it "
            "builds the model in place; pydantic's JSON schema cannot tell which."
        ),
    ),
    Entry(
        "new-type",
        UserName,
        valid=(Sample("x", "x"),),
        invalid=client_side(5),
        tags=("schema",),
    ),
)


# Defaults.
class Doubled(BaseModel):
    base: int = 2
    doubled: int = Field(default_factory=lambda data: data["base"] * 2)


class Account(BaseModel):
    user: str = "guest"
    password: SecretStr = SecretStr("guest")


@dataclass
class ApiKey:
    key: SecretStr = "hunter2"


def _account_with_a_plain_password() -> Account:
    account = Account()
    account.password = "hunter2"
    return account


class Unvalidated(BaseModel):
    generic: Box[SecretStr] = Box(content="hunter2")
    constructed: Account = Account.model_construct(password="hunter2")
    reassigned: Account = _account_with_a_plain_password()
    dataclass: ApiKey = ApiKey()
    listed: list[Account] = [Account.model_construct(password="hunter2")]


@pydantic_dataclass(config=ConfigDict(extra="forbid"))
class Revised:
    name: str
    revision: int = field(default=1, init=False)


@dataclass
class Scaled:
    name: str
    scale: InitVar[int] = 1
    total: int = field(init=False)

    def __post_init__(self, scale: int) -> None:
        """Make the total of the name's length and the scale."""
        self.total = len(self.name) * scale


def times_name_length(value: int, info: ValidationInfo) -> int:
    return value * len(info.field_name or "")


class Day(enum.Enum):
    TEXT = "2020-01-01"
    DATE = date(2020, 1, 1)


class Arity(enum.Enum):
    ONE = 1
    BOTH = (1, 2)


def at_most_the_limit(value: int, info: ValidationInfo) -> int:
    return min(value, info.data.get("limit", 10))


class Window(NamedTuple):
    size: Annotated[int, AfterValidator(at_most_the_limit)]


_DEFAULTS = (
    Entry(
        "default-static",
        int,
        default=5,
        valid=(Sample("7", 7),),
        invalid=client_side("x", None),
        tags=("default",),
    ),
    Entry(
        "default-none",
        str | None,
        default=None,
        valid=(Sample(None, None), Sample("a", "a")),
        invalid=client_side(5),
        tags=("default",),
    ),
    Entry(
        "default-factory",
        list[int],
        default=Factory(list),
        valid=(Sample([1], [1]),),
        invalid=client_side("x"),
        tags=("default",),
    ),
    Entry(
        "default-factory-data",
        build=lambda: Doubled,
        valid=(
            Sample({"base": "5"}, {"base": 5, "doubled": 10}),
            Sample({"base": 5, "doubled": 1}, {"base": 5, "doubled": 1}),
        ),
        invalid=client_side({"base": "x"}),
        no_input={"base": 2, "doubled": 4},
        tags=("default", "factory-data"),
        note="The factory sees the fields validated before its own.",
    ),
    Entry(
        "default-validated",
        Annotated[int, Field(validate_default=True)],
        default="5",
        valid=(Sample(7, 7),),
        invalid=client_side("x"),
        no_input=5,
        tags=("default", "validate-default"),
        note="The default is validated: with no input the field holds 5.",
    ),
    Entry(
        "default-unvalidated",
        int,
        default="5",
        valid=(Sample(7, 7),),
        invalid=client_side("x"),
        tags=("default",),
        note="A default is not validated: with no input the field holds '5'.",
    ),
    Entry(
        "default-secret",
        SecretStr,
        default=SecretStr("hunter2"),
        valid=(Sample("pw", SecretStr("pw")),),
        invalid=client_side(5),
        tags=("default", "secret"),
    ),
    Entry(
        "default-secret-unvalidated",
        build=lambda: Unvalidated,
        valid=(
            Sample({}),
            Sample({"generic": {"content": "pw"}}),
            Sample({"constructed": {"password": "pw"}, "dataclass": {"key": "pw"}}),
        ),
        invalid=client_side({"generic": {"content": 5}}, {"listed": [{"password": 5}]}),
        no_input={
            name: declared.default
            for name, declared in Unvalidated.model_fields.items()
        },
        tags=("default", "secret"),
        note=(
            "A default is not validated: each of these holds a plain string where "
            "its type declares a secret."
        ),
    ),
    Entry(
        "default-infinity",
        float,
        default=math.inf,
        valid=(Sample(1.5, 1.5),),
        invalid=client_side("x"),
        tags=("default", "non-finite"),
    ),
    Entry(
        "default-nan",
        float,
        default=math.nan,
        valid=(Sample(1.5, 1.5),),
        invalid=client_side("x"),
        tags=("default", "non-finite"),
    ),
    Entry(
        "default-big-int",
        int,
        default=2**70,
        valid=(
            Sample(2**70, 2**70),
            Sample(str(2**70), 2**70),
            Sample(2**53 + 1, 2**53 + 1),
        ),
        invalid=client_side("x"),
        tags=("default",),
        note="Beyond 2**53 a JavaScript number no longer holds the integer.",
    ),
    Entry(
        "default-bytes-not-utf8",
        bytes,
        default=b"\xff\x00",
        valid=(Sample("abc", b"abc"),),
        invalid=client_side(5),
        tags=("default",),
        note="No string input gives this value back.",
    ),
    Entry(
        "default-base64-bytes",
        Base64Bytes,
        default=b"hello",
        valid=(Sample("aGk=", b"hi"),),
        invalid=client_side("not base64!"),
        tags=("default",),
        note="The default is the decoded value, which 'aGVsbG8=' gives as input.",
    ),
    Entry(
        "default-base64-str",
        Base64Str,
        default="hello",
        valid=(Sample("aGk=", "hi"),),
        invalid=client_side("not base64!"),
        tags=("default",),
        note="The default is the decoded text, which 'aGVsbG8=' gives as input.",
    ),
    Entry(
        "default-enum-member",
        Color,
        default=Color.RED,
        valid=(Sample("green", Color.GREEN),),
        invalid=client_side("purple"),
        tags=("default",),
    ),
    Entry(
        "default-mutable",
        list[int],
        default=[1, 2],
        valid=(Sample([3], [3]),),
        invalid=client_side("x"),
        tags=("default", "copied-default"),
        note="No input yields a copy of the default list.",
    ),
    Entry(
        "default-bytes-keys",
        dict[bytes, int],
        default={b"key": 1},
        valid=(Sample({"hi": 2}, {b"hi": 2}),),
        invalid=client_side([]),
        tags=("default",),
    ),
    Entry(
        "default-bytes-keys-hex",
        dict[bytes, int],
        default={b"key": 1},
        config={"val_json_bytes": "hex"},
        valid=(Sample({"6869": 2}, {b"hi": 2}),),
        invalid=client_side({"x": 2}),
        tags=("default",),
        note="A key is read in hexadecimal digits, as a value is.",
    ),
    Entry(
        "default-bytes-keys-base64",
        dict[bytes, int],
        default={b"key": 1},
        config={"val_json_bytes": "base64"},
        valid=(Sample({"aGk=": 2}, {b"hi": 2}),),
        invalid=client_side({"!": 2}),
        tags=("default",),
        note="A key is read as Base64, as a value is.",
    ),
    Entry(
        "default-dataclass-instance",
        Revised,
        default=Revised("draft"),
        valid=(Sample({"name": "final"}, Revised("final")),),
        invalid=client_side({"name": "final", "revision": 2}, {}),
        tags=("default",),
        note="The field declared with init=False takes no input.",
    ),
    Entry(
        "default-dataclass-init-var",
        Scaled,
        default=Scaled("ab", scale=3),
        valid=(Sample({"name": "abc", "scale": 2}, Scaled("abc", 2)),),
        invalid=client_side({}),
        tags=("default", "init-var"),
        note="The instance holds what its InitVar made of it, not the InitVar.",
    ),
    Entry(
        "default-validated-with-info",
        Annotated[int, AfterValidator(times_name_length)],
        default=2,
        config={"validate_default": True},
        valid=(Sample(3, 15),),
        invalid=client_side("x"),
        no_input=10,
        tags=("default", "validate-default", "with-info"),
        note="The validator reads the name of its field, which the model gives.",
    ),
    Entry(
        "default-validated-in-a-named-tuple-with-info",
        Window,
        default=(50,),
        config={"validate_default": True},
        valid=(Sample([5], Window(5)),),
        invalid=client_side(["x"]),
        no_input=Window(10),
        tags=("default", "validate-default", "with-info"),
        note="A named tuple hands the data of the model on to its slots.",
    ),
    Entry(
        "default-key-taken-as-text",
        dict[int | str, int],
        default={1: 1, "a": 2},
        valid=(Sample({"1": 1, "a": 2}, {"1": 1, "a": 2}),),
        invalid=client_side({"a": "x"}),
        tags=("default",),
        note="A key arrives as text, which the str member takes: '1' stays '1'.",
    ),
    Entry(
        "default-key-no-text-gives",
        dict[Level, int],
        default={Level.LOW: 1},
        valid=(Sample({}, {}),),
        invalid=client_side({"1": 1}, {"LOW": 1}),
        tags=("default",),
        note="No text is a key of the Enum, so a mapping given holds no entry.",
    ),
    Entry(
        "default-enum-member-written-alike",
        Day,
        default=Day.DATE,
        valid=(Sample("2020-01-01", Day.TEXT),),
        invalid=client_side("2020-01-02"),
        tags=("default",),
        note="Both members are written '2020-01-01', which gives TEXT alone.",
    ),
    Entry(
        "default-enum-member-no-input-gives",
        Arity,
        default=Arity.BOTH,
        valid=(Sample(1, Arity.ONE),),
        invalid=client_side([1, 2]),
        tags=("default",),
        note="The member holds a tuple, which no list equals.",
    ),
    Entry(
        "default-literal-member-or-its-value",
        Literal[Color.RED, "red"],
        default=Color.RED,
        valid=(Sample("red", "red"),),
        invalid=client_side("green"),
        tags=("default",),
        note="The text 'red' is the string; the member is taken as itself only.",
    ),
)


# Secrets and encodings.
_SECRETS = (
    Entry(
        "secret-str",
        SecretStr,
        valid=(Sample("pw", SecretStr("pw")), Sample("", SecretStr(""))),
        invalid=client_side(5, None),
        tags=("secret", "rep"),
    ),
    Entry(
        "secret-bytes",
        SecretBytes,
        valid=(Sample("pw", SecretBytes(b"pw")),),
        invalid=client_side(5),
        tags=("secret",),
    ),
    Entry(
        "secret-int",
        Secret[int],
        valid=(Sample(5, Secret(5)), Sample("7", Secret(7))),
        invalid=client_side("x", None),
        tags=("secret",),
        note="The value is a plain Secret, not a Secret[int].",
    ),
    Entry(
        "json-list-of-int",
        Json[list[int]],
        valid=(Sample("[1, 2]", [1, 2]), Sample('["1"]', [1])),
        invalid=client_side("not json", '["a"]', [1, 2], None),
        tags=("encoding",),
        note="Only a string is decoded: a list is rejected.",
    ),
)


# Not representable.
class Widget:
    pass


@runtime_checkable
class HasLength(Protocol):
    def __len__(self) -> int:
        """The number of items."""
        ...


_OPAQUE = (
    Entry(
        "callable",
        Callable[[int], int],
        invalid=client_side("len", 5, None),
        tags=("opaque", "python-only"),
    ),
    Entry(
        "callable-default",
        Callable[[int], int],
        default=abs,
        invalid=client_side("len"),
        tags=("opaque", "python-only"),
        note="The default is the only value the field can take from a file.",
    ),
    Entry(
        "arbitrary-class",
        Widget,
        config={"arbitrary_types_allowed": True},
        invalid=client_side("w", {}, 5),
        tags=("opaque", "python-only"),
    ),
    Entry(
        "type-of-class",
        type[Widget],
        invalid=client_side("Widget", 5),
        tags=("opaque", "python-only"),
    ),
    Entry(
        "instance-of-model",
        InstanceOf[Inner],
        invalid=client_side({"x": 1}, "x", None),
        tags=("opaque", "python-only"),
        note="Only an instance validates: a mapping of its fields does not.",
    ),
    Entry(
        "instance-of-date",
        InstanceOf[date],
        invalid=client_side("2020-01-02", 0),
        tags=("opaque", "python-only"),
    ),
    Entry(
        "pattern-of-bytes",
        re.Pattern[bytes],
        invalid=client_side("a+", 5),
        tags=("opaque", "python-only"),
        note="Only a bytes pattern validates, and no text gives one.",
    ),
    Entry(
        "abstract-number",
        numbers.Real,
        config={"arbitrary_types_allowed": True},
        valid=(Sample(2.5, 2.5), Sample(3, 3)),
        invalid=server_side("x", None),
        tags=("opaque",),
        note="An instance of the class validates as it is: a number, not text.",
    ),
    Entry(
        "runtime-protocol",
        HasLength,
        config={"arbitrary_types_allowed": True},
        valid=(Sample("abc", "abc"), Sample([1], [1])),
        invalid=server_side(5, None),
        tags=("opaque",),
        note="Any value with a length validates as it is.",
    ),
    Entry(
        "skip-validation",
        SkipValidation[Widget],
        config={"arbitrary_types_allowed": True},
        valid=(Sample("anything", "anything"), Sample(5, 5)),
        tags=("opaque",),
        note="Nothing is validated: any value is kept as it is given.",
    ),
)

ENTRIES: Final = (
    *_SCALARS,
    *_ENUMS,
    *_CONSTRAINTS,
    *_CONTAINERS,
    *_STRUCTURES,
    *_UNIONS,
    *_ALIASES,
    *_VALIDATORS,
    *_DEFAULTS,
    *_SECRETS,
    *_OPAQUE,
)


def _hashable(entry: Entry) -> bool:
    try:
        hash(tuple(sample.expect for sample in entry.valid))
    except TypeError:
        return False
    return True


def _composed(
    base: Entry,
    wrapper: str,
    annotation: Any,
    *,
    valid: Iterable[Sample],
    invalid: Iterable[Bad],
    default: Any = REQUIRED,
) -> Entry:
    return Entry(
        f"{wrapper}/{base.id}",
        annotation,
        default=default,
        valid=tuple(valid),
        invalid=tuple(invalid),
        tags=("composed", f"in-{wrapper}", *(t for t in base.tags if t in TRAITS)),
    )


def _items(base: Entry) -> tuple[list[Any], list[Any]]:
    """Every valid input of a base entry, and what each becomes."""
    return (
        [sample.given for sample in base.valid],
        [sample.expect for sample in base.valid],
    )


def _each_bad(base: Entry, place: Callable[[Any], Any]) -> Iterable[Bad]:
    """Each rejected input of a base entry, put where ``place`` puts it."""
    return (Bad(place(bad.given), client=bad.client) for bad in base.invalid)


def _keyed(values: Iterable[Any]) -> dict[str, Any]:
    return {f"k{index}": value for index, value in enumerate(values)}


def _in_list(base: Entry) -> Entry:
    givens, expects = _items(base)
    return _composed(
        base,
        "list",
        list[base.annotation],
        valid=(Sample([], []), Sample(givens, expects)),
        invalid=(*client_side("not a list"), *_each_bad(base, lambda bad: [bad])),
    )


def _in_set(base: Entry) -> Entry:
    givens, expects = _items(base)
    return _composed(
        base,
        "set",
        set[base.annotation],
        valid=(Sample([], set()), Sample(givens, set(expects))),
        invalid=(*client_side("not a set"), *_each_bad(base, lambda bad: [bad])),
    )


def _in_dict(base: Entry) -> Entry:
    givens, expects = _items(base)
    return _composed(
        base,
        "dict",
        dict[str, base.annotation],
        valid=(Sample({}, {}), Sample(_keyed(givens), _keyed(expects))),
        invalid=(
            *client_side("not a dict"),
            *_each_bad(base, lambda bad: {"k": bad}),
        ),
    )


def _in_tuple(base: Entry) -> Entry:
    first, last = base.valid[0], base.valid[-1]
    return _composed(
        base,
        "tuple",
        tuple[base.annotation, base.annotation],
        valid=(Sample([first.given, last.given], (first.expect, last.expect)),),
        invalid=(
            *client_side([first.given], [first.given] * 3),
            *_each_bad(base, lambda bad: [first.given, bad]),
        ),
    )


def _in_variadic_tuple(base: Entry) -> Entry:
    givens, expects = _items(base)
    return _composed(
        base,
        "variadic-tuple",
        tuple[base.annotation, ...],
        valid=(Sample([], ()), Sample(givens, tuple(expects))),
        invalid=(*client_side("not a tuple"), *_each_bad(base, lambda bad: [bad])),
    )


def _in_optional(base: Entry) -> Entry:
    return _composed(
        base,
        "optional",
        base.annotation | None,
        valid=(Sample(None, None), *base.valid),
        invalid=(bad for bad in base.invalid if bad.given is not None),
        default=None,
    )


def _in_union(base: Entry) -> Entry:
    """With a UUID, which takes no input of any representative as its own."""
    return _composed(
        base,
        "union",
        base.annotation | UUID,
        valid=base.valid,
        invalid=base.invalid,
    )


def _holder(base: Entry) -> type[BaseModel]:
    """A model with the one field ``item``, declared as the base entry."""
    name = "".join(part.title() for part in base.id.split("-"))
    return create_model(f"{name}Holder", item=(base.annotation, ...))


def _held(holder: type[BaseModel], base: Entry) -> tuple[list[Any], list[Any]]:
    """Every valid input of a base entry as a holder's input, and the holders."""
    return (
        [{"item": sample.given} for sample in base.valid],
        [holder.model_construct(item=sample.expect) for sample in base.valid],
    )


def _in_model(base: Entry, holder: type[BaseModel]) -> Entry:
    return _composed(
        base,
        "model",
        holder,
        valid=map(Sample, *_held(holder, base)),
        invalid=(*client_side({}), *_each_bad(base, lambda bad: {"item": bad})),
    )


def _in_list_of_models(base: Entry, holder: type[BaseModel]) -> Entry:
    return _composed(
        base,
        "list-of-models",
        list[holder],
        valid=(Sample([], []), Sample(*_held(holder, base))),
        invalid=(
            *client_side([{}]),
            *_each_bad(base, lambda bad: [{"item": bad}]),
        ),
    )


def _in_dict_of_models(base: Entry, holder: type[BaseModel]) -> Entry:
    givens, expects = _held(holder, base)
    return _composed(
        base,
        "dict-of-models",
        dict[str, holder],
        valid=(Sample({}, {}), Sample(_keyed(givens), _keyed(expects))),
        invalid=(
            *client_side({"k": {}}),
            *_each_bad(base, lambda bad: {"k": {"item": bad}}),
        ),
    )


def compose(base: Iterable[Entry]) -> tuple[Entry, ...]:
    """Entries that put each entry tagged ``rep`` inside each wrapper.

    A representative is a required, config-free field entry whose samples all
    state ``expect``. Its id becomes ``<wrapper>/<id>`` and its samples are
    carried over mechanically. ``set`` is left out where a value does not hash.
    """
    composed: list[Entry] = []
    for entry in base:
        if "rep" not in entry.tags:
            continue
        holder = _holder(entry)
        composed += [
            _in_list(entry),
            *([_in_set(entry)] if _hashable(entry) else []),
            _in_dict(entry),
            _in_tuple(entry),
            _in_variadic_tuple(entry),
            _in_optional(entry),
            _in_union(entry),
            _in_model(entry, holder),
            _in_list_of_models(entry, holder),
            _in_dict_of_models(entry, holder),
        ]
    return tuple(composed)


ALL: Final = ENTRIES + compose(ENTRIES)

_BY_ID: Final = {entry.id: entry for entry in ALL}


def by_id(entry_id: str) -> Entry:
    """The entry of that id; ``KeyError`` when there is none."""
    return _BY_ID[entry_id]


def declared(annotation: Any) -> Callable[[Entry], bool]:
    """A proof that some field is declared exactly as ``annotation``."""

    def proves(entry: Entry) -> bool:
        return entry.build is None and entry.annotation == annotation

    return proves


def tagged(*tags: str) -> Callable[[Entry], bool]:
    """A proof that one entry carries all of ``tags``."""

    def proves(entry: Entry) -> bool:
        return set(tags) <= set(entry.tags)

    return proves


def defaults_to(test: Callable[[Any], bool]) -> Callable[[Entry], bool]:
    """A proof that some field's declared default passes ``test``."""

    def proves(entry: Entry) -> bool:
        return entry.default is not REQUIRED and test(entry.default)

    return proves


def bounded(tp: type) -> Callable[[Entry], bool]:
    """A proof that some field of type ``tp`` is declared with a bound."""

    def proves(entry: Entry) -> bool:
        return (
            get_origin(entry.annotation) is Annotated
            and get_args(entry.annotation)[0] is tp
            and not {"ge", "gt", "le", "lt"}.isdisjoint(entry.tags)
        )

    return proves


def union_defaulting_to(test: Callable[[Any], bool]) -> Callable[[Entry], bool]:
    """A proof that the declared default of some union passes ``test``."""

    def proves(entry: Entry) -> bool:
        return {"union", "default"} <= set(entry.tags) and test(entry.default)

    return proves


def covers(entry: Entry, proof: str | Callable[[Entry], bool]) -> bool:
    """Whether an entry proves a feature: it carries the tag or passes the test."""
    return proof in entry.tags if isinstance(proof, str) else proof(entry)


def _not_utf8(default: Any) -> bool:
    if not isinstance(default, bytes):
        return False
    try:
        default.decode()
    except UnicodeDecodeError:
        return True
    return False


def _bare_custom_type(entry: Entry) -> bool:
    return "custom-type" in entry.tags and "json-schema-info" not in entry.tags


# Every feature the catalogue must cover, with the tag or the test that proves an
# entry covers it.
REQUIRED_FEATURES: Final[Mapping[str, str | Callable[[Entry], bool]]] = {
    # Scalars.
    "bool": declared(bool),
    "int": declared(int),
    "float": declared(float),
    "str": declared(str),
    "bytes": declared(bytes),
    "Decimal": declared(Decimal),
    "complex": declared(complex),
    "UUID": declared(UUID),
    "Path": declared(Path),
    "FilePath": declared(FilePath),
    "DirectoryPath": declared(DirectoryPath),
    "NewPath": declared(NewPath),
    "date": declared(date),
    "datetime": declared(datetime),
    "datetime, aware": declared(AwareDatetime),
    "datetime, naive": declared(NaiveDatetime),
    "datetime, past": declared(PastDatetime),
    "datetime, future": declared(FutureDatetime),
    "time": declared(time),
    "timedelta": declared(timedelta),
    "ByteSize": declared(ByteSize),
    "URL": declared(AnyUrl),
    "URL with a fixed scheme": declared(HttpUrl),
    "URL with several hosts": declared(PostgresDsn),
    "IPv4 address": declared(IPv4Address),
    "IPv6 address": declared(IPv6Address),
    "IP address of either version": declared(IPvAnyAddress),
    "IP network": declared(IPv4Network),
    "re.Pattern": declared(re.Pattern[str]),
    "bytes read by val_json_bytes": lambda entry: "val_json_bytes" in entry.config,
    "bytes written by ser_json_bytes": lambda entry: "ser_json_bytes" in entry.config,
    "Base64Bytes": declared(Base64Bytes),
    "Base64Str": declared(Base64Str),
    "format an author writes": declared(BASE64_BY_NAME),
    "encoder of the author's own": declared(MIRRORED_BYTES),
    "Any": declared(Any),
    "object": declared(object),
    # Enums and literals.
    "Enum with str values": declared(Color),
    "Enum with int values": declared(Level),
    "IntEnum": declared(Priority),
    "StrEnum": declared(Speed),
    "Flag": declared(Permission),
    "IntFlag": declared(Bits),
    "Enum with values JSON cannot hold": declared(Corner),
    "Enum with a value JSON cannot hold": declared(Padding),
    "Literal with one value": declared(Literal["only"]),
    "Literal with several values": declared(Literal["a", "b", "c"]),
    "Literal with mixed types": declared(Literal["auto", 5, False]),
    "Literal of an Enum member and a value": declared(Literal[Color.RED, "auto"]),
    "model with use_enum_values": "use-enum-values",
    # Constraints.
    "ge": "ge",
    "gt": "gt",
    "le": "le",
    "lt": "lt",
    "multiple_of": "multiple-of",
    "allow_inf_nan": "allow-inf-nan",
    "FiniteFloat": declared(FiniteFloat),
    "allow_inf_nan=False in the model": lambda entry: (
        entry.config.get("allow_inf_nan") is False
    ),
    "bound on a date": bounded(date),
    "bound on a datetime": bounded(datetime),
    "bound on a time": bounded(time),
    "bound on a timedelta": bounded(timedelta),
    "min_length": "min-length",
    "max_length": "max-length",
    "pattern": "pattern",
    "StringConstraints that transform": "transform",
    "min items": "min-items",
    "max items": "max-items",
    "PositiveInt": declared(PositiveInt),
    "NegativeInt": declared(NegativeInt),
    "NonNegativeInt": declared(NonNegativeInt),
    "PositiveFloat": declared(PositiveFloat),
    "Decimal max_digits": "max-digits",
    "Decimal decimal_places": "decimal-places",
    "StrictInt": declared(StrictInt),
    "Field(strict=True)": "field-strict",
    "Annotated[int, Strict()]": declared(Annotated[int, Strict()]),
    "model with strict=True": "model-strict",
    # Containers.
    "list": declared(list[int]),
    "set": declared(set[int]),
    "frozenset": declared(frozenset[str]),
    "deque": declared(deque[int]),
    "Sequence": declared(Sequence[int]),
    "fixed tuple": declared(tuple[int, str]),
    "variadic tuple": declared(tuple[int, ...]),
    "empty tuple": declared(tuple[()]),
    "nested lists": declared(list[list[int]]),
    "dict[str, T]": declared(dict[str, int]),
    "dict[int, T]": declared(dict[int, str]),
    "dict keyed by an Enum": declared(dict[Color, int]),
    "dict keyed by a Literal": declared(dict[Literal["a", "b"], int]),
    "dict keyed by a constrained string": "constrained-key",
    "Mapping": declared(Mapping[str, int]),
    "OrderedDict": declared(OrderedDict[str, int]),
    "defaultdict": declared(defaultdict[str, list[int]]),
    "Counter": declared(Counter[str]),
    "bare list": declared(list),
    "bare dict": declared(dict),
    "bare tuple": declared(tuple),
    # Structures.
    "TypedDict, total": declared(Point),
    "TypedDict, not total": declared(PartialPoint),
    "NamedTuple": declared(Reading),
    "stdlib dataclass": declared(Marker),
    "pydantic dataclass": declared(CheckedMarker),
    "dataclass field with init=False": declared(Stamped),
    "nested model": declared(Inner),
    "optional nested model": declared(Inner | None),
    "nested model with a default instance": defaults_to(
        lambda default: isinstance(default, BaseModel)
    ),
    "nested model with a default_factory": lambda entry: (
        entry.annotation is Inner and isinstance(entry.default, Factory)
    ),
    "list of models": declared(list[Inner]),
    "dict of models": declared(dict[str, Inner]),
    "self-recursive model": declared(Tree),
    "mutually recursive models": declared(Author),
    "parametrised generic model": declared(Box[int]),
    "RootModel as a field type": declared(Names),
    "RootModel as the whole model": "root-model",
    "extra allow": "extra-allow",
    "extra forbid": "extra-forbid",
    "extra ignore": "extra-ignore",
    "typed extras": "typed-extra",
    "frozen model": "frozen",
    "a setting that counts only while others have given values": "applies-when",
    # Unions.
    "optional scalar": declared(int | None),
    "optional union": declared(int | str | None),
    "union of scalars": declared(int | str),
    "numeric union": declared(float | int),
    "scalar or tuple": declared(float | tuple[float, float]),
    "union of models, smart mode": declared(Cat | Dog),
    "union discriminated by a field": "discriminator",
    "nested discriminated union": "nested-discriminator",
    "callable Discriminator with Tag": "callable-discriminator",
    "left_to_right union": "left-to-right",
    "union containing structures": declared(int | list[int] | str),
    "union with a static default": union_defaulting_to(
        lambda default: not isinstance(default, BaseModel)
    ),
    "union with an instance default": union_defaulting_to(
        lambda default: isinstance(default, BaseModel)
    ),
    # Aliases.
    "alias": "field-alias",
    "string validation_alias": "validation-alias",
    "AliasChoices": "alias-choices",
    "multi-step AliasPath": "alias-path",
    "alias_generator": "alias-generator",
    "populate_by_name": "populate-by-name",
    "validate_by_name": "validate-by-name",
    "validate_by_alias=False": "by-name-only",
    # Validators and custom schemas.
    "BeforeValidator": tagged("annotated-validator", "before"),
    "AfterValidator": tagged("annotated-validator", "after"),
    "WrapValidator": tagged("annotated-validator", "wrap"),
    "PlainValidator": tagged("annotated-validator", "plain"),
    "field_validator, before": tagged("field-validator", "before"),
    "field_validator, after": tagged("field-validator", "after"),
    "field_validator, wrap": tagged("field-validator", "wrap"),
    "field_validator, plain": tagged("field-validator", "plain"),
    "model_validator, before": tagged("model-validator", "before"),
    "model_validator, after": tagged("model-validator", "after"),
    "custom type with JSON schema information": tagged(
        "custom-type", "json-schema-info"
    ),
    "custom type without JSON schema information": _bare_custom_type,
    "WithJsonSchema": "with-json-schema",
    "SkipJsonSchema": "skip-json-schema",
    "type alias": declared(UserId),
    "generic type alias": declared(Pair[int]),
    "recursive type alias": declared(IntTree),
    "NewType": declared(UserName),
    # Defaults.
    "static default": defaults_to(lambda default: not isinstance(default, Factory)),
    "None default": defaults_to(lambda default: default is None),
    "default_factory": defaults_to(lambda default: isinstance(default, Factory)),
    "factory that takes the validated data": "factory-data",
    "validate_default=True": "validate-default",
    "secret default": defaults_to(lambda default: isinstance(default, SecretStr)),
    "dict default keyed by bytes": defaults_to(
        lambda default: isinstance(default, dict) and bytes in set(map(type, default))
    ),
    "dataclass instance default": defaults_to(
        lambda default: (
            dataclasses.is_dataclass(default)
            and not isinstance(default, (type, Factory))
        )
    ),
    "dataclass instance default with an InitVar": "init-var",
    "validated default with a validator that reads ValidationInfo": tagged(
        "validate-default", "with-info"
    ),
    "infinity default": defaults_to(
        lambda default: isinstance(default, float) and math.isinf(default)
    ),
    "NaN default": defaults_to(
        lambda default: isinstance(default, float) and math.isnan(default)
    ),
    "integer default beyond 2**53": defaults_to(
        lambda default: type(default) is int and default > 2**53
    ),
    "bytes default that is not UTF-8": defaults_to(_not_utf8),
    "enum member default": defaults_to(lambda default: isinstance(default, enum.Enum)),
    "nested instance default": defaults_to(
        lambda default: isinstance(default, BaseModel)
    ),
    "mutable default": defaults_to(
        lambda default: isinstance(default, (list, dict, set))
    ),
    # Secrets and encodings.
    "SecretStr": declared(SecretStr),
    "SecretBytes": declared(SecretBytes),
    "Secret[int]": declared(Secret[int]),
    "Json[T]": declared(Json[list[int]]),
    # Not representable.
    "Callable": declared(Callable[[int], int]),
    "arbitrary class with arbitrary_types_allowed": declared(Widget),
    "type[X]": declared(type[Widget]),
    "InstanceOf a model": declared(InstanceOf[Inner]),
    "InstanceOf a type JSON spells": declared(InstanceOf[date]),
    "re.Pattern of bytes": declared(re.Pattern[bytes]),
    "abstract number type": declared(numbers.Real),
    "runtime protocol": declared(HasLength),
    "SkipValidation": declared(SkipValidation[Widget]),
}
