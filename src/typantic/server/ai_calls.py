"""The answers of the tools an AI program calls, each over the server's operations.

``Calls`` answers a tool's call under the caller's name: the caller is known
first, the tool next, then its arguments, before anything is read, written or
claimed; each tool's handler then calls the operations the page's routes call,
and answers what the AI reads. A refusal is the operation's own, with its
status, wherever one exists. Only the server imports this module.
"""

import copy
import json
import typing
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Final, TypedDict
from urllib.parse import quote, urlencode

from pydantic import BaseModel, JsonValue

from ..description import Description, Key, Node, Setting, at_path
from ..pages import summary
from . import free
from .ai_tools import (
    ENTRIES,
    LOG_LINES,
    TEXT,
    CheckSettings,
    DescribeCommand,
    LaunchJob,
    ListFiles,
    ListJobFiles,
    ListJobs,
    LocationStatus,
    MakeFolder,
    ReadFile,
    ReadJobFile,
    ReadJobLog,
    RenameJob,
    RunJobAgain,
    StopJob,
    Unfit,
    named,
    read_arguments,
)
from .answers import Entry, Summary
from .closed import Rule, refusal
from .files import Shut, files_with_top, listed, new_folder, read_path, read_text
from .jobs import Answer, Jobs, Launch, Restart
from .states import FINAL, TIME
from .store import Location, Store, read_json
from .store import Ssh as SshSettings
from .tools import Notice, Problem, Refusal, Row, Tool, Tools, checked, command_of
from .usual import filled, usual_values

NAMING: Final = "command: give a tool's name, then its command's words (imgtool resize)"
"""Why a command that names no tool is refused."""

DEFAULTED: Final = " Default: {}."
"""What a setting's description gains in place of its schema's default."""

PERSON: Final = "the person"
"""Who launched a job the person launched, as a job's row says it."""

TAIL_LINES: Final = 20
"""How many of a failed job's last lines of log ``get_job`` answers."""

TAIL_MOST: Final = 2_000
"""The most characters of a failed job's log ``get_job`` answers."""

BOTH: Final = "read_job_log takes lines or after, not both"
"""Why a read of a log that names both where it starts and how much is refused."""

VALUE: Final = "value"
"""The one key of the settings of a command whose settings are one value."""

ONE_VALUE: Final = '{}\'s settings are one value: give it as {{"value": …}}'
"""Why the settings of such a command, given otherwise, are refused."""

ONE_VALUE_WHOLE: Final = (
    '{}\'s settings are one value: give it whole as {{"value": …}}, and leave_out '
    "nothing"
)
"""Why a run again of such a command that leaves settings out is refused."""

TEXTS: Final = frozenset({"read_job_log", "read_job_file", "read_file"})
"""The tools whose answer's text is its data without its text, then the text."""

WAITED: Final = "get_job"
"""The tool whose call may wait, which the application answers itself."""

type Handler = Callable[[BaseModel, str], JsonValue]
"""A tool's handler: its arguments and who calls, its answer's data."""


class Told(TypedDict):
    """A problem of settings, as a call's answer tells it.

    ``setting`` is where, as a dotted path, the empty text for a command whose
    settings are one value; ``usual_value`` says its first key was filled from
    a project's usual value.
    """

    setting: str
    message: str
    usual_value: bool


class SettingsRefused(Refusal):
    """A refusal whose problems are told as a call's answer tells them.

    Its ``text`` is its sentence, then a line per problem:
    ``  width: <message>``, or ``  width (usual value of holiday): <message>``
    where the value was filled from the project's usual value.
    """

    def __init__(self, refusal: Refusal, told: list[Told], project: str) -> None:
        """Take a refusal's status and message, with its problems as told."""
        super().__init__(refusal.status, refusal.message)
        self.told = told
        lines = [refusal.message]
        for problem in told:
            where = problem["setting"]
            if problem["usual_value"]:
                where = f"{where} (usual value of {project})"
            lines.append(
                f"  {where}: {problem['message']}"
                if where
                else f"  {problem['message']}"
            )
        self.text = "\n".join(lines)


