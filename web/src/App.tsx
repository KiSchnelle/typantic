// The page's shell: the side bar with the brand, the four places, the machine,
// the tab's project, the theme, the version and the live dot; the open place, a job's
// page or a project's editor, with a band above it where the server does not
// answer, the tab is not let in, or a launch answered after its form was left
// did not start a job.

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { ended } from "./jobs.ts";
import { LateBand, useLaunches } from "./launches.tsx";
import { JobPage } from "./JobPage.tsx";
import { follow, type Asking, type Following, type Liveness } from "./live.ts";
import { JobsPlace, NewJobPlace, ProjectsPlace, ToolsPlace } from "./places.tsx";
import { ProjectPage } from "./ProjectPage.tsx";
import { keepProject, keptProject, served } from "./project.ts";
import type { Adopt } from "./projects.ts";
import { form, keep, parse, tabStorage, type Place, type Route } from "./route.ts";
import { applyTheme, browserStorage, keepTheme, keptTheme, THEMES, type Theme } from "./theme.ts";
import { Band, JobsIcon, NewJobIcon, ProjectsIcon, ToolsIcon } from "./ui.tsx";
import { named, title } from "./words.ts";
import type { DeletedJob, PageData, ProjectList, Summary, Tooled } from "./types.ts";

const PLACES: [Place, string, string, ReactNode][] = [
  ["jobs", "Jobs", "#/", <JobsIcon />],
  ["new", "New job", "#/new", <NewJobIcon />],
  ["projects", "Projects", "#/projects", <ProjectsIcon />],
  ["tools", "Tools", "#/tools", <ToolsIcon />],
];

const DOTS: Record<Liveness, [string, string]> = {
  live: ["live", "text-done"],
  reconnecting: ["reconnecting", "text-waiting"],
  silent: ["not answering", "text-waiting"],
  out: ["not let in", "text-failed"],
};

function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(window.location.hash));
  useEffect(() => {
    const storage = tabStorage();
    keep(window.location.hash, storage);
    const moved = () => {
      keep(window.location.hash, storage);
      setRoute(parse(window.location.hash));
    };
    window.addEventListener("hashchange", moved);
    return () => window.removeEventListener("hashchange", moved);
  }, []);
  return route;
}

// The tab's project, which New job's commands open their forms for: a form
// that opens makes its project the tab's, and the side bar's Project chooses
// it; the tab keeps it. While a form is open its project is the one shown, and
// choosing another changes the form's address.
function useProject(route: Route, projects: ProjectList | null) {
  const [kept, setKept] = useState(() => keptProject(tabStorage()));
  const opened = route.form;
  const own = opened?.project ?? null;
  useEffect(() => {
    if (own !== null) {
      setKept(own);
    }
  }, [own]);
  useEffect(() => keepProject(tabStorage(), kept), [kept]);
  const choose = (name: string) => {
    if (opened === null) {
      setKept(name);
    } else {
      window.location.hash = form({ ...opened, project: name });
    }
  };
  return { project: own ?? served(kept, projects), choose };
}

// What the page holds of the server: the jobs, the tools, the projects, how
// it hears from the server, how many times the server answered again after it
// did not, and how many jobs ended while the tab was hidden. The first list is
// taken without counting: a job counts once it ends after it.
function useServer() {
  const [jobs, setJobs] = useState<Summary[] | null>(null);
  const [tools, setTools] = useState<Tooled[] | null>(null);
  const [projects, setProjects] = useState<ProjectList | null>(null);
  const [liveness, setLiveness] = useState<Liveness | null>(null);
  const [returns, setReturns] = useState(0);
  const [unseen, setUnseen] = useState(0);
  const held = useRef<Summary[] | null>(null);
  // The projects as the page holds them now, for a change made to them.
  const listed = useRef<ProjectList | null>(null);
  const following = useRef<Following | null>(null);
  const shut = useRef(false);

  useEffect(() => {
    const followed = follow({
      liveness: (state) => {
        shut.current = state === "out";
        setLiveness(state);
      },
      jobs: (after) => {
        if (held.current !== null && document.visibilityState === "hidden") {
          const count = ended(held.current, after);
          setUnseen((before) => before + count);
        }
        held.current = after;
        setJobs(after);
      },
      tools: setTools,
      projects: (list) => {
        listed.current = list;
        setProjects(list);
      },
      back: () => setReturns((count) => count + 1),
    });
    following.current = followed;
    const turned = () => {
      if (document.visibilityState === "visible") {
        setUnseen(0);
      }
    };
    document.addEventListener("visibilitychange", turned);
    return () => {
      followed.stop();
      document.removeEventListener("visibilitychange", turned);
    };
  }, []);

  // A request answered 401 elsewhere on the page: the tab is not let in.
  const out = () => following.current?.out();
  // Whether the tab was found not let in.
  const isOut = () => shut.current;
  const again = () => following.current?.tools();
  // Projects the page read or wrote itself, which the loop takes as its own;
  // or a change made to the projects the page holds when it is told, as a
  // project deleted.
  const adopt: Adopt = (list) => following.current?.projects(typeof list === "function" ? list(listed.current!) : list);
  // What a job's page asks of the loop.
  const asking = useMemo<Asking>(
    () => ({
      out: () => following.current?.out(),
      missed: (name, ask) => following.current?.missed(name, ask),
      settled: (name) => following.current?.settled(name),
      shut: () => shut.current,
    }),
    [],
  );
  return { jobs, tools, projects, liveness, returns, unseen, out, isOut, again, adopt, asking };
}

