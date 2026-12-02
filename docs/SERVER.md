# Running the server

`typantic serve` runs a server for one person. It finds the tools installed
beside it, shows them on a web page, launches their commands as jobs and
follows each job to its end, on the server's machine, at Slurm or PBS, on
another machine over ssh, or in a container. The examples use the tool
`imgtool`, and the person `ana` on the machine `login1.cluster.example`.

## 1. Install and start

Install the package into the Python environment that holds your tools, and
start the server there:

```console
$ pip install typantic
$ typantic serve
typantic serves /home/ana/.typantic on login1.cluster.example
  Tools: imgtool 1.2 (4 commands)
  Jobs: 0; 0 running, 0 queued
  Open: http://127.0.0.1:61000/login?token=…
  From another machine, first: ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 61000:127.0.0.1:61000 ana@login1.cluster.example
  The address lets anyone who has it act as you; keep it private.
  The address is valid until this server stops.
```

This block, the banner, is all a start prints:

- first, the store, the folder of your projects and jobs (section 7), and the
  machine;
- `Tools:`, each tool found, with its version and how many commands it serves;
- `Jobs:`, your jobs, and how many of them run and wait;
- `Open:`, the page's address, with a token new at each start;
- the tunnel to open from a laptop (section 2), and a warning: whoever has the
  address acts as you.

Other lines appear where there is something to say, such as `Not described:`
for a tool the server could not ask for its commands (section 6), or
`AI program helper:` with an AI program's address ([docs/AI.md](AI.md)).

The banner holds the login address and each AI program's address. Where the
server's output or error goes to a file, that file is closed to AI programs
([docs/AI.md](AI.md), section 4). A copy kept elsewhere, as a terminal's log
or a file the output is piped into with `tee` or by the terminal, lets
whoever reads it sign in.

The server takes the port the store used last, else a free one from 61000 to
65535: it starts at a port that follows from your user id and tries each port
of that stretch once, so two people on one machine rarely meet at the same
port and you tend to get the same one. `--port 8867` asks for that port alone,
and `--store DIR` serves another store (section 7).

## 2. Open it

**On the same machine**, open the `Open:` address in a browser. It lets the
browser in and shows the page: your jobs, a form for each command, the
projects and the AI programs. After the server starts again, an open tab
says `This tab is not let in: open the Open: line the server printed, here or
in another tab of this browser.` Open the new `Open:` line. The side bar's
Theme chooses between the system's setting, light and dark, and the browser
remembers it. A job's name is given when it is launched, or later with Rename
on its page or in its row of Jobs: one line of at most 200 characters, without
tabs, other control characters or characters that reorder text; the spaces at
its ends are cut, and an empty name takes it away.

**On a machine you share**, mind the sign-in. The browser sends the sign-in's
cookie to every port of `127.0.0.1`, so another program that serves a page on
this machine and that you open in the same browser receives it, and with it
your access for as long as the server runs. While the server runs, open only
pages you trust at `127.0.0.1`, or use a browser profile of its own for the
server's page.

**Run again and Clone.** On the page of a job that has ended, Run again runs
it again in its folder as its next run; Clone fills its command's form from it
for a new job. A setting the job was given that the tool, as installed now, no
longer has is named above both forms and left out (`The job was given
sharpen. imgtool 1.3 no longer has it: it is left out.`): the run again then
sends the settings the form gives, and its line of what changed names it
(`sharpen 2 → (gone)`). Where the command's model takes keys it does not
declare, the tool may still read such a setting; the line cannot tell, and
names it all the same.