class Calls:
    """The handlers of the tools an AI program calls, over one start's parts.

    ``port`` is this start's port, on which the page's addresses lie.
    """

    def __init__(self, tools: Tools, store: Store, jobs: Jobs, *, port: int) -> None:
        """Take the tools, the store, the jobs and the page's port."""
        self.tools = tools
        self.store = store
        self.jobs = jobs
        self.port = port
        self.handlers: dict[str, Handler] = {
            "list_commands": self.list_commands,
            "describe_command": self.describe_command,
            "check_settings": self.check_settings,
            "launch_job": self.launch_job,
            "run_job_again": self.run_job_again,
            "list_jobs": self.list_jobs,
            "read_job_log": self.read_job_log,
            "stop_job": self.stop_job,
            "rename_job": self.rename_job,
            "list_job_files": self.list_job_files,
            "read_job_file": self.read_job_file,
            "list_files": self.list_files,
            "read_file": self.read_file,
            "make_folder": self.make_folder,
            "list_projects": self.list_projects,
            "location_status": self.location_status,
        }
        self.waited = frozenset({WAITED})
        self.looks = free.Looks(jobs.clock)

    def prepared(
        self, tool: str, arguments: dict[str, JsonValue], by: str
    ) -> tuple[str, BaseModel]:
        """A call's tool and arguments, once the caller and both are known.

        Raises:
            Refusal: The caller is no AI program the server knows (403), no tool
                is named so (404), or its arguments are refused (400).
        """
        self.jobs.known(by)
        definition = named(tool)
        if definition is None or (
            tool not in self.handlers and tool not in self.waited
        ):
            raise Refusal(404, f"there is no tool named {tool!r}")
        try:
            return tool, read_arguments(definition, arguments)
        except Unfit as unfit:
            raise Refusal(400, str(unfit)) from None

    def call(self, tool: str, arguments: dict[str, JsonValue], by: str) -> JsonValue:
        """Answer a call of a tool under the caller's name; its answer's data.

        Raises:
            Refusal: Why the call is refused.
        """
        named_tool, read = self.prepared(tool, arguments, by)
        return self.handlers[named_tool](read, by)

    def list_commands(self, _arguments: BaseModel, _by: str) -> JsonValue:
        """The commands, those that cannot be used with why, and tools not described.

        A command marked hidden is left out; given by its name, it is described
        and launched all the same.
        """
        commands: list[JsonValue] = []
        broken: list[JsonValue] = []
        for tool in self.tools.read():
            if tool.error is not None:
                broken.append({"tool": tool.name, "reason": tool.error})
                continue
            commands.extend(
                _listed(tool, row)
                for row in tool.commands
                if "hidden" not in row["marks"]
            )
        return {
            "commands": commands,
            "tools_not_described": list(_once(broken)),
        }

    def describe_command(self, arguments: BaseModel, _by: str) -> JsonValue:
        """A command whole, with a project's usual values for it."""
        asked = typing.cast("DescribeCommand", arguments)
        tool, row = self.command(asked.command)
        description = _description(row)
        project = self.store.served(asked.project)
        label = _label(tool.name, row)
        usual = usual_values(description, project.defaults.get(label, {}))
        variables = "file_only" not in row["marks"]
        settings = description["settings"]
        return {
            "command": label,
            "tool_version": tool.version,
            "what_it_does": row["help"],
            "destructive": "destructive" in row["marks"],
            "runs_until_stopped": "service" in row["marks"],
            "settings_are_one_value": description["root"],
            "settings": _defaulted(description["schema"]),
            "required": [
                first
                for setting in settings.values()
                if setting["required"] and isinstance(first := _first(setting), str)
            ],
            "rules": list(_rules(settings, "")),
            "secrets": list(_secrets(settings, "", variables=variables)),
            "cannot_be_set": list(_unsettable(settings, "")),
            "project": asked.project,
            "usual_values": usual,
        }

    def check_settings(self, arguments: BaseModel, _by: str) -> JsonValue:
        """Whether settings would run, a project's usual values filled in.

        Raises:
            Refusal: The command, the project, the settings' shape or a secret
                is refused, or the tool does not answer.
        """
        asked = typing.cast("CheckSettings", arguments)
        tool, row = self.command(asked.command)
        project = self.store.served(asked.project)
        label = _label(tool.name, row)
        description = _description(row)
        given, keys = filled(
            description,
            project.defaults.get(label, {}),
            _taken(label, description, asked.settings),
        )
        answer = checked([tool], tool.name, row["words"], given)
        head: dict[str, JsonValue] = {
            "command": label,
            "project": asked.project,
            "settings": given,
            "from_usual_values": list(keys),
        }
        if answer["ok"]:
            return {**head, "ok": True, "notices": _notices(answer["notices"])}
        told = _told(answer["problems"], keys, root=description["root"])
        return {**head, "ok": False, "problems": typing.cast("JsonValue", told)}

    def launch_job(self, arguments: BaseModel, by: str) -> JsonValue:
        """Launch a job, a project's usual values filled in; or the one its key made.

        Raises:
            Refusal: Why the launch is refused; the tool's refusal with its
                problems told (``SettingsRefused``).
        """
        asked = typing.cast("LaunchJob", arguments)
        project = self.store.served(asked.project)
        location = asked.location
        if location is None:
            location = next(iter(project.locations))
        tool, row = self.command(asked.command)
        label = _label(tool.name, row)
        description = _description(row)
        given, keys = filled(
            description,
            project.defaults.get(label, {}),
            _taken(label, description, asked.settings),
        )
        request = Launch(
            key=asked.key,
            project=asked.project,
            location=location,
            location_changes=asked.location_changes,
            app=tool.name,
            words=row["words"],
            version=tool.version,
            given=given,
            name=asked.name,
            overwrite=asked.overwrite,
        )
        try:
            answer = self.jobs.launch(request, by=by)
        except Refusal as refusal:
            if refusal.problems is None:
                raise
            told = _told(refusal.problems, keys, root=description["root"])
            raise SettingsRefused(refusal, told, asked.project) from None
        job = answer.job
        said = f"launched job {job['id']}; follow it with get_job"
        if answer.existing:
            said = (
                f"the key {asked.key} launched job {job['id']} at {job['launched']}; "
                "nothing new was started"
            )
        return self.launched(said, answer, given, keys, asked.location_changes)

    def run_job_again(self, arguments: BaseModel, by: str) -> JsonValue:
        """Run a job that has ended again, settings changed; or answer its key's run.

        The settings given are laid over the job's by their first keys, and
        those named in ``leave_out`` are not handed on; without either, the
        job runs with the settings it has.

        Raises:
            Refusal: Why the run again is refused; the tool's refusal with its
                problems told (``SettingsRefused``), which names the settings
                the job was given that the tool no longer has.
        """
        asked = typing.cast("RunJobAgain", arguments)
        page = self.jobs.job(asked.job_id)
        record = page["record"]
        tool, row = self.command(" ".join((record.app, *record.words)))
        label = _label(tool.name, row)
        description = _description(row)
        kept = page["settings"]
        fields: dict[str, JsonValue] = {
            "key": asked.key,
            "version": tool.version,
            "location_changes": asked.location_changes,
            "overwrite": asked.overwrite,
        }
        if asked.settings or asked.leave_out:
            fields["given"] = _laid_over(
                label, description, self.store.jobs / asked.job_id, asked
            )
        given = fields.get("given", kept)
        try:
            answer = self.jobs.restart(
                asked.job_id, Restart.model_validate(fields), by=by
            )
        except Refusal as refusal:
            problems = refusal.problems
            if problems is None:
                raise
            gone = [
                key
                for problem in problems
                if problem["kind"] == "unknown_key"
                and len(problem["path"]) == 1
                and isinstance(key := problem["path"][0], str)
                and isinstance(kept, dict)
                and key in kept
                and key not in asked.settings
            ]
            if gone:
                refusal = Refusal(
                    refusal.status,
                    f"{refusal.message}; {_no_longer(asked.job_id, tool.name, gone)}",
                    problems=problems,
                )
            told = _told(problems, [], root=description["root"])
            raise SettingsRefused(refusal, told, record.project) from None
        job = answer.job
        said = f"ran job {job['id']} again as run {job['run']}; follow it with get_job"
        if answer.existing:
            said = (
                f"the key {asked.key} ran job {job['id']} again at "
                f"{job['launched']}; nothing new was started"
            )
        return self.launched(said, answer, given, [], asked.location_changes)

    def launched(
        self,
        said: str,
        answer: Answer,
        given: JsonValue,
        keys: Sequence[str],
        changes: Mapping[str, JsonValue],
    ) -> JsonValue:
        """The answer of a launch or a run again: what happened, and the job.

        Its location is named with the values its record holds of those the
        changes named.
        """
        job = answer.job
        held = self.jobs.location(job["id"])
        return {
            "said": said,
            "existing": answer.existing,
            "job": _row(job),
            "location": {
                "location": job["location"],
                "changed": {key: held.get(key) for key in changes},
            },
            "settings": given,
            "from_usual_values": list(keys),
            "notices": _notices(answer.notices),
            "page": self.page(job["id"]),
        }

    def list_jobs(self, arguments: BaseModel, _by: str) -> JsonValue:
        """The jobs, newest first, those that match; and how many more match."""
        asked = typing.cast("ListJobs", arguments)
        command = None if asked.command is None else asked.command.split(" ")
        rows = [
            _row(summary)
            for summary in self.jobs.summaries(asked.project)
            if (command is None or [summary["app"], *summary["words"]] == command)
            and (asked.state is None or summary["state"] == asked.state)
            and (
                asked.launched_by is None or _launched_by(summary) == asked.launched_by
            )
            and (asked.before is None or summary["id"] < asked.before)
        ]
        return {"jobs": rows[: asked.limit], "more": max(0, len(rows) - asked.limit)}

    def job(self, job_id: str) -> tuple[Summary, JsonValue]:
        """A job's summary, and the job as ``get_job`` answers it.

        Raises:
            Refusal: No job is named so (404).
        """
        page = self.jobs.job(job_id)
        summary = page["job"]
        tail = None
        if summary["state"] == "failed":
            tail = self.jobs.tail(job_id, TAIL_LINES, TAIL_MOST)["text"]
        row = typing.cast("dict[str, JsonValue]", _row(summary))
        folders: list[JsonValue] = [
            {"folder": place["place"], "path": place["path"]}
            for place in page["places"]
        ]
        return summary, {
            **row,
            "run": summary["run"],
            "stop_asked": summary["stop_asked"],
            "settings": page["settings"],
            "result": page["result"],
            "log_tail": tail,
            "folders": folders,
            "page": self.page(job_id),
        }

    def stop_job(self, arguments: BaseModel, by: str) -> JsonValue:
        """Stop a job the caller launched; whether a stop was asked before, and sent.

        Raises:
            Refusal: The job is not the caller's, or has ended.
        """
        asked = typing.cast("StopJob", arguments)
        stopped = self.jobs.stop(asked.job_id, by=by)
        return {
            "job": _row(stopped.job),
            "asked": "before" if stopped.before else "now",
            "sent": stopped.sent,
        }

    def rename_job(self, arguments: BaseModel, by: str) -> JsonValue:
        """Give any job another name, or none; the job's row.

        Raises:
            Refusal: No job is named so, or it is being deleted.
        """
        asked = typing.cast("RenameJob", arguments)
        return _row(self.jobs.rename(asked.job_id, asked.name, by=by))

    def read_job_log(self, arguments: BaseModel, _by: str) -> JsonValue:
        """A piece of a job's log: its last lines, or what was written after a byte.

        Raises:
            Refusal: Both ``lines`` and ``after`` are given (400), or no job is
                named so (404).
        """
        asked = typing.cast("ReadJobLog", arguments)
        if asked.lines is not None and asked.after is not None:
            raise Refusal(400, BOTH)
        if asked.after is None:
            lines = LOG_LINES if asked.lines is None else asked.lines
            piece = self.jobs.tail(asked.job_id, lines, TEXT)
        else:
            piece = self.jobs.log(asked.job_id, asked.after, most=TEXT)
        return {
            "job_id": asked.job_id,
            "run": piece["run"],
            "start": piece["from"],
            "end": piece["offset"],
            "size": piece["size"],
            "cut_before": piece["from"] > 0,
            "text": piece["text"],
        }

    def list_job_files(self, arguments: BaseModel, _by: str) -> JsonValue:
        """What a job's folder or one of its output folders holds at a path.

        Raises:
            Refusal: Why the listing is refused, as the page's is.
        """
        asked = typing.cast("ListJobFiles", arguments)
        query = {"job": asked.job_id, "place": asked.folder, "path": asked.path}
        listing, top = files_with_top(
            query, self.jobs, rule=self.job_rule(asked.job_id)
        )
        entries, following = _paged(listing["entries"], asked.offset)
        return {
            "job_id": asked.job_id,
            "folder": asked.folder,
            "path": listing["path"],
            "full_path": str(PurePosixPath(top, listing["path"])),
            "total": listing["total"],
            "offset": asked.offset,
            "next_offset": following,
            "cut": listing["cut"],
            "entries": entries,
        }

    def read_job_file(self, arguments: BaseModel, _by: str) -> JsonValue:
        """A text file of a job's place, from a byte; or its kind, size and address.

        Raises:
            Refusal: Why the file is refused, as the page refuses it.
        """
        asked = typing.cast("ReadJobFile", arguments)
        query = {"job": asked.job_id, "place": asked.folder, "path": asked.path}
        read = read_text(
            query,
            self.jobs,
            asked.offset,
            TEXT,
            rule=self.job_rule(asked.job_id),
        )
        head: dict[str, JsonValue] = {
            "job_id": asked.job_id,
            "folder": asked.folder,
            "path": asked.path,
            "full_path": read.path,
            "kind": read.kind,
            "size": read.size,
        }
        if read.text is None:
            address = f"http://127.0.0.1:{self.port}/api/file?{urlencode(query)}"
            return {**head, "text": None, "address": address}
        return {**head, "offset": asked.offset, "end": read.end, "text": read.text}

    def list_files(self, arguments: BaseModel, _by: str) -> JsonValue:
        """What a path of the machine holds, each entry with its full path.

        Raises:
            Refusal: Why the listing is refused: what is closed to AI programs
                among the rest.
        """
        asked = typing.cast("ListFiles", arguments)
        listing = listed(asked.path, self.jobs.closed)
        top = PurePosixPath(listing.path)

        def full(entry: Entry) -> str:
            return str(top / entry["name"]) if listing.folder else listing.path

        entries, following = _paged(listing.entries, asked.offset, full)
        return {
            "path": listing.path,
            "total": listing.total,
            "offset": asked.offset,
            "next_offset": following,
            "cut": listing.cut,
            "entries": entries,
        }

    def read_file(self, arguments: BaseModel, _by: str) -> JsonValue:
        """A text file of the machine, from a byte; or its kind and size.

        Raises:
            Refusal: Why the file is refused: what is closed to AI programs
                among the rest.
        """
        asked = typing.cast("ReadFile", arguments)
        read = read_path(asked.path, asked.offset, TEXT, rule=self.jobs.closed)
        head: dict[str, JsonValue] = {
            "path": read.path,
            "kind": read.kind,
            "size": read.size,
        }
        if read.text is None:
            return {**head, "text": None}
        return {**head, "offset": asked.offset, "end": read.end, "text": read.text}

    def make_folder(self, arguments: BaseModel, _by: str) -> JsonValue:
        """Make one folder inside an existing folder: its path, whether it was there.

        It is made as the page's New folder makes one, but nothing is made in a
        place closed to AI programs, the store whole among them, nor a folder
        that would be one.

        Raises:
            Refusal: Why no folder is made.
        """
        asked = typing.cast("MakeFolder", arguments)
        shut = Shut(self.jobs.closed, refusal, named=True)
        path, there = new_folder(asked.path, asked.name, shut)
        return {"path": path, "already_there": there}

    def job_rule(self, job_id: str) -> Rule:
        """What is closed to AI programs through a job's places: its own folder open."""
        return self.jobs.closed.opening(self.store.jobs / job_id)

    def page(self, job_id: str) -> str:
        """The address of a job's page, on the server's machine."""
        return f"http://127.0.0.1:{self.port}/#/job/{quote(job_id, safe='')}"

    def list_projects(self, _arguments: BaseModel, _by: str) -> JsonValue:
        """The projects: folders, run locations, the switch; those not read."""
        found = self.store.read_projects()
        return {
            "projects": [
                {
                    "project": name,
                    "folders": list(project.roots),
                    "locations": [
                        _location(location, settings)
                        for location, settings in project.locations.items()
                    ],
                    "destructive_allowed": project.ai_destructive,
                }
                for name, project in found.served.items()
            ],
            "cannot_be_read": [
                {"project": name, "reason": reason}
                for name, reason in found.refused.items()
            ],
        }

    def location_status(self, arguments: BaseModel, _by: str) -> JsonValue:
        """What a project's run location has free: an entry of its menu, as printed.

        The project and the location are read now, and what is given is judged
        at each call, before an answer kept is given again.

        Raises:
            Refusal: No project or location is named so (404), or the question
                is refused.
        """
        asked = typing.cast("LocationStatus", arguments)
        project = self.store.served(asked.project)
        settings = project.locations.get(asked.location)
        if settings is None:
            msg = f"project {asked.project} has no location named {asked.location!r}"
            raise Refusal(404, msg)
        kind = settings.kind
        free.judged(asked.location, kind, asked.what, asked.name, asked.path)
        head: dict[str, JsonValue] = {
            "project": asked.project,
            "location": asked.location,
            "kind": kind,
        }
        given = asked.name or asked.path or ""
        if asked.what == "job":
            given = self.scheduler_id(asked.project, asked.location, kind, given)
            head["job_id"] = asked.name
            head["scheduler_id"] = given
        host = settings.host if isinstance(settings, SshSettings) else None
        where = free.HERE if host is None else host
        runner = self.jobs.kinds[kind].runner
        named = given if asked.what == "job" else asked.name
        question = free.Asked(kind, where, asked.what, named, asked.path)
        kept, again = self.looks.answer(
            question, lambda: free.asked(runner, kind, asked.what, given, host)
        )
        return {
            **head,
            "runs_at": where,
            "what": asked.what,
            "name": asked.name,
            "path": asked.path,
            "asked_at": kept.at.strftime(TIME),
            "given_again": again,
            "commands": kept.commands,
        }

    def scheduler_id(self, project: str, location: str, kind: str, job_id: str) -> str:
        """The scheduler's id a job of this server holds, which ran at a location.

        Raises:
            Refusal: No job of this server is named so (404), it ran at another
                location or under another scheduler kind (400), or it holds no
                scheduler's id (409).
        """
        try:
            record = self.jobs.job(job_id)["record"]
        except Refusal:
            msg = (
                f"no job of this server is named {job_id!r}; job takes a job's id as "
                "list_jobs gives it, not a scheduler's id"
            )
            raise Refusal(404, msg) from None
        ran = record.location.get("name")
        if (record.project, ran) != (project, location):
            msg = (
                f"job {job_id} ran at location {ran} of project {record.project}, "
                f"not at location {location} of project {project}"
            )
            raise Refusal(400, msg)
        if record.kind != kind:
            msg = (
                f"job {job_id} ran as kind {record.kind}, not {kind}: "
                f"location {location} of project {project} changed kind since it ran"
            )
            raise Refusal(400, msg)
        if record.scheduler_id is None:
            msg = f"job {job_id} holds no scheduler's id: it was never started there"
            raise Refusal(409, msg)
        return record.scheduler_id

    def command(self, command: str) -> tuple[Tool, Row]:
        """The tool and the row of a command, as the other tools name it.

        The command is split on single spaces: the tool's name, then the
        command's words; a tool's name alone is its root command. A command
        that is not there is refused with the commands that are not hidden,
        a root command by its tool's name.

        Raises:
            Refusal: It names no tool (400), no tool or no command of the tool
                (404), or one that cannot be used (409).
        """
        app, *words = command.split(" ")
        if not app:
            raise Refusal(400, NAMING)
        tools = self.tools.read()
        tool = next((tool for tool in tools if tool.name == app), None)
        if tool is None:
            names = ", ".join(dict.fromkeys(tool.name for tool in tools))
            known = f"the tools are {names}" if names else "no tool is installed"
            raise Refusal(404, f"no tool is named {app!r}; {known}")
        if tool.error is None and not any(
            row["words"] == words for row in tool.commands
        ):
            shown = [
                " ".join(row["words"]) or app
                for row in tool.commands
                if "hidden" not in row["marks"]
            ]
            msg = f"{app} has no command {' '.join(words)!r}"
            if shown:
                msg = f"{msg}; its commands: {', '.join(shown)}"
            raise Refusal(404, msg)
        _, row = command_of(tools, app, words)
        return tool, row