export default function App({ page }: { page: PageData }) {
  const route = useRoute();
  const { jobs, tools, projects, liveness, returns, unseen, out, isOut, again, adopt, asking } = useServer();
  const { project, choose } = useProject(route, projects);
  const { launcher, sending, held, noticed, leave } = useLaunches({ out, shut: isOut, tools: again });
  // The job deleted from its page, said on Jobs until the person leaves it.
  const [deleted, setDeleted] = useState<DeletedJob | null>(null);
  const viewed = route.job;
  useEffect(() => {
    if (route.place !== "jobs" || route.job !== null) {
      setDeleted(null);
    }
    leave(route.job?.id ?? null);
  }, [route, leave]);

  useEffect(() => {
    document.title = title(page, unseen);
  }, [page, unseen]);

  return (
    <div className="flex min-h-screen flex-wrap max-sm:content-start min-[49.5rem]:flex-nowrap">
      <Side
        page={page}
        place={route.place}
        projects={projects}
        project={project}
        onChoose={choose}
        liveness={liveness}
      />
      <main className="flex min-w-0 grow-999 basis-140 flex-col gap-6 px-4 pt-8 pb-12 sm:px-10 max-sm:pb-[calc(var(--bar,0px)_+_3rem)]">
        {liveness === "out" && (
          <Band tone="refused">
            <span>
              This tab is not let in: open the <code>Open:</code> line the server printed,
              here or in another tab of this browser.
            </span>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1 text-small font-medium text-ink"
            >
              Try again
            </button>
          </Band>
        )}
        {liveness === "silent" && (
          <Band tone="waiting">
            The server does not answer: it may have stopped, or the tunnel closed. The page
            tries again by itself.
          </Band>
        )}
        {held !== null && <LateBand held={held} />}
        {route.place === "jobs" && viewed === null && (
          <>
            {deleted !== null && <DeletedBand deleted={deleted} />}
            <JobsPlace
              jobs={jobs}
              state={route.state}
              of={route.of}
              projects={projects}
              liveness={liveness}
              out={out}
            />
          </>
        )}
        {viewed !== null && (
          <JobPage
            key={viewed.id}
            id={viewed.id}
            tab={viewed.tab}
            summary={jobs?.find((each) => each.id === viewed.id)}
            liveness={liveness}
            asking={asking}
            noticed={noticed !== null && noticed.id === viewed.id ? noticed : null}
            onDeleted={(done) => {
              setDeleted(done);
              window.location.hash = "#/";
            }}
            tools={tools}
            projects={projects}
            out={out}
            launcher={launcher}
            sending={sending}
            adopt={adopt}
          />
        )}
        {route.place === "new" && (
          <NewJobPlace
            page={page}
            tools={tools}
            projects={projects}
            project={project}
            opened={route.form}
            liveness={liveness}
            out={out}
            asking={asking}
            launcher={launcher}
            sending={sending}
            adopt={adopt}
          />
        )}
        {route.place === "projects" && route.project === null && (
          <ProjectsPlace projects={projects} liveness={liveness} />
        )}
        {route.project !== null && (
          <ProjectPage
            key={route.project.name}
            name={route.project.name}
            tab={route.project.tab}
            projects={projects}
            tools={tools}
            liveness={liveness}
            out={out}
            adopt={adopt}
            asking={asking}
          />
        )}
        {route.place === "tools" && (
          <ToolsPlace
            page={page}
            tools={tools}
            liveness={liveness}
            returns={returns}
            jobs={jobs}
            out={out}
            asking={asking}
          />
        )}
      </main>
    </div>
  );
}

// A job deleted from its page: its id, why it may still run, what was left.
function DeletedBand({ deleted }: { deleted: DeletedJob }) {
  return (
    <Band tone="plain">
      <div className="flex flex-col gap-0.5">
        <span>Job {deleted.id} was deleted.</span>
        {deleted.note !== null && <span>{deleted.note}</span>}
        {deleted.left.length > 0 && <span>Left in place: {deleted.left.join(", ")}</span>}
      </div>
    </Band>
  );
}

