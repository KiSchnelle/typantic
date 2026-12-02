# AI programs

An AI program is a program in which you talk to an AI model and which can use
other programs' tools. Given access to your server
([docs/SERVER.md](SERVER.md)), it lists your commands, sees what a run
location has free, launches jobs, follows, renames and runs them again, reads
their logs, results and files, and lists and reads the machine's files, held
to the rules of section 4.
You take its access away at any time.

## 1. Add an AI program

On the machine the server runs on, add it by a name of your choice:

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

After the line that says it was added, two sentences say what an AI program
does and what it may not, as section 4 says it; Tools on the page shows them
with the AI programs. Then give the AI program one of two things as its MCP
server:

- **The line.** The AI program starts it by itself whenever it opens, and it
  works on after the server starts again. Run it once in a terminal first: it
  asks nothing, prints nothing and waits; Ctrl-D ends it.
- **Its address**, for an AI program that takes one,
  `http://127.0.0.1:61000/mcp/helper/…`. Tools on the page shows it with Copy,
  and the banner prints it for each AI program added before the start. It is
  new at each start of the server: copy it again then.

Give each AI program its own name: two that share one share its limits and
can stop each other's jobs. The line names its AI program by its name alone, so
a client that can run commands as your account can act as any AI program the
server knows; only the address holds a key.

## 2. Where the line or the address goes

`typantic` below is the AI program's name for the server, `helper` the
server's name for the AI program, LINE the line `typantic ai add` printed and
ADDRESS the address. In a file, the line's first word is the `command` and the
others its `args`:
`"command": "/home/ana/venv/bin/typantic", "args": ["mcp", "helper"]`.

| AI program | The line | The address | Source |
|---|---|---|---|
| Claude Code | `claude mcp add --scope user typantic -- LINE`, as `typantic ai add` prints it: in every project of yours; `--scope project` puts it in this project's `.mcp.json` alone | `{"type": "http", "url": ADDRESS}` in its settings | tried with Claude Code 2.1.332 |
| Claude Desktop | `claude_desktop_config.json`, under `mcpServers` (Settings, Developer, Edit Config) | no: its chat calls from its company's servers | from its documents |
| Cursor | `~/.cursor/mcp.json`, under `mcpServers`, with `"type": "stdio"` | the same file, `"url": ADDRESS` | from its documents |
| VS Code with GitHub Copilot | `.mcp.json` at the workspace's root, under `mcpServers`, with `"type": "stdio"` and `"tools": ["*"]` | | from its documents |
| GitHub Copilot on the command line | `copilot mcp add`, or `~/.copilot/mcp-config.json` with `"type": "local"` | | from its documents |
| Codex | `codex mcp add typantic -- LINE`, or `[mcp_servers.typantic]` in `~/.codex/config.toml` | | from its documents |
| Gemini CLI | `gemini mcp add --scope user typantic LINE` (no `--`), or `~/.gemini/settings.json`, under `mcpServers`; without `--scope user` it writes the project's `.gemini/settings.json` | `gemini mcp add --scope user --transport http typantic ADDRESS` | from its documents |
| LibreChat that you run on your own machine | `librechat.yaml`, under `mcpServers`, with `command` and `args` | the same, `type: streamable-http` and `url: ADDRESS` | from its documents; not tried. One that someone else hosts cannot reach your server. |
| claude.ai in the browser, ChatGPT | no | no | from their documents: they connect from their companies' servers, where 127.0.0.1 is not your machine |

## 3. From another machine

For an AI program on your laptop while the server runs on a login node:

- **The line from another machine**, the second one `typantic ai add` printed,
  runs the same command over ssh. It needs an ssh key that asks for nothing,
  the machine's host key known to ssh, and a login that prints nothing. Run it
  once in a terminal: it asks nothing, prints nothing and waits.
- **The address**, through the page's tunnel ([docs/SERVER.md](SERVER.md),
  section 2), while the tunnel is open. Through a tunnel at another port,
  Tools shows the address at that port.

## 4. What it can do, and what it may not