def _row(summary: Summary) -> JsonValue:
    """A job as a call's answer lists it.

    ``launched_by`` is the AI program that launched its current run, or ``the
    person``; no AI program's name holds a space. Times are in UTC.
    """
    return {
        "job_id": summary["id"],
        "name": summary["name"],
        "command": " ".join((summary["app"], *summary["words"])),
        "project": summary["project"],
        "location": summary["location"],
        "state": summary["state"],
        "message": summary["message"],
        "final": summary["state"] in FINAL,
        "runs_until_stopped": "service" in summary["marks"],
        "launched_by": _launched_by(summary),
        "launched": summary["launched"],
        "ended": summary["ended"],
    }


def _launched_by(summary: Summary) -> str:
    """Who launched a job's current run: an AI program's name, or ``the person``."""
    by = summary["by"]
    return PERSON if by is None else by


def _notices(notices: Sequence[Notice]) -> JsonValue:
    """A check's notices as a call's answer tells them: where, and the sentence."""
    return [
        {"setting": _path(notice["path"]), "message": notice["message"]}
        for notice in notices
    ]


def _told(
    problems: Sequence[Problem], keys: Sequence[str], *, root: bool
) -> list[Told]:
    """A check's problems as a call's answer tells them.

    A problem's setting is its dotted path, the empty text for a command whose
    settings are one value; it is a usual value where its first key was filled.
    """
    return [
        {
            "setting": "" if root else _path(problem["path"]),
            "message": problem["message"],
            "usual_value": bool(problem["path"]) and problem["path"][0] in keys,
        }
        for problem in problems
    ]