// The side bar. From a window of 49.5rem, its basis and the place's together,
// the two stand in one row: the side bar beside the place, as high as the
// window and held in it while the page scrolls, and scrolled by itself where
// what it holds is higher. Under that it stands above the place; under 640 px
// its four places stand two by two, and it is as high as what it holds, the
// place right under it, where the page is shorter than the window too.
function Side({
  page,
  place,
  projects,
  project,
  onChoose,
  liveness,
}: {
  page: PageData;
  place: Place;
  projects: ProjectList | null;
  project: string;
  onChoose: (name: string) => void;
  liveness: Liveness | null;
}) {
  const accent = page.brand?.accent ?? undefined;
  return (
    <aside
      aria-label={named(page)}
      className="flex grow basis-58 flex-col gap-7 border-r border-line bg-side px-4 pt-5.5 pb-5 min-[49.5rem]:sticky min-[49.5rem]:top-0 min-[49.5rem]:h-dvh min-[49.5rem]:overflow-y-auto"
    >
      <a href="#/" className="flex items-center gap-2.5 px-2 py-0.5 no-underline">
        <img src={page.mark} alt="" width={24} height={24} />
        <span
          className="font-display text-brand font-semibold tracking-title text-accent"
          style={accent === undefined ? undefined : { color: accent }}
        >
          {named(page)}
        </span>
      </a>
      <nav aria-label="Places" className="flex flex-wrap gap-1">
        {PLACES.map(([each, label, href, icon]) => (
          <a
            key={each}
            href={href}
            aria-current={each === place ? "page" : undefined}
            className={
              "flex grow basis-37.5 items-center gap-2.5 rounded-control px-3 py-2.25 no-underline max-sm:basis-2/5 " +
              (each === place
                ? "bg-accent-soft font-semibold text-accent-strong"
                : "font-medium text-ink-soft")
            }
          >
            {icon}
            {label}
          </a>
        ))}
      </nav>
      <div className="mt-auto flex flex-col gap-3 rounded-box border border-line bg-sunk p-3.5 text-label text-ink-muted">
        <p className="m-0 flex items-center justify-between gap-2">
          Machine
          <code className="min-w-0 text-right font-mono text-small text-ink-strong">
            {page.machine}
          </code>
        </p>
        {projects !== null && (
          <SideProject
            names={Object.keys(projects.projects)}
            project={project}
            onChoose={onChoose}
          />
        )}
        <SideTheme />
        <p className="m-0">{page.brand === null ? page.version : `${page.name} ${page.version}`}</p>
        {liveness !== null && (
          <span className={`flex items-center gap-1.5 ${DOTS[liveness][1]}`}>
            <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
              <circle cx="5" cy="5" r="4" fill="currentColor" />
            </svg>
            {DOTS[liveness][0]}
          </span>
        )}
      </div>
    </aside>
  );
}

// The side bar's Project: a select of the served projects that shows the
// tab's project, or nothing where the open form names a project not served.
function SideProject({
  names,
  project,
  onChoose,
}: {
  names: string[];
  project: string;
  onChoose: (name: string) => void;
}) {
  const id = useId();
  const known = names.includes(project);
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id}>Project</label>
      <div className="relative">
        <select
          id={id}
          value={known ? project : ""}
          onChange={(event) => onChoose(event.target.value)}
          className="w-full appearance-none rounded-control border border-line-strong bg-field py-1.75 pr-7.5 pl-2.5 text-small font-medium text-ink-strong"
        >
          {!known && <option value="" disabled />}
          {names.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
        <svg
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
          className="pointer-events-none absolute top-1/2 right-2.5 -mt-1.75"
        >
          <path d="M6 9l6 6 6-6" />
        </svg>
      </div>
    </div>
  );
}

// The side bar's Theme: System, Light or Dark, three radios that stand as one
// row, the one that holds marked; arrows move between them. The browser keeps
// the choice for the page, and the root takes it at once.
function SideTheme() {
  const [theme, setTheme] = useState<Theme>(() => keptTheme(browserStorage()));
  const name = useId();
  const choose = (chosen: Theme) => {
    setTheme(chosen);
    keepTheme(browserStorage(), chosen);
    applyTheme(document.documentElement, chosen);
  };
  return (
    <fieldset className="m-0 flex min-w-0 flex-col gap-1 border-0 p-0">
      <legend className="mb-1 p-0">Theme</legend>
      <div className="flex rounded-control border border-line-strong bg-field p-0.5">
        {THEMES.map(([each, label]) => (
          <label
            key={each}
            className={
              "flex-1 cursor-pointer rounded-[6px] px-1.5 py-1 text-center text-small has-focus-visible:outline-2 has-focus-visible:outline-accent " +
              (each === theme ? "bg-accent-soft font-semibold text-accent-strong" : "font-medium text-ink-soft")
            }
          >
            <input
              type="radio"
              name={name}
              value={each}
              checked={each === theme}
              onChange={() => choose(each)}
              className="sr-only"
            />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
