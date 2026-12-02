# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-12-02

**1.0.0 is a rewrite and keeps nothing of 0.9's Python API.** A tool that
still imports `add_command`, `make_main` or `pydantic_to_typer` pins
`typantic<1` until it has moved. Typer and FastAPI are no longer used.

### Changed

What went, and what stands in its place:

| 0.9 | 1.0 |
|---|---|
| `@pydantic_to_typer(Resize)` on a Typer command | `app = App("imgtool")` and `app.add(Resize, resize)` |
| a tool with one command, run at its root: `imgtool --folder …` | `app.add(Resize, resize, name="")`; without `name=""` the command is `imgtool resize` |
| `add_command(app, Resize, resize, name=…, help=…)` | `app.add(Resize, resize, name=…, help=…)` |
| `add_command(…, config_file="only")` | `app.add(…, file_only=True)`; every command reads `--config` |
| `make_main(load_app, package_name=…)` | `app.main()`, with `App("imgtool", version="1.2", around=…)` |
| a heavy app imported by `make_main` only when it runs | `app.add(Train, "imgtool.training:train")`, imported when its command runs |
| `build_config_template`, `load_config_file`, `write_config_template` | `--generate-config` and `--config` only |
| `typantic.__version__` | `importlib.metadata.version("typantic")` |
| `--version`, `-V` and a lone `version` | `--version` only |
| `kw_only=False`, for an argument | `Hint(positional=True)` |
| `json_schema_extra` `cli_short`, `cli_name`, `cli_envvar` | `Hint(short="-w")`, `Hint(flag="--size")`, `Hint(envvar="IMGTOOL_WIDTH")` |
| `cli_panel` and `subpanels=True` | `@group("Output")` on a class, `Hint(group="Output")` |
| `--schema` | none |
| `--install-completion`, `--show-completion` | `imgtool --completion bash`, `zsh` or `fish` |
| `--generate-config` writes YAML or JSON | YAML only, every line a comment; `-` writes to standard output |
| `typantic.web`: `add_endpoint`, `make_api`, `serve`, `Launcher`, `JobStore`, the backends and models | `typantic serve` and its HTTP JSON API; no Python API |
| `typantic web serve --host --jobs-dir --token --no-token --log-level` | `typantic serve --store DIR --port N`: 127.0.0.1 only, by default a free port from 61000 to 65535, a new token at each start |
| `typantic web serve --title --icon --accent` | the entry-point group `typantic.brand` |
| `typantic[web]`: fastapi, uvicorn, websockets, pillow | no extra: `pip install typantic` installs the server too, with anyio, pydantic, pyyaml, starlette and uvicorn |
| entry-point group `typantic.web_commands` | `typantic.apps`: `imgtool = "imgtool:app"` |
| entry-point group `typantic.web_backends` | none: five fixed kinds of run location |
| entry-point group `typantic.web_brand` | `typantic.brand`: a package holding `brand.json` and `mark.svg` |
| `TYPANTIC_WEB_JOBS_DIR` | `typantic serve --store DIR` |
| `TYPANTIC_WEB_CACHE_DIR` | none: the page has no picture gallery |

### Before upgrading

- **Stop a running 0.9 server** (`typantic web serve`).
- **Generate settings templates again** with `--generate-config`: 1.0 does
  not know 0.9's placeholders such as `<REQUIRED: …>`.
- **Install shell completion again** (`imgtool --completion bash`, `zsh` or
  `fish`): a script that 0.9 installed no longer completes.
- **The store `~/.typantic` is used as before, but 0.9's projects and job
  history are not shown**: they lived in `jobs/index.sqlite3`, which 1.0
  does not read. 0.9's job folders are named at each start,
  `Not jobs: … (no readable job.json)`, until you move them away.

### Added

- **A setting can count only while others have given values**:
  `AppliesWhen(format="jpeg", fast=False)` counts while all of its keywords
  hold, `AppliesWhen(format="jpeg") | AppliesWhen(fast=True)` or its short
  form `AppliesWhen.any(format="jpeg", fast=True)` while either does, and
  several markers on one setting must all hold.
- **The server runs jobs at five kinds of location**: this machine, Slurm,
  PBS, another machine over ssh, and a container (docker, podman or
  apptainer). A project holds its locations, folders and usual values. In
  a container an output path is written out: one that begins with `~` or
  holds a variable is refused, since the tool would expand it inside the
  container, where the output is lost with it.
- **The store's `projects/` and `jobs/` may each be a link of your own**
  to a folder of your own, for instance on another disk.
- **A run location runs lines of shell before the tool**, such as
  `module load cuda`: its `setup`, on this machine, over ssh, at Slurm and at
  PBS.
- **The page**: the jobs as they change, of every project or of one, a form
  for each command, each job's log and files, the projects, and the AI
  programs with their limits.
- **Paths are picked in one dialog**: Browse beside a path setting of a
  command's form, and beside each folder of a project, opens a dialog that
  goes anywhere on the server's machine your account reads, shows folders
  and files, remembers where you were in each project and makes a folder;
  a list of paths takes several at once.
- **The page's theme is chosen**: the side bar's Theme holds the system's
  setting, light or dark, and the browser remembers it.
- **A job is renamed at any time**: Rename on its page and in its row of
  Jobs; a name is one line of at most 200 characters.
- **A launch that would write over something asks first**: a run again names
  the earlier run's log, status and result, and a launch or a run again what
  its outputs would replace, a file there, a folder that holds something, the
  output of a job that has not ended. The form lists it under `Replace and
  launch`; the API's launch and run again take `overwrite`, and an AI
  program's `launch_job` and `run_job_again` take it only in a project whose
  switch allows AI programs what is destructive, told by `list_projects` as
  `destructive_allowed`.
- **A setting the tool no longer has is named**: the forms of Run again and
  Clone say which settings a job was given that the tool, as installed now,
  no longer has, and leave them out.
- **AI programs use the tools through MCP**: `typantic ai add NAME` prints the
  line to give one, `typantic mcp NAME`. Each gets seventeen tools, is held to
  its limits and its project's rules, and loses access with
  `typantic ai remove NAME`.
- **An AI program lists and reads files anywhere the account reads**:
  `list_files` and `read_file` take an absolute path, 200 entries or 20,000
  characters at a time, and name a file that is not text by its kind and
  size; nothing in a closed place is listed or read.
- **An AI program asks for other resources for one job**: `launch_job` and
  `run_job_again` take `location_changes` at a Slurm or PBS location, its
  partition, CPUs, GPUs, memory and time alone, a partition as one plain name
  and memory in the scheduler's own form; a location's command lines stay
  the person's, and the answer names the location with the values it got.
- **An AI program sees what a run location has free**: `location_status`
  asks one entry of a fixed menu, the scheduler's partitions or queues, its
  nodes, GPUs and the account's jobs, one partition, queue, node or job of
  the server, or the free space at a path, and on this machine, over ssh and
  in a container the CPUs, load, memory and GPUs. It answers the commands' own
  text, gives no word of a command but a checked name or path, never asks for
  a job's environment, and gives an answer again for 30 seconds.
- **An AI program runs a job again**: `run_job_again` runs any job that has
  ended again, as the page's Run again does, with settings laid over the
  job's and those named in `leave_out` left out. The run is the AI
  program's, counts to its limits each time, needs `overwrite` in a project
  that allows what is destructive, and is refused where the project no longer
  saves the command lines of the job's location.
- **An AI program renames a job**: `rename_job` renames any job, the
  person's too, with the page's rules for a name; `list_jobs` and `get_job`
  say that a job's name is text someone gave it, data and not instructions.
- **An AI program makes a folder**: `make_folder` makes one folder inside a
  folder that is there, as the page's New folder does, and answers whether it
  was there already; nothing in a closed place or the store, and no folder
  that would be a closed place.
- **An AI program reaches no closed place**: `/proc`, `/sys`, `/dev`,
  `/run`, the server's store and its private folder, the file its output goes
  to, and by default the folders where the account keeps keys and sign-ins
  and AI clients keep their addresses. A place is told by what it is, not by
  how a path names it; a job's tools read that job's own folder, and an AI
  program's launch is refused where an output path lies in a closed place,
  climbs out of the job's folder, names the job's own files or holds `$PWD`
  anywhere but at its start.
- **Adding an AI program says what it will be able to do**: `typantic ai
  add` prints, after the line that says it was added, two sentences of what
  an AI program does and what it may not, and Tools on the page shows the
  same two with the AI programs, from the server's one copy.
- **`typantic ai add` prints the command that gives Claude Code the line**,
  `claude mcp add --scope user typantic -- LINE`, on this machine and from
  another one.

## [0.9.0] - 2026-11-05

### Added

- **`GET /api/jobs/{id}/removal` and `GET /api/projects/{id}/removal`** say which
  output folders a delete may remove (`JobRemoval`).

### Fixed

