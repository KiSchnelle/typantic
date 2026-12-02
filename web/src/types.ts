// Written by scripts/gen_types.py from the server's typed answers; do not edit.
// After a change to an answer, run: uv run python scripts/gen_types.py

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };

export const STATES = ["queued", "running", "done", "stopped", "failed"] as const;
export type State = (typeof STATES)[number];

export const MARKS = ["destructive", "service", "hidden", "file_only"] as const;
export type Mark = (typeof MARKS)[number];

export type AiProgram = {
  name: string;
  per_minute: number;
  at_once: number;
  added: string;
  key: string;
};

export type AiProgramList = {
  programs: AiProgram[];
};

export type AiProgramRemoved = {
  removed: string;
  said: string;
};

export type Brand = {
  name: string;
  accent: string | null;
};

export type DeletedJob = {
  id: string;
  left: string[];
  note: string | null;
};

export type Entry = {
  name: string;
  kind: "folder" | "file" | "other";
  size: number | null;
  modified: string | null;
};

export type JobDeleted = {
  id: string;
};

export type Summary = {
  id: string;
  run: number;
  name: string | null;
  project: string;
  app: string;
  words: string[];
  marks: string[];
  location: JsonValue;
  kind: string;
  scheduler_id: string | null;
  state: State;
  message: string;
  launched: string;
  by: string | null;
  ended: string | null;
  log_size: number;
  stop_asked: boolean;
};

export type JobList = {
  jobs: Summary[];
};

export type FinalState = {
  name: "done" | "stopped" | "failed";
  message: string;
  at: string;
};

export type JobRecord = {
  format: 1;
  id: string;
  run: number;
  key: string;
  by: string | null;
  name: string | null;
  project: string;
  app: string;
  words: string[];
  version: string | null;
  marks: string[];
  location: { [key: string]: JsonValue };
  outputs: { [key: string]: string };
  launched: string;
  scheduler_id: string | null;
  state: FinalState | null;
};

export type Place = {
  place: string;
  path: string;
};

export type JobPage = {
  job: Summary;
  record: JobRecord;
  settings: JsonValue;
  status: string[];
  result: JsonValue;
  places: Place[];
};

export type Notice = {
  path: (string | number)[];
  control: (string | number)[];
  message: string;
};

export type Launched = {
  job: Summary;
  existing: boolean;
  notices: Notice[];
};

export type Listing = {
  place: string;
  path: string;
  folder: boolean;
  entries: Entry[];
  total: number;
  cut: boolean;
};

export type LogPiece = {
  run: number;
  from: number;
  offset: number;
  size: number;
  text: string;
};

export type MachineListing = {
  path: string;
  parent: string | null;
  file: string | null;
  entries: Entry[];
  total: number;
  cut: boolean;
};

export type PageData = {
  name: string;
  version: string;
  group: string;
  machine: string;
  brand: Brand | null;
  mark: string;
  port: number;
  ai_able: string[];
};

export type Passed = {
  ok: true;
  notices: Notice[];
};

export type Problem = {
  path: (string | number)[];
  kind: string;
  message: string;
};

export type Problems = {
  ok: false;
  problems: Problem[];
};

export type ProjectDeleted = {
  deleted: string;
};

export type Local = {
  kind: "local";
  setup: string[];
};

export type Ssh = {
  kind: "ssh";
  host: string;
  setup: string[];
};

export type Container = {
  kind: "container";
  engine: "docker" | "podman" | "apptainer";
  image: string;
};

export type Slurm = {
  kind: "slurm";
  partition: string | null;
  cpus: number | null;
  gpus: number | null;
  mem: string | null;
  time_minutes: number | null;
  extra: string[];
  setup: string[];
};

export type Pbs = {
  kind: "pbs";
  partition: string | null;
  cpus: number | null;
  gpus: number | null;
  mem: string | null;
  time_minutes: number | null;
  extra: string[];
  setup: string[];
};

export type Location = Local | Ssh | Container | Slurm | Pbs;

export type Project = {
  format: 1;
  roots: string[];
  locations: { [key: string]: Location };
  defaults: { [key: string]: { [key: string]: JsonValue } };
  ai_destructive: boolean;
};

export type ProjectList = {
  projects: { [key: string]: Project };
  refused: { [key: string]: string };
  kinds: { [key: string]: { [key: string]: JsonValue } };
};

export type Replaced = {
  kind: "run" | "file" | "folder" | "job";
  setting: string | null;
  path: string;
  said: string;
};

export type Refused = {
  error: string;
  problems?: Problem[];
  replaced?: Replaced[];
};

export type SchemaNode = { [key: string]: unknown };

export type Key = string | (string | number)[];

export type Value = string | number | boolean | null;

export type Hinted = {
  positional: boolean;
  short: string | null;
  flag: string | null;
  envvar: string | null;
  group: string | null;
};

export type Setting = {
  keys: Key[];
  required: boolean;
  secret: boolean;
  settable: boolean;
  why: string | null;
  applies_when: { [key: string]: Value[] }[] | null;
  output: boolean;
  hint: Hinted | null;
  group: string | null;
  settings: { [key: string]: Setting } | null;
  whole: string | null;
};

export type Description = {
  version: number;
  root: boolean;
  schema: SchemaNode;
  settings: { [key: string]: Setting };
};

export type Row = {
  words: string[];
  help: string;
  marks: string[];
  description?: Description;
  error?: string;
};

export type Saved = {
  name: string;
  project: Project;
};

export type Stopped = {
  job: Summary;
  sent: boolean;
};

export type Tooled = {
  name: string;
  distribution: string;
  program: string | null;
  version: string | null;
  error: string | null;
  commands: Row[];
};

export type ToolList = {
  tools: Tooled[];
};