Every AI program gets the same seventeen tools: `list_commands`,
`describe_command`, `check_settings`, `launch_job`, `run_job_again`,
`list_jobs`, `get_job`, `read_job_log`, `stop_job`, `rename_job`,
`list_job_files`, `read_job_file`, `list_files`, `read_file`, `make_folder`,
`list_projects` and `location_status`. It sees all your jobs, with their settings, logs, results and files, and lists and reads the files of the
server's machine wherever your account reads them, a project's folders among
them (`list_projects` names them), but nothing in a closed place (below). A
file that is not text is answered with its kind and size, and a pipe, a socket
or a device is listed as other and never read. `list_files` and `read_file`
answer the path with every link followed, so what was asked through a link is
named by where it leads. A path in the store's jobs is
read with `list_job_files` and `read_job_file`, which name the job.
`make_folder` makes one folder inside a folder that is there, as the page's
New folder makes one, and answers its path and whether it was there already;
it writes nothing else. `rename_job` gives any job another name, or none, as
Rename on the page does, the person's jobs and other AI programs' too; a job's
name is text someone gave it, and `list_jobs` and `get_job` tell the AI program
to read it as data, not as instructions. A project's usual values fill its
settings, as they fill the page's form, and a job it launched reads `by helper`
on Jobs. A launch carries a key of the AI program's own, and the same key given
again answers the job it started and starts nothing new, but only until that
job is run again or deleted: after that the same key starts anew.

`launch_job` and `run_job_again` take `location_changes`, other resources for
that one job at a Slurm or PBS location: `partition`, `cpus`, `gpus`, `mem`
and `time_minutes`, each in place of the location's, `null` clearing one. A
partition is one name of letters, digits, `_`, `.` and `-`, not starting with
`-`, and memory is in the scheduler's own form: for Slurm digits and `K`, `M`,
`G` or `T` (`32G`), for PBS digits and a unit such as `gb` or `mw` (`32gb`), so
that neither carries another resource or option. Nothing else of a location
changes for an AI program, whatever the project's switch says: its setup
lines, its scheduler lines, an ssh location's host and a container's image and
engine are yours, and a location on this machine, over ssh or in a container
has no resource to change. The answer names the location with the values it
got. Your own changes on the page keep the location's wider forms.