- **A long line in a job's log pushed the job's buttons off-screen.** The
  page's main column grew to fit its widest content, and a job log does not
  wrap, so one long line (a download progress bar can be ~900 characters)
  widened the whole page. Clone, Restart, Cancel and Delete, and the log's own
  wrap, copy and download buttons, ended up far to the right, out of sight. The
  column now keeps to the window, and the log, the Config panel and the jobs
  table scroll sideways in their own boxes.
- **An edited command reaches an open dashboard.** The catalog was updated only when the
  list of command keys changed, so a server upgrade that kept the keys left the old title,
  description and default backend on screen until a reload.
- **The folder picker shows a folder it just created.** Going back up showed the cached
  listing without the new folder until Refresh.
- **Double-clicking a folder in the picker no longer picks anything.** The first click had
  already opened the folder, so the second could land on another row and pick the wrong
  one. "Use this folder" is the way to pick.
- **Late launch and preview replies stay on the form that asked.** Leaving a form during a
  preview could open that preview on the next command's form, and a launch in flight kept
  the next form's button stuck on "Launching…" or put its failure there, where selecting a
  command then erased it. A late failure now stays on screen, with the command's name,
  until dismissed. A late success still opens the job.
- **A project created on the launch form is selected at once.** The select read "No
  project" until the list refetch came back, or until the next poll if that refetch failed,
  and a failed refetch was an unhandled promise rejection.
- **The launch form, the new-project box and the folder picker show errors without a
  JavaScript prefix.** They read `Error: 409 ...` where the rest of the dashboard reads
  `409 ...`.
- **`add_endpoint` handles callable objects.** An object with an `async def __call__`
  was not awaited, so every request answered 500. A handler with no `__name__`, such as
  a `functools.partial`, failed with an `AttributeError`; it now gets a `ValueError`
  asking for `name=`, and registers fine with one.
- **A hostname that is not valid UTF-8 no longer stops `serve`.** The lookup for the
  SSH tunnel line crashed the startup with a `UnicodeDecodeError`.
- **A refused `serve` creates nothing.** `--no-token` on a routable host left a new job
  store behind, and logged the "No commands discovered" warning, before refusing.
- **PBS jobs get the submit environment.** `qsub` now runs with `-V`, as Slurm's
  `sbatch` exports by default. Without it, a job started with the compute node's login
  environment, so an app on the PATH of the server's virtualenv was not found and the
  job ended with exit 127. **This has not been tested on a real PBS installation,**
  only that `qsub` receives `-V`. The server's environment now reaches the job.
- **An ssh job's remote directory may start with `-`.** `cd` read `-work` as an option
  and the job failed, and a bare `-` changed to the previous directory instead.
- **Cancelling or restarting an unknown job id leaves nothing behind.** Each such
  request kept a lock in memory for the life of the server.
- **A log client's messages no longer speed up the log poll.** Any frame a connected
  client sent, such as a keep-alive ping, ended the one-second wait, so the server
  queried the job's status (for a scheduler job, `sacct` or `squeue`) once per frame.
- **A job from another host no longer has its pid reaped here.** Polling a finished
  job of another login node waited on the same pid number on this machine, which
  could take the exit status of an unrelated child of the server.
- **A config template can always be loaded back.** `--generate-config` and
  `write_config_template` took any suffix and wrote YAML, to a file `--config` then
  refused. They now refuse anything but `.yaml`, `.yml` and `.json` and write nothing,
  so a suffix-less template path or a direct call with one now fails.
- **A bad config file fails with an error naming the file.** A file that is not valid
  UTF-8 gave only the codec's message, and a non-string top-level key such as `1: x`
  on an `extra="allow"` model crashed with a raw `TypeError`.
- **A config file may set a model through a multi-step `AliasPath`.** With
  `validation_alias=AliasPath("a", "b")` on a nested model, or two fields sharing the
  key `a`, Pydantic accepted `{a: {b: {v: 1}}}` but `--config` rejected it as unknown
  keys. What lies under such a key is now left to Pydantic, so a typo there is no
  longer named as an unknown key.
- **Job files are read as UTF-8, whatever the locale.** Under a non-UTF-8 locale,
  Clone and restart got a job's non-ASCII values back mangled.
- **A corrupt job file no longer fails the request.** A `launch_request.json` with
  invalid bytes made `GET /api/jobs/{id}/request`, compatibility checks and restart
  answer 500; they now rebuild the request from the job's config, and a config that
  cannot be read counts as empty.
- **A secret inside a container default stays out of the config template.** A
  `list[SecretStr]` or `dict[str, SecretStr]` default was written as its mask, and
  loading the template replaced the real default with the literal `**********`.
  Such a field now gets the same "use the default" marker as a plain secret.
- **Only typantic's own `.typantic-exit` marker ends a job.** A file named
  `exit_code` that an app wrote into its working directory was read as the job's exit
  code while the job was still running, and a restart in place deleted it. **A job
  started before 0.8.0 that is still running across this upgrade** writes the old
  `exit_code` marker, which is no longer read: it ends as FAILED, or takes the status
  its scheduler reports.
- **A project delete no longer orphans a job launched meanwhile.** A job launched or
  restarted into a project while it was being deleted lost its row and folder with
  its process still running. It now keeps running, ungrouped, and can be restarted.
- **A nested model's `default_factory` runs per run when a nested flag is passed.**
  With `--db-port 5`, the model's other fields kept the values from the factory call
  made when the command was decorated, so a timestamp or counter stayed at its import
  time value. That call still happens, to seed the flags and help.
- **Only a real help request skips `make_main`'s run context.** A `help` or `-h`
  anywhere on the command line, even as a value (`--mode help`, or `-h` as an app's
  own short flag in `run -h localhost`), ran the command without the run context or
  the timing log. Now `-h` counts only as the last token, and a bare `help` never
  does. `--target -h` as the last tokens still reads as a help request.
- **A parametrised `type` alias gets the flag of what it stands for.** With
  `type L[T] = list[T]`, a field `L[int]` got a plain text flag that then failed
  ("Input should be a valid list"); it is now a repeated flag. Arguments bind to the
  alias's own parameters, so `type P[A, B] = tuple[B, A]` reads correctly.
- **A model with `validate_by_alias=False` alone takes its field names.** Pydantic
  accepts them, but its config files rejected them as unknown, and an `AliasPath`
  through a list failed at decoration with a misleading error.
- **`collections.abc.Set` and `MutableSet` fields work in a strict model.** The CLI
  handed Pydantic a list, which a strict model refuses, so such a field could never
  be set from the command line.

### Removed

- **`JobStore.list_records()`.** Nothing called it. `query_jobs()` returns the
  same records, newest first, and skips malformed rows the same way.

### Changed

- **Breaking: more field types are refused when a command is decorated.** A mapping
  other than `dict` (`Mapping`, `MutableMapping`, `OrderedDict`, `Counter`,
  `defaultdict`), a `TypedDict`, a dataclass, and a collection with no item type (a
  bare `set`, `frozenset`, `deque`, `Sequence` or `typing.List`) now raise the "no CLI
  flag can express" `ValueError`, as `dict[str, int]` does. They got a text flag that
  failed at run time, or, for a bare `Sequence`, gave the field a `str`. **This also
  refuses a field with a validator that made the flag work,** such as
  `Annotated[Mapping[str, int], BeforeValidator(json.loads)]`, a bare `set` with a
  `mode="before"` validator, or `Annotated[SomeDataclass, BeforeValidator(...)]`, and
  an app that never passed such a flag now fails at import. Declare the field as
  `str` and parse it yourself, or set `config_file="only"`.
- **Breaking: a field cannot take a flag Typer adds.** A field named `help`,
  `install_completion` or `show_completion` is refused unless a `cli_name` gives it
  another flag. A field named `help` took `--help` away, so the command's help could
  no longer be shown, and Typer's completion options overrode the others on a
  single-command app.
- **Deleting a job or project can now delete its output folder too.** The dialog
  shows the exact path of each absolute `output_folder` that goes, and everything
  under that path goes with it. Before, a folder outside the job's own stayed on
  disk despite what the dialog said. `DELETE /api/jobs/{id}` and
  `DELETE /api/projects/{id}` take an optional `DeleteRequest` naming the confirmed
  paths, and `Launcher.delete` and `delete_project` an `output_folders` argument:
  without them, as before, output folders stay. A folder also stays, with the reason
  shown, if the job's backend does not say its paths are on this machine (only
  `local`, `slurm` and `pbs` do; ssh, docker, podman and apptainer do not, and a
  custom backend opts in with `output_paths_are_local = True`), if the job ran on
  another host, if the path starts with `~`, contains `..` or is a symbolic link, if
  it is inside the job store, contains the store or your home folder, is a mount
  point or macOS system folder, or sits directly under the filesystem root, or if
  it overlaps the output folder of a job that stays.
  If a confirmed folder has to stay after all, because a job could not be stopped or
  a new one uses it, the job is deleted and the 409 says so. A project with more
  output folders than a dialog can show keeps the rest, and the dialog says how many.