def _path(path: Sequence[str | int]) -> str:
    """A path of input keys and list positions, joined by dots."""
    return ".".join(str(part) for part in path)


def _paged(
    listed: Sequence[Entry], offset: int, full: Callable[[Entry], str] | None = None
) -> tuple[list[JsonValue], int | None]:
    """A listing's entries as a call's answer gives them: 200 from an offset.

    With ``full``, each entry has its full path. The offset of the next 200
    comes second; None where none follow.
    """
    entries: list[JsonValue] = []
    for entry in listed[offset : offset + ENTRIES]:
        shown: dict[str, JsonValue] = {
            "name": entry["name"],
            "kind": entry["kind"],
            "size": entry["size"],
            "modified": entry["modified"],
        }
        if full is not None:
            shown["full_path"] = full(entry)
        entries.append(shown)
    following = offset + ENTRIES < len(listed)
    return entries, offset + ENTRIES if following else None


def text_of(tool: str, data: JsonValue) -> str:
    """A call's answer as text: its data as compact JSON.

    For a log, and a file read as text, it is the data without its text as one
    line of compact JSON, a line break, then the text itself.
    """
    if tool in TEXTS and isinstance(data, dict) and isinstance(data["text"], str):
        rest = {key: value for key, value in data.items() if key != "text"}
        return f"{_compact(rest)}\n{data['text']}"
    return _compact(data)


