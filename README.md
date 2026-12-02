<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/KiSchnelle/typantic/v1.0.0/logo/png/logo-dark-2x.png">
  <img alt="typantic" src="https://raw.githubusercontent.com/KiSchnelle/typantic/v1.0.0/logo/png/logo-light-2x.png" height="72">
</picture>

[![CI](https://github.com/KiSchnelle/typantic/actions/workflows/ci.yml/badge.svg)](https://github.com/KiSchnelle/typantic/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/typantic.svg)](https://pypi.org/project/typantic/)
[![Python](https://img.shields.io/pypi/pyversions/typantic.svg)](https://pypi.org/project/typantic/)
[![License](https://img.shields.io/badge/license-MIT%20AND%20OFL--1.1-blue.svg)](https://github.com/KiSchnelle/typantic/blob/v1.0.0/LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.21473880.svg)](https://doi.org/10.5281/zenodo.21473880)

typantic turns a pydantic settings model and the function that takes it into
a tool: a command line, settings files, a web page that launches and follows
its jobs, and an MCP server through which AI programs use it. You write the
model and the function; every interface reads that one model, and pydantic
validates what each is given. Jobs run on the server's machine, at Slurm or
PBS, on another machine over ssh, or in a container.

## Install

```console
$ pip install typantic
```

It needs Python 3.12 or newer. The library (`App`) runs on any platform;
`typantic serve`, `typantic ai` and `typantic mcp` need Linux or macOS.

## A whole tool

```python
from pathlib import Path

from pydantic import BaseModel, Field

from typantic import App


class Resize(BaseModel):
    """Resize every image in a folder."""

    folder: Path = Field(description="Folder with the images.")
    width: int = Field(800, ge=100, description="Width in pixels.")
    sharpen: bool = Field(default=False, description="Sharpen the resized images.")


def resize(settings: Resize) -> None:
    for image in sorted(settings.folder.glob("*.png")):
        sharpened = ", sharpened" if settings.sharpen else ""
        print(f"{image.name}: {settings.width} px wide{sharpened}")


app = App("imgtool")
app.add(Resize, resize)
```

With `imgtool = "imgtool:app.main"` under `[project.scripts]`, it runs as
`imgtool`:

```console
$ imgtool resize --folder photos --width 640 --sharpen
beach.png: 640 px wide, sharpened
forest.png: 640 px wide, sharpened
$ imgtool resize --folder photos --width 50
error: --width: Input should be greater than or equal to 100
$ imgtool resize --help
Resize every image in a folder.

USAGE ──────────────────────────────────────────────────────────────────────────
  imgtool resize [OPTIONS]

OPTIONS ────────────────────────────────────────────────────────────────────────
  --folder <path>             Folder with the images.
                            └ required
  --width <int>               Width in pixels.
                            └ at least 100; default 800
  --sharpen / --no-sharpen    Sharpen the resized images.
                            └ default off

HELP ───────────────────────────────────────────────────────────────────────────
  -h, --help                  Show this page.
  --config <file>             Read the settings from a YAML or JSON file.
  --generate-config <file>    Write a config template (- for standard output).
```

The exit status is 0 when done, 1 when the function raised, and 2 when the
line or a value is refused. A rule about values is a pydantic validator in the
model; every interface meets it.

## A settings file

Every command reads its settings from a YAML or JSON file too; flags win over
it, and a key no setting reads is refused:

```console
$ cat job.yaml
folder: photos
width: 640
$ imgtool resize --config job.yaml --sharpen
beach.png: 640 px wide, sharpened
forest.png: 640 px wide, sharpened
$ imgtool resize --config typo.yaml
error: typo.yaml: widht: no setting is read under this key; did you mean width?
```

`imgtool resize --generate-config job.yaml` writes a template with every
setting's description and default, each line a comment to uncomment.

## More from the model

| Write | Get |
|---|---|
| `Annotated[Path, Hint(positional=True)]` | an argument without a flag |
| `Hint(short="-w")`, `Hint(flag="--size")`, `Hint(envvar="IMGTOOL_WIDTH")` | a one-letter flag, another long flag, an environment variable |
| `@group("Output")` on a class | a heading on the help page and a section of the form |
| `Annotated[int, AppliesWhen(format="jpeg")]` | a setting that counts only while another has that value; `AppliesWhen(format="jpeg") \| AppliesWhen(fast=True)`, or in short `AppliesWhen.any(format="jpeg", fast=True)`, counts while either holds, and several markers on one setting must all hold |
| `token: SecretStr` | a secret: never shown, read with `--token @FILE` or `--token @-`, or asked for |
| a setting typed as a model | a flag per field, such as `--window-low` |
| `app.add(Clean, clean, name="clean up")` | commands in groups: `imgtool clean up` |
| `app.add(Resize, resize, name="")` | a tool whose one command runs at its root: `imgtool --folder photos` |
| `app.add(Train, "imgtool.training:train")` | the function imported only when its command runs |
| a function that returns a model | the result printed as JSON, or written to the file `TYPANTIC_RESULT` names |
| `App("imgtool", version="1.2", around=logged)` | `imgtool --version`, and a context entered around every run |
| `destructive=True`, `service=True`, `hidden=True`, `file_only=True`; `Output()` | labels that help, the server and AI programs respect |
| `imgtool --completion bash` (or `zsh`, `fish`) | a completion script |

`App`, `AppliesWhen`, `Hint`, `Output` and `group` are imported from
`typantic`.

Mark every path a command writes with `Output()`: the server asks before a
launch writes over what is there, and keeps an AI program's job from writing
where it may not. Mark destructive a command that can delete, or that runs
what it is given: an AI program runs it only where a project allows it.

A model that sets `loc_by_alias=False` asks pydantic to name a problem by the
field, not by the key that was given. A refusal then names the field
(`error: b: ...`) where it would name the flag (`error: --size: ...`), and the
form may show the problem above its boxes. Leave the setting at its default
where a field has an alias.

## The server

`typantic serve` runs a server for one person, on 127.0.0.1, with a web page:
it lists the installed tools, launches their commands as jobs and follows each
to its end.
A tool is served once its `pyproject.toml` names it:

```toml
[project.entry-points."typantic.apps"]
imgtool = "imgtool:app"
```

```console
$ typantic serve
typantic serves /home/ana/.typantic on login1.cluster.example
  Tools: imgtool 1.2 (1 command)
  Jobs: 0; 0 running, 0 queued
  Open: http://127.0.0.1:61000/login?token=…
  From another machine, first: ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 61000:127.0.0.1:61000 ana@login1.cluster.example
  The address lets anyone who has it act as you; keep it private.
  The address is valid until this server stops.
```

Open the `Open:` address. Each command gets a form made from its model:

![The form of a new job](https://raw.githubusercontent.com/KiSchnelle/typantic/v1.0.0/docs/img/1.0/new-job.png)

and each job a page with its log, files, settings and result, here in the
dark theme the page takes from the browser:

![A job's page](https://raw.githubusercontent.com/KiSchnelle/typantic/v1.0.0/docs/img/1.0/job.png)

A project holds its folders, where its jobs run and its usual values. Jobs go
on when the server stops. [docs/SERVER.md](https://github.com/KiSchnelle/typantic/blob/v1.0.0/docs/SERVER.md)
says how to reach it from a laptop, keep it running and add run locations.

## AI programs

An AI program, a program in which you talk to an AI model and which can use
other programs' tools, uses yours through the server. Add it by a name, and
give it the line printed as its MCP server:

```console
$ typantic ai add helper
Added the AI program helper: at most 6 launches a minute, 4 jobs not yet ended.
An AI program lists the commands and the projects and checks settings; it
launches jobs, sees what a run location has free and may ask a scheduler for
other resources for one job; it sees every job with its settings, log and
files, renames any job and stops only its own, and a job it runs again becomes
its own; it lists and reads the files this account reads and makes folders, but
not in the usual folders of keys, the system's own folders or the server's own
files; and the jobs it launches read and write as this account does.
It deletes no job and no project and changes no project, no run location's
command lines and no AI program; and only in a project that allows it does it
run a command marked destructive, run a job again or replace what a launch
would write over.

Give helper this line as its MCP server.
  On this machine:
    /home/ana/venv/bin/typantic mcp helper
  From another machine:
    ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 ana@login1.cluster.example /home/ana/venv/bin/typantic mcp helper
In Claude Code, for example, one command gives it the line.
  On this machine:
    claude mcp add --scope user typantic -- /home/ana/venv/bin/typantic mcp helper
  From another machine:
    claude mcp add --scope user typantic -- ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 ana@login1.cluster.example /home/ana/venv/bin/typantic mcp helper
Or give helper its own address: the page's Tools shows it while the server runs.
```

It works with the descriptions and validators you already wrote. `ai add`
says what an AI program does and what it may not, as above: it deletes no job
and stops only its own, and a command marked destructive runs, and a launch or
a run again replaces what exists, only where a project allows it. Tools on the
page says the same and shows each AI program with its limits:

![Tools with the AI programs](https://raw.githubusercontent.com/KiSchnelle/typantic/v1.0.0/docs/img/1.0/tools.png)

`typantic ai remove helper` takes access away.
[docs/AI.md](https://github.com/KiSchnelle/typantic/blob/v1.0.0/docs/AI.md)
says where the line goes in each AI program and what it may do.

## Testing a tool

`app.main([...])` runs a command line and raises `SystemExit` with its exit
status, so plain pytest tests a tool:

```python
import pytest

from imgtool import app


def test_every_image_is_resized(tmp_path, capsys):
    (tmp_path / "beach.png").touch()

    with pytest.raises(SystemExit) as ended:
        app.main(["resize", "--folder", str(tmp_path), "--width", "640"])

    assert ended.value.code == 0
    assert capsys.readouterr().out == "beach.png: 640 px wide\n"


def test_a_narrow_width_is_refused(tmp_path, capsys):
    with pytest.raises(SystemExit) as ended:
        app.main(["resize", "--folder", str(tmp_path), "--width", "50"])

    assert ended.value.code == 2
    assert "--width" in capsys.readouterr().err
```

A model the command line cannot serve is refused the first time its command
runs, so such a test fails on it.

## Upgrading from 0.9

1.0 keeps nothing of 0.9's Python API; the
[changelog](https://github.com/KiSchnelle/typantic/blob/v1.0.0/CHANGELOG.md)
says what stands in place of each name.