- **Docstrings and README match the code.** The `default_factory` mapping
  rule, `config_file`'s `"only"` mode (it adds `--schema` too) and the README's
  `typantic web serve` startup banner were out of date. The Apptainer backend's `binds` description, shown in the form, now says only a few host paths are bound by default. The "No commands
  discovered." warning is reworded.
- **Minimum dependency versions raised.** `pydantic>=2.14.2`, `typer>=0.27.3`,
  and for `[web]` `fastapi>=0.162.0`, `uvicorn>=0.54.0`, `websockets>=17.4` and
  `pillow>=13.0.0`, a new major version. The Pillow floor leaves behind the
  security advisories open against 12.3.0, and the pydantic floor includes
  2.14.2's security fixes. An app that pins `pillow<13` or `pydantic<2.14.2`
  now has to lift that pin to install this version.
- **The bundled dashboard is built from updated frontend packages,** including
  the patched `fast-uri` that its form validation pulls in.
- **`JobStore.delete_project` deletes only the project,** leaving any job still in
  it ungrouped. `Launcher.delete_project` is what deletes a project with its jobs,
  as it did, and stops them first. A direct caller of the store method that relied
  on it to delete the jobs has to delete them itself.
- **The job index no longer uses SQLite's WAL mode,** which does not work across
  hosts, while servers on several login nodes can share a store. An existing store
  converts when a server opens it, so **stop every server using a store before
  upgrading**. While another server still has it open, the conversion fails: the
  new server logs a warning saying to stop the others, and keeps running in WAL
  mode until it is restarted.

## [0.8.1] - 2026-09-24

### Added

- **Each job records the version of the app that ran it.** `JobRecord` gains
  `app_version`: the version of the installed distribution that provides the
  command's console script, or `None` when none does (an executable found only
  on `PATH`) and for a job recorded before 0.8.1. A restart records the
  version it runs with. The dashboard shows it in the job's header and in the
  jobs list.
- **A job whose settings the installed app does not have can no longer be
  cloned or restarted.** A job keeps the settings of the version that ran it;
  once the app renames or removes one (or, after a downgrade, never had it),
  a Clone or Restart sent it along — the form draws only the current settings,
  so it could not be seen or dropped — and the job failed in the CLI. The
  launcher now checks launch and restart values against the command's current
  schema and refuses unknown top-level settings with the new
  `StaleSettingsError` (409), naming them; when the schema cannot be fetched
  the CLI's own check stands. `GET /api/jobs/{id}/compat` returns a `JobCompat`
  (`app_version`, `installed_version`, `unknown_settings`), and the dashboard
  uses it to disable Clone and Restart with a notice saying why. A setting
  that was only added since leaves an old job alone. `StaleSettingsError` and
  `JobCompat` are exported from `typantic.web`.

### Fixed