def _compact(data: JsonValue) -> str:
    """A JSON value as compact JSON, its characters as they are."""
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def _label(app: str, row: Row) -> str:
    """A command's name as the tools take it: the tool's name and its words."""
    return " ".join((app, *row["words"]))


def _description(row: Row) -> Description:
    """The description of a command that can be used, which ``command_of`` found."""
    return typing.cast("Description", row.get("description"))


def _taken(
    label: str, description: Description, settings: dict[str, JsonValue]
) -> JsonValue:
    """The settings as the server holds them: for one value, the value itself.

    The settings of a command whose settings are one value are given as
    ``{"value": …}``, that one key and no other.

    Raises:
        Refusal: Such a command's settings are given otherwise (400).
    """
    if not description["root"]:
        return settings
    if list(settings) != [VALUE]:
        raise Refusal(400, ONE_VALUE.format(label))
    return settings[VALUE]


def _saved_settings(folder: Path) -> dict[str, JsonValue]:
    """Read a job's saved settings object for overlaying, refusing unreadable files."""
    try:
        found = read_json(folder / "job.settings.json")
    except (OSError, ValueError, RecursionError):
        msg = f"job {folder.name}'s saved settings cannot be read"
        raise Refusal(409, msg) from None
    if not isinstance(found, dict):
        msg = f"job {folder.name}'s saved settings cannot be read"
        raise Refusal(409, msg)
    return found