**What a launch would replace is asked first.** Before a launch or a run again
writes anything, and once the tool has checked its settings, the server looks
for what it would write over. At a run again, that is the earlier run's log,
status and result, and its settings where the run again changes them, with
the version of the tool that run was made with where another is installed
now. For each setting marked `Output()`, nested ones, ones read through an
alias path and each path of a list included, it is a file that is there, a
folder that holds something or cannot be looked into, a path whose kind
cannot be seen, as under a folder that may not be searched, and a path that
is, lies inside or holds the output of a job that has not ended, which may
not have written anything yet, or of a launch or a run again sent before it
that is still being made. Such a launch counts from the moment it is taken
up, also where it is itself refused a moment later; a launch refused on its
account is then simply sent again. A job launched or run again since the server
started is compared by each of its output paths, a list's paths included; a
job the server found running when it started is compared by the single
paths its record holds, so neither the paths of its lists nor an output read
only through an alias path are. A relative path lies in the
job's folder: at a launch, one that stays inside it counts for
nothing, and one that climbs out with `..` is looked at where it lands. A
path that begins with `~` is looked at also where your home folder puts it,
or the home of the account NAME for `~NAME`, and one written with a variable,
such as `$HOME/out` or `${HOME}/out`, also where the server's environment puts
it, since many tools expand them themselves; a job that has not ended is met
there too. `$PWD` at a path's start, also behind slashes, is the job's
folder; anywhere else in a path it is looked at with the server's own value,
which is not the job's. A job's page shows an output where its path lies as
it is written, joined to the job's folder where relative: a `~` or a variable
is not expanded for that. The form lists what
it found under its button, which then reads `Replace and launch` (`Replace
and run again`) and replaces it; a change of a setting or of the location
takes the list away. Nothing is remembered: the next launch is
looked at anew. The server looks on its own machine, so what lies on another
machine that does not share its files goes unseen, and an output that is not
given and has no default, whose path the tool makes when it runs, is not
looked at. Nor is an output setting inside a nested model that the form shows
as one value, as where the model's default holds values or is made by a
factory.

**From your laptop**: the server answers on 127.0.0.1 only, so no other
machine reaches it directly. Run the banner's ssh line on the laptop, leave
it open, and open the `Open:` address in the laptop's browser. Where the
laptop knows the machine by another name, use the name you give ssh:

```console
$ ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 61000:127.0.0.1:61000 ana@login1.cluster.example
```

**Where port 61000 is taken on the laptop**, that line ends at once with an
error. Forward another port of the laptop with `-L 9000:127.0.0.1:61000` in
place of `-L 61000:127.0.0.1:61000`, and open the address at that port,
`http://127.0.0.1:9000/login?token=…`, with the banner's token.

## 3. Stop it and keep it running

Ctrl-C stops the server, and so does `kill` with its process id, which
`~/.typantic/server.json` holds. The requests under way that change something
are answered first; a question about a run location that is still running its
commands is not waited for.

**The jobs go on.** A job on this machine runs in a session of its own; the
others run at their scheduler, their ssh host or their container engine.
While no server runs, nothing follows them. The next start reads where each
job is: a job that ended meanwhile shows its end, and the banner's `Jobs:`
line counts those still running (`Jobs: 5; 1 running, 0 queued`).

The server also ends when the terminal that started it closes, as when you
log out. To keep it running, start it in tmux: `tmux new -s serve`, then
`typantic serve` in the session. Leave the session with Ctrl-b d; the server
goes on. `tmux attach -t serve` brings it back, with the banner and its
address. Where your site ends every process of yours at logout, tmux does not
keep it either.

## 4. Where jobs run

A job runs at one of its project's run locations; a new project has `here`,
this machine. To add one, open the project under Projects on the page, then
Where it runs: press Add a location, name it, choose its kind, fill in its
settings and press Save. A command's form then offers it. In the project's
file (section 5), `locations` holds each by its name, with settings such as
these.

**Slurm.** The server runs where `sbatch`, `squeue`, `sacct` and `scancel`
work, such as a login node, with the store and the tool at the same paths on
the nodes. Each setting is optional and becomes an `#SBATCH` line; each line
of `extra` is written as it is:

```json
{"kind": "slurm", "partition": "gpu", "cpus": 4, "gpus": 1, "mem": "16G", "time_minutes": 60, "extra": ["--account=imaging"]}
```

When a job has left the queue, the server asks `sacct` once for the word
Slurm recorded, and waits up to 30 seconds for it. Where `sacct` does not
answer then, the job is concluded without that word: a service job that ran
into its time limit reads as failed, where it would read as stopped.

**PBS.** The same settings, for `qsub`, `qstat` and `qdel`: `partition` is the
queue, and `mem` is written as PBS writes it:

```json
{"kind": "pbs", "partition": "workq", "cpus": 4, "mem": "16gb", "time_minutes": 60}
```