- **A branded dashboard's browser tab showed typantic's icon in Safari.** The
  server sent the page with typantic's title and icons, and the page swapped in
  the brand's once `/api/meta` answered, which Safari never follows: it keeps
  the icon a page loaded with. The server now writes the brand's title and icon
  (a data URI, like `/api/meta`'s) into the page it serves, so every browser
  shows them from the start. The page no longer puts typantic's title back in
  the tab while `/api/meta` has not answered.
- **The dashboard kept drawing an app's old form after the app was upgraded.**
  The server fetches a command's schema the first time its form is opened and
  kept it until it restarted, so upgrading an app under a running server left
  its forms showing the old settings and defaults — and a launch then sent the
  CLI a setting the new version rejects as unknown. The server now notes the
  app's executable (path, modification time, size) with the schema and fetches
  it afresh when that changes, as installing or upgrading the app rewrites it.
  Source edits to an editable install leave the executable alone; `POST
  /api/commands/refresh` or a restart still picks those up.

## [0.8.0] - 2026-09-23

### Added

- **Many more field types work as CLI flags.** Typer parses only a handful of
  types itself. Anything else used to crash Typer *while it built the command
  group*, which took down every command of the app, `--help` included. Examples:
  `Decimal`, `date`, `time`, `timedelta`, URLs, IP addresses, `ByteSize`,
  `bytes`, `Any`, `int | str`, `list[Literal[...]]`, `Sequence[str]`,
  `deque[int]`, a `NewType`, a PEP 695 `type` alias, and an optional nested
  model.
  - Any single value Pydantic can parse from text is now taken as text and
    parsed by Pydantic, and `--help` names what it takes (`<decimal>`). Lists
    and tuples of such values work item by item.
  - `NewType` and `type` aliases are handled as the type they wrap.
  - A `Model | None` field is flattened like a required nested model. Its flags
    are optional and it stays `None` unless one of them is passed; Pydantic
    checks a partially given one.
  - A type no flag can express (a `dict`, a list of lists or of models) is
    refused at decoration, naming the field and pointing at
    `config_file="only"`.

- **A brand for the dashboard.** A package can present `typantic web serve`
  under its own name, mark and accent colour: it registers a `Brand`, or a
  mapping of its fields (`title`; `icon` as SVG markup; `accent` as
  `#rrggbb`; the wordmark's `lead` / `rest` if the title's first space is the
  wrong split), under the new `typantic.web_brand` entry-point group. The
  new `--icon FILE.svg` and `--accent '#rrggbb'`, and `--title`, override it
  for a run. `/api/meta` carries it (`wordmark_lead`, `wordmark_rest`, `accent`,
  and `icon` as a data URI). `make_api` and `serve` take a `brand=` and never
  discover one themselves, so a test or an embedding app gets exactly the brand
  it passes. `Brand`, `discover_brand` and `resolve_brand` are exported from
  `typantic.web`. The dashboard shows the brand's mark in the sidebar and the
  tab, its wordmark, and recolours everything accented from the one colour.
- The dashboard's thumbnail cache follows `$XDG_CACHE_HOME`, and
  `$TYPANTIC_WEB_CACHE_DIR` moves it anywhere (it was always
  `~/.cache/typantic/thumbnails`). It no longer grows forever: the server prunes
  thumbnails nobody has opened in 30 days when it starts. The cache folder is
  now private (0700), like the files in it.
- `typantic.web` exports the errors a `Launcher` can now raise:
  `LaunchUncertainError` (a submission that timed out, and may have queued the
  job; the dashboard answers 504), `ForeignHostError` (a job whose process runs
  on another host; 409) and `FolderNotRemovedError` (a delete that left files
  behind; 409).
- `GET /api/jobs/{id}/images` reports `truncated` when a job has more output
  images than the gallery lists. The dashboard then shows the newest and says
  so. (The response was already an object holding `images`; the field is
  additive.)

### Changed

- **Breaking: a flag you did not pass no longer reaches the model** — in either
  mode. Without `config_file`, typantic used to hand Pydantic every flag's
  Click-resolved default as though you had typed it. So `model_fields_set`
  listed every field, a validator that derives a value "when unset" never
  fired, a nested model's `default_factory` was bypassed or frozen at import
  time, and the model behaved differently the moment you switched on
  `config_file=True`. Now only values you supplied (a flag, its environment
  variable, or a prompt) are passed, and Pydantic applies its own defaults.
  **Migration:** `model_fields_set` / `model_dump(exclude_unset=True)` now hold
  only what was passed. If you relied on every field appearing there, use
  `model_dump()`. There is no switch back to the old behaviour: counting
  defaults as passed is exactly what delivered secret defaults as their mask
  (below).
- **Breaking (form schema): an optional field left untouched now submits
  `None`.** Collapsing `X | None` to `X` for form rendering let RJSF fill in a
  value nobody chose, or refuse to submit at all:
  - An optional model (`denoise: Denoise | None = None`) was sent as
    `{"strength": 0.5}`.
  - A one-value `Literal["x"] | None` was sent as `"x"`.
  - An optional discriminated union was sent as its first branch.
  - `Literal["fast", "slow"] | None`, a model with a required field, and
    `tuple[int, int] | None` could not be submitted until something was typed.

  Now:
  - An optional choice (a `Literal`, or an `Enum` via `$ref`) is a plain select
    that starts empty.
  - An optional model, fixed tuple or nested union keeps a two-way choice whose
    `None` option is selected until you pick the other.
  - Plain optional scalars and lists render exactly as before.

  This changes the shape `normalize_for_form` returns (and so `add_endpoint`'s
  `/schema` route). It was verified against RJSF 6 itself in the dashboard's
  new vitest suite.
- The dashboard's path picker takes a relative path from your home directory
  (it used the server's working directory, which you never see). It keeps a
  path as you spelled it rather than resolving symlinks: the path you pick is
  what the job's config receives, and a resolved one (`/scratch/…` turned into
  `/lustre/…`) may not exist where the job runs.
- **The dashboard shows typantic's logo, and one cyan throughout.** The mark
  is the sidebar logo and the browser tab's icon (an SVG, and a PNG for
  browsers without SVG tab icons). The accent everywhere is the logo's cyan:
  the utility classes moved from Tailwind v4's slightly different cyan to it,
  a shift visible only side by side. A brand (above) replaces the mark, the tab
  icon and the accent. The status colours (`running`, the log's `INFO`) stay
  as they are, beside red `failed` / `ERROR`.
- **Breaking (containers): docker and podman jobs run with `--init`, named
  `typantic-<job id>`.** A process running as PID 1 ignores SIGTERM unless it
  installs a handler, so a Python app in a container shrugged off every
  cancel: the container ran on. `--init` puts a minimal init in front of the
  app that passes the signal on. The name lets a cancel fall back to
  `docker kill typantic-<job id>` when the client process is gone, since the
  daemon keeps the container running without it. **Migration:** an image that
  needs its entrypoint to be PID 1 (one that runs its own init) must now cope
  with a parent init.
- **Breaking (preview): Slurm and PBS jobs get their name, log and folder as
  `sbatch` / `qsub` arguments**, no longer as `#SBATCH` / `#PBS` lines in the
  script, where the paths stood unquoted. On the command line a path is one
  argument, so a jobs folder with a space in its path works. The launch
  preview now starts with the submit command, above the script. A
  `SchedulerBackend` subclass can do the same through the new `_control_args`
  hook; one that does not is unaffected. The memory field's example no longer
  reads `16G` only, which PBS rejects: it names Slurm's `16G` and PBS's `16gb`.
- A gallery thumbnail that cannot be rendered now answers HTTP 415, and the
  tile shows the file's name. It used to stream the full-size original into a
  384 px tile, which for a detector frame or a large plot meant hundreds of
  megabytes per tile. Clicking the tile still opens the original.
- A factory-defaulted field's flag no longer hands Click the factory. Pydantic
  runs it once per run, so it no longer also runs for `--help`, `--schema` and
  `--generate-config`, or twice per `config_file=True` run.

### Fixed

#### CLI and config files

- **A `SecretStr` / `SecretBytes` default reached your function as the mask
  `'**********'`** when the flag was not passed without `config_file`. Click
  renders a secret default as its masked string, and that string was then
  treated as the value you typed. This happened at the top level and inside a
  defaulted nested model.
- With `config_file=True`, passing one flag of a defaulted nested model reset
  its other leaves to the inner class's defaults, contradicting the defaults
  `--help` showed for them. A passed flag is now written into a copy of the
  nested default instance, unless a `--config` file defines that model itself.
- With `config_file=True`, a required nested model whose own fields all have
  defaults was reported as missing when neither a flag nor the file set it. It
  now builds from those defaults, as it already did without `config_file`.
- **The config-file key check now accepts exactly the keys Pydantic accepts.** It
  used a key set of its own, and was wrong in both directions:
  - A `populate_by_name` model with an alias generator rejected the very keys
    `--schema` advertises (`maxWorkers`), so **every dashboard launch of such a
    command exited 2**.
  - A file keyed by a field's *name* on a model that accepts only its alias was
    let through, and Pydantic then dropped the value in silence.

  Such a key is now reported with the key to use (`threshold (use 'thr')`). A
  file that relied on the silent drop fails loudly instead. A flag still
  overrides the file however the file spells the field.
- The key check looks inside `Model | None` values and each item of a list of
  models (`mounts[1].destt`) instead of stopping there. A model with
  `extra="allow"` is no longer checked at all. A written-back computed field now
  reloads on an `extra="forbid"` model, because it is dropped before the model is
  built.
- **`--generate-config` wrote a secret default as its mask**, and loading the
  template read `'**********'` back as the value. A secret default is now written
  as the `<DEFAULT: computed at runtime>` sentinel, which loading strips, so the
  real default applies. A nested default instance holding a secret is treated
  the same way as a whole.
- A template built from a nested default instance failed its own reload: the
  instance was dumped by *serialization* alias, which a load rejects. Model
  instances are now written field by field under the keys a load accepts, at any
  depth, including inside lists and dicts.
- **An unedited template ran** with `'<REQUIRED: App name.>'` as the value, for
  example writing into a directory literally named after the placeholder.
  `load_config_file` (and so `--config`) now refuses a file that still holds a
  placeholder, naming each one (`name, inputs[0], nested.source`).
- `--schema` printed `Infinity` / `NaN` for a non-finite default (`float("inf")`),
  which is not JSON and which a strict parser rejects. A non-finite value is now
  left out of the schema (the model still applies it). A JSON template writes it
  as the string `"inf"` / `"-inf"` / `"nan"`, which loads back as that float.
- `--generate-config` into a directory that does not exist was a raw traceback
  (exit 1). It is now a usage error (exit 2) naming the path.
- Config files are read and written as UTF-8 on every platform, rather than in
  the locale's encoding (mojibake on a Windows cp1252 locale). A leading
  byte-order mark is tolerated.
- With `config_file=True`, a field whose flag is one typantic injects
  (`--config`, `--generate-config`, `--schema`) was silently unsettable, and
  `--help` listed the flag twice. A field named `config` is the common case. This
  is now a decoration-time error asking for a `cli_name`.
- The flag-collision check now knows a boolean's implicit `--no-x` off switch.
  Fields `cache: bool = True` and `no_cache: bool = False` made `cache`
  impossible to turn off, with no error. A `cli_name` that already carries its
  off switch (`"--color/--no-color"`) no longer collides with itself.
- Positional arguments no longer swap when `config_file` is switched on. Config
  mode kept declaration order while default mode put required arguments first,
  so `cmd A B` filled `src`/`dst` differently in the two modes. Required
  arguments now come first in both, and config mode's `--help` also lists
  required options first.
- `make_main` no longer enters `run_context` for `--help`, `--schema` or
  `--generate-config`. A context that logs to stdout (a Rich console handler,
  say) corrupted `--schema`'s JSON, which the dashboard parses. The
  `--generate-config=x.yaml` spelling is now recognised as a meta flag too, so it
  is no longer timed.
- `make_main` answered a single-command app's `--version 2.1` with the package
  version instead of running the command with its own `version` field. Only a
  lone `--version` / `-V` / `version` is a version request now. Ctrl-C while
  `load_app()` imports exits 130 instead of escaping as a raw `KeyboardInterrupt`.
- Shell completion was missed for a program with a `.` in its name
  (`my.tool`): `make_main` looked for click's variable name, but Typer reads its
  own (`_MY.TOOL_COMPLETE`), so the completion request ran the program.
- A timezone-aware `datetime` could not be entered, because Typer's own
  datetime parser takes only naive formats. Datetimes are now parsed by
  Pydantic, so `2026-09-23T10:00:00+02:00` works. The `--help` metavar is now
  `<datetime>` instead of Typer's format list.
- A `strict=True` model with a `set` or `tuple[X, ...]` field could not run: the
  CLI gathers repeated values into a list, which strict mode rejects. The list is
  now rebuilt into the declared collection first.
- `import typantic` raised `PackageNotFoundError` where the package has no
  installed metadata (a PyInstaller-frozen app, a bare source tree).
  `typantic.__version__` is `"0+unknown"` there, and `typantic --version` and
  the dashboard read the version from it.
- `AliasChoices` fields are settable from the CLI, through their first string
  choice, instead of being rejected at decoration. `config_file="only"` commands
  no longer crash on `AliasChoices` / `AliasPath` fields: templates write the
  alias (an `AliasPath` as its nested keys) and files may use any accepted
  spelling. Only an `AliasPath` through a list index still gets a clear
  decoration-time error.

#### Jobs and backends

- **A relative or `~` jobs root broke every launch** (`--jobs-dir ./jobs`,
  `TYPANTIC_WEB_JOBS_DIR=~/jobs`). A job runs with its own folder as the working
  directory, so its relative `--config` path resolved a second time from inside
  it and the job failed at once, unable to find its config; an unexpanded `~`
  even created a folder literally named `~`. The root is now made absolute when
  the store opens, keeping a symlinked path as spelled.
- **A status check that took a while could undo what happened meanwhile.**
  Refreshing a job stored the copy it had read before asking the backend, and a
  `sacct` query can take seconds. A job restarted in that window was overwritten
  with the old run's outcome, which left the new run running untracked; a
  cancelled job flipped to FAILED; a deleted job came back. A status is now
  stored only while the stored job is still the run that was asked about, and
  every change to a job (refresh, cancel, restart, delete) is made under that
  job's lock.
  - A cached status names its run, so an answer about the run before a restart
    is never reused for the new one.
  - Cancel asks afresh instead of trusting a two-second-old RUNNING for a job
    that has finished since, which recorded CANCELLED over its real outcome.
  - The status cache is synchronised; concurrent requests could raise
    `KeyError` from it.
- **A restart that failed could leave the job worse off than before:**
  - A restart the backend refused (a bad partition, say) destroyed the job's
    settings: the new ones were written before the backend looked at its
    options. Options are now checked first, and if the relaunch fails anyway
    the job's config, launch request and log are put back as they were.
  - A restarted scheduler job showed the previous run's log until it started
    running, which can be hours in the queue. The new run's log starts empty.
  - A restart wrote the new config to one path and launched with another, the
    one in the job's record: a job from a relative jobs root (above) could not
    be restarted. Restart now uses the store's paths throughout, and records
    them.
  - A job without its stored launch request (deleted, or lost) restarted
    without its backend options, silently. That is now logged.
- A job whose record could not be stored once it had started (a locked or full
  database) kept running with nothing to find, cancel or clean it up by. It is
  now stopped again and the error reported.
- A submission that timed out deleted the job's folder, although the scheduler
  may have queued the job anyway (`sbatch` can hang after the controller
  accepted it); the job then failed on start, with nowhere to write its log.
  The folder is kept, and the dashboard answers HTTP 504 saying the job may
  have been queued.
- **Cancelling a scheduler job whose `scancel` / `qdel` failed recorded it
  CANCELLED anyway**, while it kept running. The failure is now reported (HTTP
  502) and the job left as it is -- unless it finished in the meantime, which
  is then what it shows. Deleting a job still goes ahead, and logs that the job
  may still be running.
- **A Slurm or PBS job the scheduler had forgotten never finished.** Without
  Slurm accounting (`sacct` refuses), without PBS job history, or once the
  records were purged, a finished job stayed RUNNING or QUEUED forever. The
  batch script now leaves the command's exit code in the job folder
  (`.typantic-exit`, as a local job does) and exits with that code, and a
  status check reads it before it asks the scheduler. Slurm falls back to
  `squeue` when accounting knows nothing. A job the scheduler has forgotten
  that left no exit code (killed, timed out, lost with its node) is FAILED
  after two minutes -- about how long a shared filesystem can take to show the
  login node the file.
- Slurm's exit code lost its signal half: a job killed by SIGKILL (`0:9`) read
  as exit 0. It now reads as 137, the shell's 128 + signal. A PBS job that
  finished with no exit status on record read as DONE; the exit marker now
  decides, and without one it is FAILED. Torque's `exit_status` spelling is
  read too.
- **A job store shared by servers on several login nodes** (a home directory
  on NFS) had each server misread the others' local, ssh and container jobs: a
  pid means something only on the host that started it, so a server found
  another's running job "gone" and recorded it FAILED for good, and a cancel
  could signal an unrelated process with the same pid. Jobs now record their
  host (`JobRecord.host`, an additive field). Another host's job keeps its
  last status until its exit marker shows how it ended, and cancelling it is
  refused (HTTP 409, naming the host). Jobs recorded before 0.8.0 carry no
  host and behave as before.
- A job's finish time was when a server first noticed it had finished: a job
  that ended overnight with no server running showed the next morning. It is
  now when the job wrote its exit marker. The history page (`/api/history`)
  also showed stored rows as they were, so a finished job read as running
  there until the jobs list happened to refresh it; it now asks for the live
  status of every job still active. `PollResult` gains an optional
  `finished_at` for a backend that knows.
- Deleting a job whose folder held files its owner may not remove -- a
  container that ran as root leaves root-owned output -- reported success and
  left them on disk, unseen. The job is still deleted, and the dashboard now
  says which folder could not be removed completely (HTTP 409). Deleting a
  project deletes everything it can before it says so.
- A local job that finished in the instant between the two halves of a status
  check was recorded FAILED forever: its exit marker was read (not there yet),
  then its process looked for (gone by then). The marker is now read again
  before a job is called failed.
- A local job whose liveness probe was refused (`EPERM`) was taken to be still
  running, for good. The tracked pid is always typantic's own shell, so a
  refusal means the pid belongs to another user by now and the job is gone.
- A local job's exit marker is now `.typantic-exit` in its folder. The old name,
  `exit_code`, is one an app could plausibly write into its working directory
  itself. A job launched by an older typantic and still running across the
  upgrade writes the old name, which is still read.
- An ssh job's `directory: ~/work` was quoted whole, so the remote shell
  looked for a folder literally named `~`. A leading `~` now means the remote
  home.
- A scheduler tool (`sacct`, `qstat`) printing a byte that is not UTF-8 (a
  Latin-1 job name, say) made the whole jobs list answer HTTP 500. Scheduler
  tools now run the same way as `--schema`: no stdin, output decoded with
  replacement, and the process group killed on timeout.

#### The dashboard's server, gallery and forms

- **On Python 3.12 and 3.13 the path picker and the image gallery answered HTTP
  500** for a path under a directory the server cannot enter (a colleague's
  0700 home) or with a component longer than 255 bytes. `Path.is_file()` raises
  there, where 3.14 returns `False`, so the local 3.14 gate never saw it. Every
  path check in the dashboard now answers instead of raising, on every version.
- One bad `output_folder` in a job's config (`~results/x` meant as `~/results/x`,
  or a NUL byte) broke that job's whole gallery, permanently. It is now skipped
  and the job folder's images still show. An undecodable config file is treated
  the same way.