_MISSING = object()


type _Saved = tuple[
    list[tuple[str, JsonValue]],
    list[tuple[list[str | int], JsonValue]],
]


def _has_key(given: Mapping[str, JsonValue], key: Key) -> bool:
    """Whether ``given`` holds a value at ``key`` (text key or alias path)."""
    if isinstance(key, str):
        return key in given
    return at_path(given, key, _MISSING) is not _MISSING


def _has_path(given: Mapping[str, JsonValue], keys: Sequence[Key]) -> bool:
    """Whether any alias path in ``keys`` is currently present in ``given``."""
    return any(
        isinstance(key, list) and at_path(given, key, _MISSING) is not _MISSING
        for key in keys
    )


def _saved_keys(given: Mapping[str, JsonValue], keys: Sequence[Key]) -> _Saved:
    """The text keys and alias paths of ``keys`` currently present in ``given``."""
    strs = [(key, given[key]) for key in keys if isinstance(key, str) and key in given]
    paths = [
        (key, typing.cast("JsonValue", found))
        for key in keys
        if isinstance(key, list)
        and (found := at_path(given, key, _MISSING)) is not _MISSING
    ]
    return strs, paths


def _canonical(given: object, key: Key) -> list[str | int] | None:
    """Resolve ``key`` against ``given`` into non-negative steps; None if absent."""
    steps: list[str | int] = [key] if isinstance(key, str) else list(key)
    out: list[str | int] = []
    node: object = given
    for step in steps:
        if isinstance(step, str) and isinstance(node, Mapping) and step in node:
            out.append(step)
            node = node[step]
        elif (
            isinstance(step, int)
            and not isinstance(step, bool)
            and isinstance(node, list)
            and -len(node) <= step < len(node)
        ):
            index = step + len(node) if step < 0 else step
            out.append(index)
            node = node[index]
        else:
            return None
    return out