**Before the tool.** On this machine, over ssh, at Slurm and at PBS, `setup`
holds lines of shell the job runs before the tool, in their order, so that
what a line loads or exports holds for the tool. Each line runs by itself, so
a line left unfinished fails on its own; a line that fails ends the job as not
run, and what it printed is in the job's log. A line may set shell options,
export, change folder, source a file, or set a trap for the script's end,
which then runs when the job ends. A line that ends the script itself (`exit`,
or a failure under `set -e`) ends the job as not run too, unless a line before
it or the line itself set its own trap for the end: then the job ends without
a status. A line may replace `PATH`: the script has found its own `date`
before. A line that marks a variable of the tool's settings read-only ends
the job as not run, since that variable would beat the settings given. A
stop while a line runs is a stop. The tool runs in the job's
folder whatever folder a line changes into. The lines are saved with the
project and written into the job's script, where an AI program reads them too,
so a secret does not belong in one. Where `/bin/sh` does not know `module`,
the first line sources your site's file for it:

```json
{"kind": "slurm", "partition": "gpu", "gpus": 1, "setup": [". /etc/profile.d/modules.sh", "module load cuda"]}
```

**Another machine over ssh.** `host` is the name as `ssh` takes it; the user,
the port and the key come from `~/.ssh/config`. It needs a key that asks for
nothing, `setsid` on the far side, and the store and the tool at the same
paths there:

```json
{"kind": "ssh", "host": "gpu1"}
```

**A container** on this machine: `engine` is `docker`, `podman` or
`apptainer` (for apptainer, `image` is a `.sif` file). The image holds the
tool and the package. The container sees only the job's folder and the
project's folders, so every folder a job writes lies in one of them
(apptainer is run with `--no-home`, so the account's home folder and the
Python packages in it are not in the container; `/tmp` it still shares
with the machine). An
output path is written out: one that starts with `~` or holds a variable is
refused, since the tool would expand it inside the container, where it leads
to no folder that outlives the job. `$PWD` at a path's start is the job's
folder and is taken; a path that leaves the folder from there (`$PWD/..`,
`${PWD}.bak`) is judged where it lies, like any other:

```json
{"kind": "container", "engine": "docker", "image": "imgtool:1.2"}
```

## 5. Projects

A project says what its jobs work on and where they may run: its folders;
its run locations, the first one offered first; and usual values for
commands' settings, which a command's form fills in. The store holds the
project `default`, with your home folder and the location `here`; each start
writes it again where it is missing. Make, edit and delete projects on the
page, under Projects. Each is a file in the store, such as
`projects/holiday.json`, read again whenever it is needed. `default`, a
project that has jobs, and one in which a launch is under way cannot be
deleted.

A path is typed, or chosen with Browse beside its box: a dialog that goes
anywhere on the server's machine your account reads, shows its folders and
files, and makes a new folder anywhere but in the store, where it is refused
whether the folder named is there or not. It opens at the path the box holds
where it is absolute, a file's at its folder, else where you last were in that
project, which the browser remembers, else at the project's first folder, else
at your home folder. In a project's editor, Browse beside each folder chooses
one folder the same way. A setting that takes several paths ticks several in
one dialog. A container location sees only the job's folder and the project's
folders, and the form says so under a box that holds a path outside them.

## 6. For a tool's author

A tool built with the package is served once its `pyproject.toml` names it in
the entry-point group `typantic.apps`, under the name of its console script:

```toml
[project.scripts]
imgtool = "imgtool:app.main"

[project.entry-points."typantic.apps"]
imgtool = "imgtool:app"
```

The app has that name too, with its version:
`App("imgtool", help="Prepare images.", version="1.2")`. The server runs the
tool's program and never imports it, and before the tool runs, each job
checks that the tool's `--version` says `imgtool 1.2` where the job runs.

To see whether the tool is served, start the server: a served tool is on the
`Tools:` line, and one the server could not ask for its commands has a line
of its own with the reason:

```
  Not described: brokentool: describe ended with status 1: ModuleNotFoundError: No module named 'torch'
```

A reinstalled tool is described again by itself. After you change the code of
an editable install, start the server again.

**The page's brand.** A package that presents the page as its own names, in
the group `typantic.brand`, a package whose folder holds `brand.json` and,
optionally, `mark.svg`:

```toml
[project.entry-points."typantic.brand"]
imgtool = "imgtool"
```

```json
{"name": "Imgtool", "accent": "#0F766E"}
```