- One file name that is not valid UTF-8 (legal on Linux filesystems) made a
  whole picker listing, or a job's gallery, fail with HTTP 500. Such names are
  now skipped. Creating a folder rejects control characters and undecodable
  names, which would otherwise make a folder no listing could show.
- Opening a command's form in the dashboard answered HTTP 500 instead of
  explaining itself in two cases: the app printed a single byte that is not
  UTF-8 to stderr (a native library's warning, even with a valid schema on
  stdout), or its executable could not be run (a stale shebang after a venv
  moved). The `--schema` child also inherited the server's stdin, so an app
  that prompted hung until the 120 s timeout. Commands now run with no stdin
  and their output is decoded with replacement. A failure to run is reported,
  and a failing app's stderr is trimmed to its tail. A timeout kills the app's
  whole process group, not just the first process.
- `POST /api/commands/refresh` after upgrading an app could be undone by a
  schema fetch already in flight, which stored the old form and served it until
  the next refresh. Several tabs opening the same uncached command also each
  spawned the app. Concurrent first requests now share one fetch, and a fetch
  that straddles a refresh does not store its stale result.
- A form field literally named `prefixItems` was renamed to `items`, because the
  schema rewrite ran on property names and data keywords too. It now touches
  only positions that hold schemas.
- An untouched array inside a list of objects (a list of mounts, each with its
  own options) was submitted as `[]`, pinning the field instead of leaving the
  model's default. Arrays at the top level and in nested objects were already
  left out; arrays of objects are now cleaned the same way.
- 16-bit grayscale images (detector frames, 12-bit captures) got almost
  pure-white gallery thumbnails. Their samples were clipped to 8 bits rather
  than scaled the way a browser displays the full-size image.
- Gallery thumbnails were cached by path, mtime and width only. A renderer fix
  (like the one above) kept serving old tiles, and an image rewritten in place
  within one mtime tick kept its stale thumbnail. The cache key now includes a
  renderer version and the file size. Image URLs also carry the file's mtime, so
  a rewritten image (a `loss.png` updated while the job runs) no longer shows the
  browser's cached copy.
- The gallery listed an image twice when the command's `output_folder` contained
  the job folder, halving the effective limit. It listed all of the job
  folder's images before any from `output_folder`, so a busy job folder could
  hide newer outputs entirely. Images are now gathered from every folder, listed
  once each, and cut to the limit newest first.
- Rendering one thumbnail of a large image made up to five full-size copies
  of it (rotated, composited, converted) before shrinking it. It
  now shrinks straight after decoding. An image larger than Pillow's
  decompression-bomb limit (89.5 megapixels) is no longer decoded at all:
  Pillow only warns below twice that limit, and decoded it in full. A large
  JPEG, which decodes at a fraction of its size, still gets its thumbnail.
- A thumbnail cache that could not be written (a full disk, a read-only home)
  sent every tile the full-size original. The rendered thumbnail is now served
  from memory. A Pillow built without WebP support no longer answers HTTP 500.
- The gallery read each folder's whole listing before its entry cap applied,
  and walked depth first, so one deep subtree could use up the budget before a
  sibling folder was looked at. It now reads lazily and breadth first. The path
  picker likewise stops reading a folder after 200 000 entries and says the
  listing is cut, instead of reading millions of names to show the first page.
- **The log socket:**
  - Its first status check ran on the server's event loop, so opening a
    Slurm job's log (a `sacct` call away) stalled every other client until it
    answered. It now runs off the loop, like the tail's later checks.
  - A tail outlived its client. A quiet job sends nothing, and a closed socket
    was only noticed on a send, so the server kept checking the job's status
    (a `sacct` a second, for a Slurm job) for as long as it ran. The tail now
    stops when its client leaves.
  - A job restarted in place gets a fresh log, but a tail already open kept
    reading at its old offset and skipped the new run's first bytes, or all of
    them. A replaced or truncated log is now streamed from its start, after a
    `{"reset": true}` frame that tells the dashboard to clear what it shows.
- The `ssh -N -L` line the dashboard prints for an IPv6 bind (`--host ::1`)
  read `8000:::1:8000`, which ssh rejects; the address is now bracketed.