def _drop_path(node: JsonValue, steps: Sequence[str | int]) -> bool:
    """Remove the known-present leaf at ``steps``; return whether ``node`` is empty."""
    head, *rest = steps
    if isinstance(head, str):
        mapping = typing.cast("dict[str, JsonValue]", node)
        if not rest or _drop_path(mapping[head], rest):
            del mapping[head]
        return not mapping
    items = typing.cast("list[JsonValue]", node)
    if not rest:
        items.clear()
        return True
    if _drop_path(items[head], rest) and all(
        isinstance(each, dict | list) and not each for each in items
    ):
        items.clear()
        return True
    return False


def _shared_refusal(top: str, name: str) -> str:
    return (
        f"cannot override a setting sharing {top!r} with {name}; "
        f"pass {top!r} whole or leave_out {[top]}"
    )


def _refuse_owned_prefix(
    left: Mapping[str, JsonValue],
    settings: Mapping[str, Setting],
    replaced: set[str],
    target: list[str | int],
) -> None:
    """Refuse when an unreplaced setting owns a container ancestor of ``target``."""
    for name, setting in settings.items():
        if name in replaced:
            continue
        for key in setting["keys"]:
            prefix = _canonical(left, key)
            if (
                prefix is not None
                and len(prefix) < len(target)
                and target[: len(prefix)] == prefix
            ):
                raise Refusal(400, _shared_refusal(str(target[0]), name))


def _hijacks(
    merged: Mapping[str, JsonValue],
    settings: Mapping[str, Setting],
    owner: str,
    first: str,
) -> bool:
    """Whether introducing ``merged[first]`` triggers another setting's alias path."""
    return any(
        isinstance(key, list)
        and key[0] == first
        and at_path(merged, key, _MISSING) is not _MISSING
        for other, setting in settings.items()
        if other != owner
        for key in setting["keys"]
    )


def _restore_disturbed(
    merged: dict[str, JsonValue],
    settings: Mapping[str, Setting],
    kept: Mapping[str, _Saved],
) -> None:
    """Preserve any unreplaced setting whose saved alias path was disturbed."""
    restored: list[tuple[str, str, list[str | int]]] = []
    for name, (strs, paths) in kept.items():
        win_path, win_value = paths[0]
        if at_path(merged, win_path, _MISSING) is win_value:
            continue
        first = next(
            (key for key in settings[name]["keys"] if isinstance(key, str)), None
        )
        if strs or first is None:
            raise Refusal(400, _shared_refusal(str(win_path[0]), name))
        merged[first] = win_value
        restored.append((name, first, win_path))
    for name, first, win_path in restored:
        if _has_path(merged, settings[name]["keys"]) or _hijacks(
            merged, settings, name, first
        ):
            raise Refusal(400, _shared_refusal(str(win_path[0]), name))


def _drop_replaced(
    left: dict[str, JsonValue],
    settings: Mapping[str, Setting],
    incoming: Mapping[str, JsonValue],
) -> dict[str, JsonValue]:
    """Merge ``incoming`` over ``left``, clearing replaced sibling aliases."""
    replaced = {
        name
        for name, setting in settings.items()
        if any(_has_key(incoming, key) for key in setting["keys"])
    }
    kept: dict[str, _Saved] = {}
    for name, setting in settings.items():
        if name in replaced:
            continue
        strs, paths = _saved_keys(left, setting["keys"])
        if paths:
            kept[name] = (strs, paths)
    for name in replaced:
        for key in settings[name]["keys"]:
            if isinstance(key, str):
                left.pop(key, None)
                continue
            target = _canonical(left, key)
            if target is None:
                continue
            top = typing.cast("str", target[0])
            if top in incoming:
                continue
            _refuse_owned_prefix(left, settings, replaced, target)
            _drop_path(left, target)
    merged = {**left, **incoming}
    _restore_disturbed(merged, settings, kept)
    return merged


def _laid_over(
    label: str, description: Description, folder: Path, asked: RunJobAgain
) -> JsonValue:
    """A run again's settings: the job's, those left out gone, those given over them.

    For a command whose settings are one value, the value given takes the
    place of the job's whole.

    Raises:
        Refusal: Such a command's settings are given otherwise, or some are
            left out (400), or the job's saved settings cannot be read (409).
    """
    if description["root"]:
        if asked.leave_out:
            raise Refusal(400, ONE_VALUE_WHOLE.format(label))
        return _taken(label, description, asked.settings)
    base = _saved_settings(folder)
    left = {key: value for key, value in base.items() if key not in asked.leave_out}
    return _drop_replaced(left, description["settings"], asked.settings)


def _no_longer(job_id: str, app: str, gone: Sequence[str]) -> str:
    """What a run again's refusal adds of the settings the tool no longer has."""
    names = gone[0] if len(gone) == 1 else f"{', '.join(gone[:-1])} and {gone[-1]}"
    them = "it" if len(gone) == 1 else "them"
    return (
        f"job {job_id} was given {names}, which {app} no longer has: leave_out "
        f"{json.dumps(list(gone))} leaves {them} out"
    )