`name`, 1 to 40 characters on one line, is what the side bar and the browser
tab show. `accent`, optional, colours the name on the light and the dark side
bar alike, so it must read on white and on near black. `mark.svg`, at most
64 KiB, is the mark beside the name and the tab's icon. The files are read
when the server starts. Where several brands are installed, the first by
entry name whose files hold is used, and the banner says why each other is
not:

```
  Brand lab not used: brand.json: accent: String should match pattern '^#[0-9a-fA-F]{6}$'
```

## 7. Where things are kept

Everything the server knows is in its store, `~/.typantic` unless `--store`
names another folder; there is no database. Each store has a server and a
port of its own.

```
~/.typantic/
  server.json     the server's process and port; the port is kept for the next start
  ai.json         the AI programs (docs/AI.md)
  projects/       a file per project
  jobs/           a folder per job, such as 20261119-001910-3c7d/
```

`projects/` and `jobs/` may each be a link of your own to a folder of your
own, for instance on another disk; the folder a link leads to is judged as the
store's own folder is (section 8). It must be a folder of its own: a link to
the store's folder, into it or above it, or to your home folder or above it,
is refused at the start. Behind a linked `jobs/`, a job's folder is named by
its real path, on the page and to AI programs. A project file or a job's record that
belongs to another account is not served: the project is listed as refused,
with its owner's name, and the job's folder is no job.

A job's folder is the tool's working folder. The server's files in it start
with `job.`: `job.settings.json` holds the settings given, `job.log` all the
job printed, `job.result.json` the result the tool returned, and `job.json`
the server's record of the job. What the tool writes, such as `resized/`,
lies beside them where its setting is a relative path. Deleting a job removes
its folder; what it wrote elsewhere stays.

## 8. When it does not start

Each refusal is one line:

| It says | Do this |
|---|---|
| `error: /home/ana/.typantic is already served by pid 28052 on login1.cluster.example at http://127.0.0.1:61000` | A server runs already: use its `Open:` line, or stop it on that machine (`kill 28052`). |
| `error: port 8867 on 127.0.0.1 is taken: Address already in use` | Give another `--port`, or none. |
| `error: /home/ana/.typantic can be written by other accounts (mode 0775, group lab); close it to them: chmod 700 /home/ana/.typantic` | Run the `chmod` it names. |
| `error: /home/ana/.typantic belongs to bob` | Serve a folder of your own with `--store`. |
| `error: /data/shared can be written by other accounts (mode 0777); close it to them: chmod go-w /data/shared` | A folder above the store is open to other accounts, who could put another store in its place: run the `chmod` where the folder is yours, else serve a store below a folder of your own with `--store`. A folder that keeps each account's files its own, as `/tmp` does, passes. |
| `error: /home/ana/.typantic/jobs is a link to /scratch/jobs, which can be written by other accounts (mode 0777); close it to them: chmod 700 /scratch/jobs` | Run the `chmod` it names. |

Where it starts with `Tools: none`, no tool is installed in the server's
environment, or none names its entry point (section 6).

## 9. Good to know

- **One person per server.** Whoever has its address acts as you: launches,
  stops and deletes your jobs and reads their files.
- **It answers on its own machine only**, at 127.0.0.1 (section 2), and only
  a request that names it so: one whose `Host` is not `127.0.0.1`,
  `localhost` or `[::1]` is refused, so a page of another site cannot reach
  it through a name it points here. The addresses of AI programs
  ([docs/AI.md](AI.md)) answer for themselves.
- **Jobs go on when the server stops**, and its next start catches up.
- **A secret is never written into a job.** The page takes no value for a
  secret setting: the job reads it from its variable where it runs, as the
  form says (`Secret: read from IMGTOOL_TOKEN where the job runs.`).
- **Give paths as absolute paths.** A relative path means a path inside the
  job's folder, and `~` is not expanded.
- **A union of two tagged unions is one choice in the form.** Its members
  are told apart by their tags; where the two unions use different tag
  settings and a value holds both, the form takes the first member that
  fits. Give such a setting one tag for all its members.
- **Tried with stand-ins.** The commands an AI program's `location_status`
  runs at Slurm, at PBS and over ssh ([docs/AI.md](AI.md), section 4) are
  tried here against stand-ins of those programs: try each entry once on your
  cluster and your ssh host. A command your site's version does not know
  answers with its own error text.
- **The store is closed to other accounts.** Only your account may write its
  folder, and the server refuses one that others can write (section 8).