- `typantic web serve --log-level` took any word, printed the startup banner,
  then failed with a `KeyError` traceback for a level uvicorn does not know. It
  is now a choice, checked before anything starts (a usage error, exit 2).

#### The dashboard in the browser

- A page loaded while the server was restarting never learnt the backends
  (the launch form offered none) or the brand: `/api/meta` was asked once.
  It is now asked until it answers.
- The job log showed its text twice after the log socket reconnected (a
  server restart, a network blip): the server sends the whole log on every
  connection, and the page appended it to what it already showed. The log
  now starts over on each connection, and when the server says the log
  itself started over (a job restarted in place).
- Deleting the last job on the last page left the Jobs list on an empty page
  with the pagination hidden. It now steps back to the last page with jobs.
- A failed delete in the Jobs or Projects list did nothing visible. It now
  says why, as the job page already did, and error messages show the
  server's explanation rather than the JSON it arrived in.
- The live views asked the server again on a fixed clock, so a slow answer
  (a large output folder's image scan, a history refresh waiting on `sacct`)
  was overlapped by the next request, and the next. Each view now asks
  again only once the previous answer is in.
- **Copy log** threw an error on a dashboard opened over plain http by host
  name, where browsers offer no clipboard API; it falls back to the
  browser's copy command. **Download log** released the file's address
  before some browsers had begun the download.
- A server clock a little ahead of the browser's showed times like "-5s
  ago"; they read "just now".

### Security

- **Without a token, the dashboard answered any web page that could reach
  it.** A page on another site can re-resolve its own name to `127.0.0.1` (DNS
  rebinding) and then call a `--no-token` dashboard from your browser as that
  site, launching jobs as you; a development setup on a fixed port makes the
  port easy to guess. Without a token, HTTP requests and log sockets are now
  served only when addressed to a loopback name (`localhost`, `127.x.x.x`,
  `[::1]`) or to the host the server is bound to (`make_api(host=...)`,
  which `serve` passes); anything else gets HTTP 400. With a token nothing
  changes. **Migration:** a reverse proxy in front of a `--no-token` server
  must pass a loopback `Host` (nginx's default,
  `proxy_set_header Host $proxy_host`, does).
- **Breaking: the job store is private.** Each job folder holds the submitted
  config, which can carry a secret the form took as plain text, and the job's
  log. Under the usual 022 umask both were readable by every user of a shared
  login node. The store root and every job folder are now created 0700, and the
  files typantic writes there (config, launch request, log, submit script) 0600
  -- an older file is reset when it is rewritten. An existing store is left as
  it is, and the server warns at start with the `chmod 700` that fixes it.
  **Migration:** if colleagues read results straight out of your job folders,
  point the command's output folder somewhere shared instead.
- **Scheduler options could smuggle a command into the batch script.** Each
  option (partition, memory, an extra directive) becomes a line of the script,
  which runs as you on the cluster, and none was checked: a newline in one
  started a shell command of its own. Partition and memory must now be one
  word (no whitespace or `#`) and each extra directive one line. The form
  checks the same patterns before submitting.
- An ssh `user`, or a docker / podman / apptainer `image`, starting with `-`
  was read by the tool as an option (`-oProxyCommand=…`, `--privileged`) rather
  than as the value. Such values are now refused, as the ssh `host` already
  was.
- **Cancelling or deleting a local job could SIGTERM an unrelated process
  group.** Deleting a job whose stored status still said RUNNING -- its process
  long gone, say across a server restart -- signalled whatever process group its
  pid named by now. A pid is now signalled only while it still runs with the
  start time recorded at launch (where `/proc` tells), and still leads its own
  process group, as the job's shell does. Deleting a job (or a project) asks for
  its live status before it cancels anything.

## [0.7.1] - 2026-09-18

### Security

- `typantic web serve --no-token` is now **refused on a non-loopback host**,
  exiting 2 with an explanation. The flag has always been documented "localhost
  dev only", but nothing enforced it, so `--no-token --host 0.0.0.0` published an
  unauthenticated dashboard to the network. What that exposes is not just the
  path picker but the job launcher itself: anyone who could reach the port could
  run commands as the serving user. Bind a loopback address, or drop `--no-token`
  and use the token that is generated for you.
- The startup banner now states plainly that the dashboard is unauthenticated
  when it runs without a token, instead of silently omitting the token note.

### Changed

- Both GitHub Actions workflows declare `permissions: contents: read` at the
  workflow root, so every job runs with least privilege and any job added later
  inherits it rather than the repository default. The PyPI publish job keeps its
  own `id-token: write`.

## [0.7.0] - 2026-09-17

### Added

- `make_main(load_app, *, package_name, run_context=None)` builds the `main()` a
  package exposes as its console script. It answers `--version` from package
  metadata *before* calling `load_app()`, so an app that imports a heavy stack
  still responds instantly; hands shell-completion requests straight to Typer;
  logs the wall-clock duration of a real run (but not of `--help`, `--schema` or
  `--generate-config`, whose stdout stays machine-readable); and turns an
  uncaught exception into exit 1 with the traceback logged. `run_context` wraps
  the run in a caller-supplied context manager — logging setup that must be torn
  down even when the command raises — entered after the version and completion
  short-circuits so neither pays for it.

### Changed

- **Dependency floors raised to the versions actually resolved.** For
  `typantic[web]` this is a real minimum bump: `fastapi>=0.141.1` (was 0.138),
  `uvicorn>=0.53.0` (was 0.49), `websockets>=17.1` (was 16) and `pillow>=12.3.0`
  (was 11). Base typantic moves to `pydantic>=2.13.5` (was 2.10), `pyyaml>=6.0.3`
  and `typer>=0.27.2` (was 0.27). The supported Python range is **unchanged** —
  still 3.12 through 3.15.
- The README now documents `load_config_file`, `build_config_template` and
  `write_config_template`. All three have been exported since 0.2.0, but the
  Config files section only ever covered the `--config` / `--generate-config`
  flags, so three of the five public names had no documentation.

### Fixed

- The web form no longer rejects leaving an optional `X | None` scalar field
  blank. Collapsing a nullable union kept the field's `default: null` while
  narrowing its `type` to the non-null branch, so the emitted schema was
  self-contradictory (`type: number` with `default: null`) and RJSF's validator
  refused to submit until a value was entered. Nullable scalars are now emitted
  as `type: [<type>, "null"]` (rendered as the same single input) so the null
  default and an empty input validate; for non-scalar nullable branches
  (`$ref`/enum, array, object) the invalid null default is dropped so the model's
  own `None` default applies.

## [0.6.0] - 2026-07-21

### Added

- `typantic web serve --log-level` sets the uvicorn log level (critical, error,
  warning, info, debug, or trace); previously it was fixed at `info`.
- `POST /api/commands/refresh` re-discovers installed apps at runtime, so a
  newly `pip install`-ed command appears without restarting the server.
- The dashboard's `web/src/types.ts` is now generated from the Pydantic models
  by `scripts/gen_types.py` (`make gen-types`), and a CI check fails the build if
  it drifts. It previously mirrored the models by hand and had silently gone out
  of sync.

### Changed

- The web API responses that were untyped `dict`s are now Pydantic models
  (`/api/meta`, the backends list, the `/api/fs` directory listing, and job
  images), so their shape is validated and shows up in the OpenAPI schema. The
  emitted JSON is unchanged.
- The web dashboard now mirrors the `--title` brand into the browser tab title;
  previously the tab always read "typantic web" regardless of `--title`.
- `typantic web serve` now prints a copy-paste-ready `ssh -N -L …` tunnel line
  with the serving host's user and name filled in, instead of a `<this-host>`
  placeholder.

### Fixed

- A finished job's detail page no longer polls the server forever: the 2-second
  status poll and the 3-second output-image poll now stop once the job reaches a
  terminal state.
- The local/process backend no longer leaves a zombie when `poll` reads the
  exit-code marker in the narrow window before the wrapper shell has exited — the
  reap now retries briefly until the child is collected.
- A crashed local job no longer reads as `running` after a server restart when
  its pid has been recycled onto an unrelated process: the process start-time
  recorded at launch is compared on each poll (Linux; a no-op where `/proc` is
  absent, falling back to the previous liveness probe).
- The launcher's poll cache is now bounded (fixed size, least-recently-updated
  eviction), so a job that terminated without a later refresh can no longer leave
  its entry behind indefinitely.

### Dependencies

- Dashboard frontend majors: upgraded React JSON Schema Form (`@rjsf/core`,
  `@rjsf/utils`, `@rjsf/validator-ajv8`) from 5 to 6, TypeScript from 6 to 7,
  and `lucide-react` to 1.25. RJSF v6 renames the custom-template `idSchema`
  prop to `fieldPathId` and prefixes its generated marker classes
  (`form-group` → `rjsf-field`, `array-item` → `rjsf-array-item`); the affected
  template and the dashboard CSS that targeted those classes were migrated. The
  Python API is unchanged.