def _listed(tool: Tool, row: Row) -> JsonValue:
    """A command as ``list_commands`` lists it."""
    label = _label(tool.name, row)
    if "error" in row:
        return {"command": label, "cannot_be_used": row["error"]}
    return {
        "command": label,
        "about": summary(row["help"]),
        "destructive": "destructive" in row["marks"],
        "runs_until_stopped": "service" in row["marks"],
    }


def _once(items: Sequence[JsonValue]) -> list[JsonValue]:
    """Each item once, in its first place: two distributions of a name, one tool."""
    kept: list[JsonValue] = []
    for item in items:
        if item not in kept:
            kept.append(item)
    return kept


def _location(name: str, settings: Location) -> JsonValue:
    """A run location as ``list_projects`` lists it: what is saved, kind apart."""
    saved = settings.model_dump(mode="json")
    return {
        "location": name,
        "kind": saved.pop("kind"),
        "saved": {key: value for key, value in saved.items() if value is not None},
    }


def _first(setting: Setting) -> object:
    """A setting's first key; None for the one setting of a root model."""
    return setting["keys"][0] if setting["keys"] else None


def _dotted(prefix: str, setting: Setting, name: str) -> str:
    """A setting's place: its first key, else its field's name, after its model's."""
    first = _first(setting)
    return f"{prefix}{first if isinstance(first, str) else name}"


_SUBSCHEMA_ONE: Final = (
    "additionalProperties",
    "items",
    "contains",
    "not",
    "if",
    "then",
    "else",
    "propertyNames",
    "unevaluatedItems",
    "unevaluatedProperties",
    "contentSchema",
)
_SUBSCHEMA_MAP: Final = (
    "properties",
    "patternProperties",
    "$defs",
    "definitions",
    "dependentSchemas",
)
_SUBSCHEMA_LIST: Final = ("allOf", "anyOf", "oneOf", "prefixItems")


def _subschemas(node: dict[str, JsonValue]) -> list[object]:
    """Child subschema values of a JSON Schema node, skipping data payloads."""
    children: list[object] = [node[key] for key in _SUBSCHEMA_ONE if key in node]
    for key in _SUBSCHEMA_MAP:
        found = node.get(key)
        if isinstance(found, dict):
            children.extend(found.values())
    for key in _SUBSCHEMA_LIST:
        found = node.get(key)
        if isinstance(found, list):
            children.extend(found)
    return children


def _defaulted(schema: Node) -> Node:
    """A copy of a schema in which each setting's default is said in its description.

    Every node under ``properties``, at any depth and in ``$defs``, has its
    ``default`` taken out and written at the end of its description as
    `` Default: <JSON>.``; without a description, that text alone.
    """
    copied: Node = copy.deepcopy(schema)
    pending: list[object] = [copied]
    while pending:
        node = pending.pop()
        if not isinstance(node, dict):
            continue
        properties = node.get("properties")
        if isinstance(properties, dict):
            for prop in properties.values():
                if isinstance(prop, dict) and "default" in prop:
                    said = DEFAULTED.format(json.dumps(prop.pop("default")))
                    prop["description"] = f"{prop.get('description', '')}{said}".strip()
        pending.extend(_subschemas(node))
    return copied


def _rules(settings: Mapping[str, Setting], prefix: str) -> list[str]:
    """One sentence per setting that counts only with another's value, at any depth.

    ``compress counts only when format is "png" or "jpeg"``: each setting by
    its dotted first keys, each value as JSON, and alternatives joined by
    ``, or when ``.
    """
    said: list[str] = []
    for name, setting in settings.items():
        place = _dotted(prefix, setting, name)
        alternatives = setting["applies_when"]
        if alternatives:
            when = ", or when ".join(
                " and ".join(
                    f"{_dotted(prefix, settings[control], control)} is "
                    f"{' or '.join(json.dumps(value) for value in values)}"
                    for control, values in conditions.items()
                )
                for conditions in alternatives
            )
            said.append(f"{place} counts only when {when}")
        if setting["settings"] is not None:
            said += _rules(setting["settings"], f"{place}.")
    return said


def _secrets(
    settings: Mapping[str, Setting], prefix: str, *, variables: bool
) -> list[JsonValue]:
    """Each secret setting, at any depth, with the variable a job reads it from.

    A nested model gone into is not a secret itself: its settings are. A
    file-only command reads no variable (``variables`` false).
    """
    found: list[JsonValue] = []
    for name, setting in settings.items():
        place = _dotted(prefix, setting, name) if setting["keys"] else ""
        if setting["settings"] is not None:
            found += _secrets(setting["settings"], f"{place}.", variables=variables)
        elif setting["secret"]:
            hint = setting["hint"]
            variable = hint["envvar"] if hint is not None and variables else None
            found.append({"setting": place, "variable": variable or None})
    return found


def _unsettable(settings: Mapping[str, Setting], prefix: str) -> list[JsonValue]:
    """Each setting that cannot be set, at any depth, with why."""
    found: list[JsonValue] = []
    for name, setting in settings.items():
        place = _dotted(prefix, setting, name)
        if setting["why"] is not None:
            found.append({"setting": place, "why": setting["why"]})
        if setting["settings"] is not None:
            found += _unsettable(setting["settings"], f"{place}.")
    return found