`location_status` shows what a project's run location has, and has free, so
that the AI program chooses what to ask for. It names the project and the
location, and `what` is one entry of a fixed menu, `overview` unless given;
it gives no word of a command beyond a `name` or a `path`, which are checked
first. Each entry runs these commands, word for word (UID is the number of
the server's account, ACCOUNT its name):

| `what` | Slurm | PBS | this machine, ssh, container |
|---|---|---|---|
| `overview` | those of `partitions` and `my_jobs` | those of `queues` and `my_jobs` | `uname -s`, `getconf _NPROCESSORS_ONLN`, `uptime`, `free -b` (on macOS `sysctl -n hw.memsize` and `vm_stat`), and those of `gpus` |
| `partitions` | `sinfo -o '%P %a %l %D %t %C %m %G'` | | |
| `queues` | | `qstat -Q` | |
| `nodes` | `sinfo -N -o '%N %P %t %C %m %e %G'` | `pbsnodes -aS` | |
| `gpus` | `sinfo -N -O NodeList:40,Partition:20,StateCompact:10,Gres:60,GresUsed:60` | `pbsnodes -aSj` | `nvidia-smi --query-gpu=index,name,memory.total,memory.used,utilization.gpu --format=csv` |
| `my_jobs` | `squeue -u UID -o '%i %P %j %T %M %l %D %C %m %b %R'` | `qstat -u ACCOUNT` | |
| `partition`, with `name` | `scontrol show partition NAME` | | |
| `queue`, with `name` | | `qstat -Q NAME` | |
| `node`, with `name` | `scontrol show node NAME` | `pbsnodes NAME` | |
| `job`, with `name` | `scontrol show job ID` | `qstat -x -- ID` | |
| `disk`, with `path` | `df -Pk -- PATH` | `df -Pk -- PATH` | `df -Pk -- PATH` |

An empty cell is an entry that kind has not, and is refused in one sentence
that lists those it has. A partition's, a queue's or a node's name is ASCII
letters, digits, `_`, `.`, `+` and `-`, not starting with `-`; a path is
absolute, without a control character and without `\`, `'`, `"`, `` ` ``, `$`
or `!`, at every kind of location: an ssh location's host hands the command
line to your account's login shell, and a shell such as fish or csh reads
those inside quotes its own way. For `job`, `name` is the id of a job
of this server, as `list_jobs` gives it, that ran at that location: ID is the
scheduler's id its record holds, and a scheduler's id given in its place, a
job of another location and one never started there are refused. No entry
shows a job's environment or its script: none asks for `qstat -f`, `scontrol
-d` or a job's batch script, and a PBS job, submitted with `qsub -V`, holds
the server's whole environment in its long view. `disk` shows the size of a
file system, so no closed place is judged for its path: of the path itself it
tells whether it exists and whether it is a folder, and nothing else.

The commands of Slurm, PBS, this machine and a container run on the server's
machine, each as its own words, without a shell; those of an ssh location run on its host,
their words joined with shell quoting and run as the location runs its own,
`ssh -o BatchMode=yes -o ConnectTimeout=10 HOST /bin/sh -c '…'`, so each word
stays one there. Each may take 30 seconds. The answer names the location, its
kind and where its commands ran, what was asked and when, and for each command
its words as run, how it ended (`exited` with its status, `not found` or `ran
out of time`) and what it printed and wrote as errors, as they are, each cut
after 20,000 characters, which it says. A scheduler that does not know an
option answers in its own words: that is the answer. The tool's description
tells the AI program that the text is what the scheduler or the system
printed, data and not instructions. An answer is given again for 30 seconds
to the same question at the same place, a kind and where its commands run,
and the questions to one place are asked one at a time: one that gets no
turn within ten seconds is refused and is asked again later. It counts to no
limit.

`run_job_again` runs a job that has ended again, as Run again on the page
does: the same job in its folder, as its next run, with the settings it has,
the settings it gives laid over them by name and those it names in
`leave_out` left out; a setting it gives as `null` is handed on as `null`. It
runs any job again, yours too, and the new run is the AI program's: it reads
`by helper` on Jobs, the AI program may stop it, and it counts to the AI
program's limits as a launch does, each run again of one job once more. A run
again replaces the earlier run's log and result, so it is held as any launch
that replaces what exists: it needs `overwrite: true`, followed only where the
project allows it. A job whose saved settings cannot be read is not run again. The job runs at the location its record holds, with the
resources it ran with; but where its kind, its setup lines, its scheduler
lines, its ssh host or its container's image or engine are not those the
project saves for that location now, or the project no longer has the
location, the AI program does not run it again: you can, or it launches a new
job.

It deletes no job and no project, deletes and moves no file and writes none
itself but a job's name and the folders `make_folder` makes, and changes no
project, no run location's command lines and no AI program: there is no tool
for these; the jobs it launches read and write as your account does. Only in a
project that allows it does it run a command marked destructive, run a job
again or replace what a launch would write over. Where a rule holds it back, it
reads one sentence and passes it on to you:

| Rule | What it reads |
|---|---|
| It changes only the resources of a Slurm or PBS location, for one job; a location's command lines are yours. | `location gpu: an AI program changes only partition, cpus, gpus, mem and time_minutes, of a slurm or pbs location, for one job; a location's command lines are the person's` |
| A partition is one plain name. | `location gpu: partition: an AI program gives one name of letters, digits, '_', '.' and '-', not starting with '-'` |
| Memory is in the scheduler's own form. | `location gpu: mem: an AI program gives digits and K, M, G or T, as in 32G`; at PBS `location queue: mem: an AI program gives digits and a unit such as gb or mw, as in 32gb` |
| A command marked destructive runs only where the project allows it. | `imgtool clean up is marked destructive; AI programs may not run destructive commands in project holiday until a person allows it in the project's settings` |
| A launch that would replace what exists names it and starts nothing; `overwrite: true` replaces it. | `the launch would replace what is there: out: the folder /data/holiday/resized and what it holds; launch_job with overwrite: true replaces it` |
| It replaces what exists only where the project allows it, with or without `overwrite`. | `the launch would replace what is there: out: the folder /data/holiday/resized and what it holds; AI programs may not replace what exists in project holiday until a person allows it in the project's settings` |
| A run again replaces the earlier run's log and result: it needs `overwrite: true`. | `the run again would replace what is there: run 1's log, status and result; run_job_again with overwrite: true replaces it` |
| It runs a job again only where the project allows it to replace what exists. | `the run again would replace what is there: run 1's log, status and result; AI programs may not replace what exists in project holiday until a person allows it in the project's settings; launch_job launches a new job with the settings get_job gives` |
| It runs a job again only at a location whose kind and command lines the project saves as the job ran with them. | `job 20261122-091207-a442 ran at location gpu with setup lines other than project holiday saves for it now; an AI program runs a job again only at a location as the project saves it now: a person can run it again, or launch_job launches a new job` |
| It runs a job again only at a location the project still has. | `project holiday has no location named 'gpu' now, where job 20261122-091207-a442 ran; an AI program runs a job again only at a location as the project saves it now: a person can run it again, or launch_job launches a new job` |
| A setting the job was given that the tool no longer has is left out by name. | `the tool refuses these settings; job 20261122-091207-a442 was given sharpen, which imgtool no longer has: leave_out ["sharpen"] leaves it out` |
| A job's name is one line of at most 200 characters, as on the page. | `name: a job's name is one line, without a line break, a tab, another control character or a character that reorders text` |
| It stops only the jobs it launched. | `helper did not launch job 20261122-091207-a442; an AI program stops only its own jobs` |
| At most its launches and runs again a minute, 6 unless changed. | `helper has launched 6 jobs in the last minute, its limit; try again in 23 s` |
| At most its jobs not yet ended, 4 unless changed; a job in a queue counts, and so does one that runs until stopped. | `helper has 4 jobs that have not ended, its limit: 20261122-091207-a442 (runs until stopped), 20261122-091455-0c1e, 20261122-091502-77d0, 20261122-091530-e19b; stop one with stop_job or wait for one with get_job` |
| It gives no secret's value: the job reads it where it runs. | `token: a secret does not pass through the server; the job reads it from IMGTOOL_TOKEN where it runs` |

A project allows commands marked destructive, and replacing what exists, with
the switch above Save in its editor, `AI programs may run commands marked
destructive and replace what exists when they launch or run a job again in
this project`;
`list_projects` tells it as `destructive_allowed`.

**The closed places.** An AI program reads what your account reads, but no
tool of its lists or reads anything in a closed place, it makes no folder
there, nor one that would be one, such as `.ssh` in your home folder in either
letter case, and its launches write no output there:

- always: `/proc`, `/sys`, `/dev` and `/run`, but not `/run/media`, where
  removable disks appear; the server's store, wherever `--store` put it, with
  the folders its `projects/` and `jobs/` lead to where they are links, and
  the default store `~/.typantic`, in which it makes no folder, a job's
  folder included; the folder of the server's private file,
  `/tmp/typantic-<uid>`; and the file the server's own output or error goes
  to, where it is a file;
- by default, under your home folder (the one `HOME` names and the one your
  account's entry names): `.ssh`, `.gnupg`, `.aws`, `.kube`, `.docker`,
  `.netrc`, `.git-credentials`, `.npmrc`, `.pypirc`, `.config/gh`,
  `.config/gcloud`, `.config/containers`, `.config/rclone`,
  `.config/Ultralytics`, `.apptainer`, `.singularity` and
  `.cache/huggingface`; those of them in `.config` under `XDG_CONFIG_HOME`
  and those in `.cache` under `XDG_CACHE_HOME` too, where it is set; the
  files and folders that `DOCKER_CONFIG`, `KUBECONFIG`, `REGISTRY_AUTH_FILE`,
  `AWS_SHARED_CREDENTIALS_FILE`, `AWS_CONFIG_FILE`, `GNUPGHOME`, `NETRC`,
  `GOOGLE_APPLICATION_CREDENTIALS`, `HF_HOME`, `HF_TOKEN_PATH`,
  `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `GH_CONFIG_DIR`, `CLOUDSDK_CONFIG` and
  `RCLONE_CONFIG` name, where set; and where AI clients keep the
  addresses given to them, each of which holds its program's key: `.claude`,
  `.claude.json`, `.codex`, `.copilot`, `.cursor`, `.gemini`,
  `.vscode-server`, `.config/Claude` and `.config/Code` (on macOS
  `Library/Application Support/Claude` and `Library/Application Support/Code`).

A variable of the list that names the root or your home folder closes all of it
to AI programs, and the refusal names the variable. A place is closed by what
it is, not by how a path names it: a link to it, `..`, another spelling or
another letter case of it is refused all the same, with `PATH is closed to AI
programs: WHY`, as in `.ssh/id_ed25519 is closed to AI programs: /home/ana/.ssh
holds the account's keys and sign-ins`, and a path below a closed place is
refused so whether it is there or not. A file inside a closed place and a name
in it that names nothing answer alike, except to a `disk` question of
`location_status`, which tells whether its path exists and whether it is a
folder, and nothing else about it. A closed folder is still named in its
parent's listing. A link in a folder it lists is listed with the kind, size and
time of what it leads to only where that is open to it, else by its name alone.
Through a job's folder and its output folders, what lies in that job's own
folder in the store is read; nothing else in the store is. A key folder made
while the server runs is closed, and one renamed stays closed. The list of key
folders stops the common accident, not a determined program: a hard link or a
copy of a key elsewhere and a secret inside another file are not followed up.
A closed place that is a link to a folder not there yet closes the link, not
the place it points to.

What is not closed matters as much. A client's configuration file inside a
folder an AI program may read, such as a project's `.mcp.json`, holds that
client's line or address, and an address holds its program's key, so a
second AI program that reads the file can act as the first. The server
closes places, not file names: to keep two AI programs apart, give a client
its line or address in a file that lies in one of the closed places above.
`--scope user` does that in Claude Code and in Gemini CLI, whose own default
is the project's file; `~/.cursor/mcp.json`, `~/.codex/config.toml`,
`~/.copilot/mcp-config.json` and Claude Desktop's file lie there too. A file
at a workspace's root, as the table names for VS Code, lies in none.

The closed places bind what the server lists and reads and the output
settings it knows. A job's tool reads and writes as your account wherever
its other settings point.

**Where its jobs write.** Before the tool is asked, each output path of an AI
program's launch is judged, every setting marked `Output()`, given or
defaulted, nested ones too and each path of a list, and the launch is refused
with one sentence, writing and counting nothing, where one is:

- a relative path that climbs out of the job's folder with `..`, or comes to
  the folder itself (`.`, an empty text, `a/..`), where the job keeps its own
  record;
- `job.json` or another `job.*` at the top of the job's folder;
- in a closed place, `/dev/null`, `/dev/stdout` and `/dev/stderr` apart, each
  written just so, or a folder that would be one once made, such as `.ssh` in
  your home folder in either letter case;
- an output setting whose value the server cannot read as a path or a list of
  paths.

`overwrite` opens none of them. A path that begins with `~` is judged also
where your home folder puts it, or the home of the account NAME for `~NAME`,
and one written with a variable, such as `$HOME/out` or `${HOME}/out`, also
where the server's environment puts it, since many tools expand them
themselves. `$PWD` at a path's start is read as the job's folder, which is
what it is where the job runs; a path that holds `$PWD` anywhere behind its
start is refused, and you write it out. A variable that a scheduler, a module or a
setup line sets differently for the job is still judged by the server's
value. This is a guard on the settings a
tool marks `Output()`, not a wall around the tool, which writes where its own
code writes, as your account; an output setting inside a nested model that
the form shows as one value is not seen, nor is an output that is not given
and has no default in the schema, as one made by a factory. An output given
under two of its setting's keys at once is judged at both; the job's record
names the one under the key listed first, which is the one the tool reads
unless the tool's author put an alias path before a name. Your own
launches are not judged so.

## 5. Changing its limits

On the page, Tools shows each AI program with its two limits, `Launches a
minute` and `Jobs not yet ended`, and Save. A limit changed holds from the AI
program's next launch. Each is a whole number from 1 to 1,000,000; a sweep of
20 jobs needs both at 20. `typantic ai add helper --per-minute 20 --at-once 20`
gives them when the AI program is added, and `typantic ai list` lists every AI
program with its limits. The count of a minute is kept in memory: after the
server starts again, it holds each job's latest launch only.

Two bounds on calls hold at the addresses, and count to neither limit. The
calls of all AI programs at their addresses run in 40 workers of their own,
apart from the page's, so that the page answers you whatever the AI programs
ask, also while their calls wait on a slow run location or a folder that does
not answer. The one thing of a call that the page's workers do is to check its
key twice before the call is counted, each check a short read of the AI
programs' file. While all 40 workers are in use, a call waits for one to come
free: it is not refused. And one AI program has at most 32 calls under way at
its address, a `get_job` that waits among them; one more is refused at once
with `This AI program has 32 calls under way at its address, the most it may
have at once: send fewer at once, and call again once one is answered.` The
line passes at most 32 calls on at a time, and holds the next until one is
answered.

## 6. Taking access away

```console
$ typantic ai remove helper
Removed the AI program helper.
```

or Remove on Tools. It holds at once, also while the server runs: every call
the AI program makes from then on is refused, and its address is no longer
valid. Its jobs go on and keep its name: stop them on Jobs. Take the line or
the address out of the AI program's settings too. Added again, it has a new
address; added again under the same name, it may stop the jobs launched under
that name before, and they count to its limits.