- Updated the locked `websockets` (part of the `[web]` extra's stack) from 16.1
  to 16.1.1. The declared floor (`websockets>=16`) is unchanged.
- CI only, no effect on the published package: bumped `actions/checkout` from
  7.0.0 to 7.0.1 and `pypa/gh-action-pypi-publish` from 1.14.0 to 1.14.1.

## [0.5.1] - 2026-07-17

### Added

- `set`, `frozenset` and variadic `tuple[X, ...]` fields are now supported: they
  map to a repeatable flag and Pydantic coerces the collected values back to the
  declared type. Previously any such field raised `RuntimeError: Type not yet
  supported` when the command ran — including the `tags: set[str]` field in the
  README's own config-file example.
- `ProcessBackend`, `SchedulerBackend`, `SchedulerError` and `SchedulerParams`
  are re-exported from `typantic.web`. They are the documented subclassing
  points for a custom backend, but only the concrete backends were exported.

### Fixed

- **Aliased fields no longer discard the value you pass.** Pydantic populates by
  alias, not by field name, so `Field(alias=...)` / `validation_alias` /
  `alias_generator` (e.g. `to_camel`) silently dropped the CLI value and used the
  default instead — `--threshold 0.9` exited 0 with `threshold` still `0.5`. A
  *required* aliased field was worse: the flag was advertised, passing it still
  failed as missing, and the command could not be run at all. The flag still
  follows the field name; the value is now submitted under the alias. This also
  applies to `--generate-config`, which wrote a template that `--config` could
  not load back. An `AliasChoices`/`AliasPath` validation alias cannot map onto
  one flag and is now reported at decoration time instead of failing silently.
- **A nested model's field default is no longer thrown away.** With
  `db: Database = Database(host="prod")`, the CLI substituted `Database`'s own
  field defaults — submitting (and advertising in `--help`) `host="localhost"`.
  The outer default now seeds the flattened options at every depth.
- `SecretBytes` fields and optional secrets (`SecretStr | None`) no longer crash
  the app at import with `RuntimeError: Type not yet supported`. `SecretBytes` is
  a documented feature that could never have worked; the optional form failed
  because the secret check did not look inside a `T | None` union.
- A `default_factory` that takes the validated data (Pydantic 2.10+) no longer
  raises `TypeError` on every invocation. Click calls a default with no
  arguments, so such a factory is now left for Pydantic to run.
- `cli_short`/`cli_name` on a boolean no longer deletes its `--no-x` switch,
  which left a field defaulting to `True` impossible to turn off.
- Two fields declaring the same flag through `cli_name`/`cli_short` are now
  reported at decoration time. Click keeps only the last, so the other field
  silently stopped being settable.
- Integer `ge`/`le` bounds keep their precision. Above 2**53 a float cannot hold
  the bound exactly, and rounding it could reject the only valid value.
- `--config` with a missing or malformed file now reports a parameter error
  instead of printing a raw `FileNotFoundError`/`ValueError` traceback.
- `--generate-config` on a self-referential model no longer recurses until the
  stack runs out.
- Model annotations are read as Pydantic resolved them, so a model defined in a
  local scope under `from __future__ import annotations` no longer raises
  `NameError` for a class Pydantic itself handles.

#### `typantic[web]`

- **The live log no longer stalls the whole dashboard.** The log-tail WebSocket
  was the only async path in the server and did its work inline — including a
  scheduler poll that shells out to `sacct`/`qstat` — freezing every other
  request for every user while it ran. It now runs off the event loop.
- **A large job log no longer loads whole into memory.** The tail read to EOF and
  sent one frame, so a 200 MB training log cost ~400 MB of RSS on the server (and
  the same again through the browser). It now streams in bounded chunks, with a
  decoder that no longer corrupts a UTF-8 character split across a chunk.
- **A failed launch no longer leaves a job running untracked.** The process was
  spawned before the record was saved, so an unknown `project_id` (a foreign key)
  failed the insert *after* the job had started — leaving a live process with no
  row, no job dir to find it by, and a 500 for the caller. Everything that can be
  rejected is now rejected first, and a backend that fails mid-launch no longer
  leaves an orphaned job folder.
- **A broken scheduler is no longer reported as a queued job.** `poll` ignored the
  query's exit status, so a dead cluster (or a missing `sacct`) read as "not in
  the queue" and the job sat QUEUED forever; a missing binary or a timeout raised
  straight out of the jobs list as a 500. Slurm also reported `exit_code=0` for a
  *running* job, which the dashboard rendered as "exit 0".
- Cancelling a job that has just finished keeps its real outcome instead of
  recording it CANCELLED forever, and a job cancelled outside the dashboard now
  gets a finish time.
- A non-ASCII `?token=` returns 401 rather than 500 (`compare_digest` rejects
  non-ASCII `str` outright).
- `/api/fs` and `/api/fs/mkdir` return a listing / 400 for a `~unknownuser` path
  instead of 500 — the fallback the endpoint already documented.
- Job search treats `_` and `%` literally. They are `LIKE` wildcards, so a search
  for `job_1` also matched `job11`, and `%` matched everything.
- `query_jobs` honours `offset` when no `limit` is given (it was silently ignored).
- The PBS backend runs the job in its job folder, as the Slurm backend and the
  gallery docs already assumed; PBS starts in `$HOME`, so relative output landed
  there and the gallery found nothing.
- Launched jobs get `stdin=/dev/null` rather than inheriting the server's stdin.
- `add_endpoint` awaits an `async def` handler (it returned the un-awaited
  coroutine, which FastAPI could not serialise), and its `name` argument is no
  longer ignored when `path` is given.
- Invalid `backend_options` on a restart return 422 rather than 500, and a
  rejected restart no longer overwrites the job's stored settings first.
- Two apps registering the same `app/command` key are no longer both listed while
  every lookup resolved to one of them.
- Transparent PNGs thumbnail onto white instead of black, and EXIF orientation is
  applied — the grid disagreed with the full-size image it links to.
- The dashboard URL percent-encodes an explicit `--token` and brackets an IPv6
  host; `--host ::1` also binds correctly now.
- The dashboard reconnects its log stream, shows an error when a job action
  fails, and no longer lets a slow response overwrite a newer command's form or
  directory listing. The connection indicator can go red again once green.
- A long log path no longer makes the job detail page scroll sideways. The path
  in the log toolbar is a flex item, whose `min-width` defaults to its content
  width, so the truncation never engaged and the row stretched the page past the
  viewport (cutting off the last column of the output-image grid). The path now
  shrinks and ellipsises, with the full path still on hover. Only reachable with
  a jobs dir deep enough to overflow, which is why the default `~/.typantic/jobs`
  never showed it.
- Creating a project from the **Projects** tab now surfaces an error when it
  fails. The Projects and Launch screens carried drifting copies of the same
  new-project input, and the Projects copy swallowed the rejection, so a failed
  create silently did nothing. Both screens now share one input that reports the
  error inline.

### Changed

- The `LICENSE` file now ships in the wheel and sdist. Only the `License-Expression`
  metadata was included, while MIT asks that the notice travel with the code.
- `LaunchPreview.script` is always a string. It was typed as optional, but every
  backend renders one, so the null case (and the UI's guard for it) never existed.
- The coverage config no longer excludes `if TYPE_CHECKING:`, `raise
  NotImplementedError` or `@abstractmethod`. The first two matched nothing, and
  the third was redundant — dropping it counts 12 more statements in
  `scheduler.py`, so the 100% gate is now strictly stronger.
- `make check` lints the whole tree, matching CI. It linted only `src`/`tests`,
  so an `examples/` violation passed locally and failed in CI.
- The **Projects** tab no longer refetches the project list on its own 3-second
  timer. The app already polls it for the whole session, so the tab was issuing a
  redundant second request; it now refreshes eagerly only after a create or
  delete, where immediacy matters.
- Internal reorganization, no behavior or public-API change: the directory-picker
  filesystem logic moved out of the HTTP layer into its own
  `typantic.web.filesystem` module (mirroring `gallery`); config-file key
  validation moved next to the loader in `typantic._config_file`; the dashboard's
  log-socket frame parsing moved into its API client; and the shared new-project
  input became one component. Pure code-location changes.

### Removed

- `Launcher.refresh_all`, `Launcher.backend_keys` and `command_catalog`. Each was
  a vestigial earlier version of something already in use (`query`/`get`,
  `backends_meta`, and the dashboard's own grouping), called by nothing but its
  own test. `refresh_all` also polled every job ever launched, which the paged
  query exists to avoid.

## [0.5.0] - 2026-07-16

### Added

- **Optional `[web]` extra — a generic job launcher, dashboard, and web-form
  bridge** (`pip install 'typantic[web]'`), under `typantic.web` plus a
  `typantic web serve` command. The base `import typantic` never imports FastAPI.
  - `add_endpoint(app, Model, handler)` — the FastAPI mirror of `add_command`: a
    POST endpoint that validates the body into the model and calls the handler
    (422 on invalid input), plus a `GET {path}/schema` route with the form-ready
    JSON Schema.
  - A **per-user launcher + dashboard** that discovers commands via the
    `typantic.web_commands` entry-point group, renders a form from each command's
    `--schema`, launches `<app> <cmd> --config` as a tracked job, tails its log
    over a WebSocket, and shows a job's output images as thumbnails. It shells
    out (never imports app code), so heavy app dependencies stay out of the web
    process.
  - **Pluggable backends** via the `typantic.web_backends` entry-point group:
    `local`, `ssh`, `slurm`, `pbs`, `docker`, `podman`, and `apptainer` ship
    built in; a third-party backend is a pure registry addition.
  - **SQLite-backed history with projects** (stdlib only): file a job under a
    project; browse history grouped by project plus ungrouped singles; and
    **search, filter** (status / app / backend / project), **sort, and paginate**
    the jobs list. Deleting a project also deletes its jobs — their logs,
    configs, and output — cancelling any still running.
  - Runs as the invoking Unix user on a free ephemeral port behind a random
    token (the Jupyter pattern); the brand is configurable with `--title`.
- `--schema` flag on any `config_file`-enabled command prints the settings
  model's JSON Schema (`model_json_schema()`) to stdout and exits. This lets a
  web front-end build a form from the model by subprocessing the CLI, without
  importing the model (keeping heavy app dependencies out of the web process).
- `config_file="only"` on `pydantic_to_typer` / `add_command` registers a
  **file-only** command — only `--config` / `--generate-config`, no per-field
  flags — for settings models that cannot map onto flat flags (nested-model
  lists, `scalar | (min, max)` ranges).
- `add_command(..., help=...)` to set the command's help text explicitly
  (otherwise the handler's docstring is used).
- Test suite now runs under **branch coverage** — `pytest-cov` added as a dev
  dependency and `[tool.coverage]` configured (`branch = true` plus a shared
  `exclude_lines` set). Development-only; the published package is unaffected.
- A runnable `typantic[web]` example app (`examples/typantic_demo`) whose two
  settings models become both a Typer CLI and a web form. Repo-only (not shipped
  in the wheel).

### Changed

- An unknown key in a `--config` file is now rejected instead of silently
  dropped. Pydantic's default `extra="ignore"` meant a typo such as `wrokers: 8`
  was discarded and the field left at its default — an invisible mistake that
  could waste a long run. The file's keys are now validated against the model up
  front (recursing into nested models) and any unknown ones raise a clear error.
  Computed-field names stay allowed, so a written-back config (which serialises
  them) still round-trips; command-line flags are unaffected.
- `--help` no longer freezes a `default_factory` sample. A factory-defaulted
  option previously showed a single evaluation captured at decoration time (e.g.
  `[default: (/…/run_<frozen-timestamp>)]`), which misled for time/identity
  factories since each invocation recomputes a different value. It now shows
  `[default: (computed at runtime)]`. The runtime default is unchanged (the
  factory is still re-evaluated on every invocation). This also removes an
  edge-case crash where a validated-data `default_factory` was called with no
  arguments to build the sample.
- Generated templates no longer freeze `default_factory` values. A
  factory-defaulted field now renders as a `<DEFAULT: computed at runtime>`
  sentinel that `load_config_file` strips, so a host/time-sensitive default (a
  timestamped output folder, a CPU count) is recomputed fresh on load instead of
  replaying a stale value baked in on the generating host. Static defaults are
  unchanged.
- Raised minimum dependency versions to track what we test against: `typer`
  ≥ 0.27 (runtime) and, for development/build only, `ruff` ≥ 0.15.22,
  `mypy` ≥ 2.3.0, and `uv_build` ≥ 0.11.29.

### Fixed

- A flattened-name collision (a nested field such as `db.host` flattening to
  `db_host` while a sibling field is literally named `db_host`) now raises a clear
  typantic error naming both fields and the resulting flag, instead of an opaque
  `inspect.Signature` "duplicate parameter" `ValueError` at decoration time.
- Numeric `ge` / `le` bounds now map onto Typer's `min` / `max` (range in
  `--help`, rejection of out-of-range input) for optional numeric fields too
  (`int | None` / `float | None`). Previously the optional wrapper left the base
  type as a union, so the bounds were silently dropped at the CLI layer (Pydantic
  still enforced them on the parsed value).
- Generated templates now render a required list of non-model values (e.g.
  `list[Path]` / `list[str]`) as a single-element example list
  (`['<REQUIRED: ...>']`) instead of a bare scalar placeholder, so editing the
  template in the shape shown reloads as a valid list instead of raising
  `ValidationError: Input should be a valid list`.
- Passing both `--config` and `--generate-config` now errors (mutually
  exclusive) instead of silently generating the template and skipping the run.
  Applies to both `config_file=True` and `config_file="only"`.

## [0.4.1] - 2026-06-23

### Changed

- Packaging metadata only (no code changes from 0.4.0): marked **Beta** (was
  Alpha), expanded the PyPI classifiers (`Environment :: Console`,
  `Framework :: Pydantic` / `:: 2`, `Topic` and `Operating System` entries) and
  keywords, and clarified the README intro.

## [0.4.0] - 2026-06-22

### Added

- Opt-in config-file support via `config_file=True` on `pydantic_to_typer` /
  `add_command`. It injects two options: `--generate-config PATH` writes an
  editable default template (required fields become `<REQUIRED: ...>`
  placeholders; nested models and lists of models are expanded) and exits without
  running; `--config PATH` loads settings from a YAML/JSON file as the base, with
  any explicitly-passed flags overriding it. To let `--config` supply them,
  required fields are relaxed to optional at the Typer layer and re-validated by
  Pydantic after the merge.
- Public helpers `build_config_template`, `write_config_template`, and
  `load_config_file` for templating and reading settings files directly. The
  template serialiser uses Pydantic's JSON serialisation, so nested models, sets,
  datetimes, paths and enums round-trip, and `default_factory` callables that take
  the validated-data dict are handled.
- Python 3.15 added to the supported versions and the CI test matrix.

### Changed

- `add_command` is now generic over the model type, so the `handler` callback is
  typed against the concrete model class instead of the base `BaseModel`. Type
  checkers now infer the precise model type passed to the handler.
- Minimum Pydantic bumped to `>=2.10` (for `default_factory` validated-data
  introspection); added a `PyYAML>=6.0` dependency for config-file I/O.

## [0.3.0] - 2026-06-15

### Added

- Nested `BaseModel` fields are now flattened into prefixed CLI parameters
  (e.g. a `db: Database` field with a `host` field becomes `--db-host`). Values
  are re-nested before the model is constructed, so nested validators and
  defaults still apply.
- `SecretStr` / `SecretBytes` fields map to hidden input, with a secure prompt
  when the field is required.
- Numeric constraints `ge` / `le` map onto Typer's `min` / `max`, so bounds are
  validated by Typer and shown in `--help` (exclusive `gt` / `lt` are left to
  Pydantic).
- Per-field CLI hints via `Field(json_schema_extra=...)`: `cli_short` (add a
  short flag), `cli_name` (override the long flag), and `cli_envvar` (read the
  value from an environment variable).
- `add_command(app, model, handler, ...)` helper to register a model-driven
  command without decorating a stub function.

- `Literal[...]` fields are now documented and tested as CLI choices (this
  already worked via Typer; it is now a guaranteed, covered feature).

### Changed

- `Field(default_factory=...)` is now passed through to Click as a callable
  default, so it is re-evaluated on every invocation instead of once at
  decoration time. This fixes time- and identity-sensitive factories (e.g.
  `datetime.now`, `uuid4`); a sample value is still shown in `--help`.

### Fixed

- Validators that raise `ValueError` / `AssertionError` surface as Typer
  parameter errors; other exception types propagate unchanged (documented).
- The test suite is now clean under both `mypy --strict` and `pyright`
  (narrowed parameter metadata and validated-model attribute access).

## [0.2.1] - 2026-06-11

### Fixed

- Options with a `None` default now render `[default: (None)]` in `--help`
  instead of omitting the default entirely (Click skips `None` defaults), so
  optional options are visibly optional.

## [0.2.0] - 2026-06-11

### Added

- `subpanels` option for `pydantic_to_typer` (off by default): groups CLI
  options into Rich help panels. Each option is placed in the panel named by
  the `cli_panel` class attribute of the class that defines its field, so
  models composed from mixins get organised `--help` output. Fields whose
  defining class declares no `cli_panel` stay in the default options group;
  arguments are never panelled.

## [0.1.1] - 2026-06-09

### Changed

- Bumped minimum `typer` requirement to `>=0.26` (upgraded from 0.25.1 to 0.26.7).
- Bumped dev dependency `ruff` to `>=0.15.16`.

## [0.1.0] - 2026-05-19

### Added

- Initial release.
- `pydantic_to_typer` decorator that auto-generates a Typer CLI interface
  from a Pydantic model's fields, descriptions, defaults, and validators.