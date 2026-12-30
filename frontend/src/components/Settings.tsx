import { useEffect, useRef, useState, type ReactNode } from "react";
import { FolderOpen } from "lucide-react";
import { send, type Settings as Values } from "@/lib/api";
import { capital } from "@/lib/format";
import { openFile, openStudy } from "@/lib/files";
import { useAction, useRequest } from "@/lib/hooks";
import { useLive, useZell, type Theme } from "@/lib/store";
import { Dialog } from "./Dialog";
import { Choices, Problem, Waiting } from "./ui";

interface Models {
  provider: string;
  current_model: string;
  models: {
    name: string;
    size_bytes: number | null;
    parameters: string | null;
  }[];
}
interface Trial {
  reply: string;
  seconds: number;
  tokens_per_second: number | null;
  model: string;
}

export function Settings({ onClose }: { onClose: () => void }) {
  const [version, setVersion] = useState(0);
  const { data, error, retry } = useRequest<Values>("/api/settings", version);
  const [values, setValues] = useState<Values>();
  useEffect(() => {
    if (data) setValues(data);
  }, [data]);
  const again = () => setVersion((n) => n + 1);
  return (
    <Dialog title="Settings" onClose={onClose}>
      <div className="space-y-8">
        <Problem text={error} retry={retry} />
        {!values && !error && <Waiting>Loading settings</Waiting>}
        {values && (
          <>
            <Model values={values} onChange={again} />
            <Answering values={values} onChange={again} />
          </>
        )}
        <Look />
        <Files onClose={onClose} />
        <section>
          <h3>Where the map comes from</h3>
          <p className="meta mt-1">
            Coastlines and borders: Natural Earth, public domain, which draws
            borders as they are controlled. Provinces: Countries States Cities
            Database, ODbL 1.0. Cities: GeoNames, CC BY 4.0. Populations: World
            Bank, CC BY 4.0. The Streets map: CARTO and OpenStreetMap
            contributors.
          </p>
        </section>
      </div>
    </Dialog>
  );
}

const gigabytes = (bytes: number | null) =>
  bytes ? `${(bytes / 1e9).toFixed(1)} GB` : "";

function Model({ values, onChange }: { values: Values; onChange: () => void }) {
  const { stats, poke } = useLive();
  const health = stats?.llm;
  const download = health?.download;
  const list = useRequest<Models>(
    "/api/llm/models",
    `${download?.status}${values.model}`,
  );
  const models = list.data?.models ?? [];
  const act = useAction();
  const [trial, setTrial] = useState<Trial | null>(null);
  const [name, setName] = useState("");
  const choose = (model: string) =>
    act.run(async () => {
      setTrial(null);
      await send("PATCH", "/api/settings", { model });
      onChange();
      poke();
    });
  const test = () =>
    act.run(async () => {
      setTrial(null);
      setTrial(await send<Trial>("POST", "/api/llm/test"));
      poke();
    });
  const pull = (model: string) =>
    act.run(async () => {
      await send("POST", "/api/llm/pull", { model });
      setName("");
      poke();
    });
  const known = models.some(
    (m) => m.name === values.model || m.name === `${values.model}:latest`,
  );
  return (
    <section className="space-y-3">
      <h3>The model that plays everyone</h3>
      {health && (
        <p
          className="status"
          data-state={health.status === "healthy" ? "completed" : "failed"}
        >
          {health.status === "healthy"
            ? `Ready on ${values.server}`
            : (health.detail ?? "Not ready")}
        </p>
      )}
      {models.length ? (
        <div className="row">
          <select
            className="field"
            aria-label="Model"
            value={
              known
                ? (models.find(
                    (m) =>
                      m.name === values.model ||
                      m.name === `${values.model}:latest`,
                  )?.name ?? "")
                : values.model
            }
            disabled={act.busy}
            onChange={(e) => void choose(e.target.value)}
          >
            {!known && (
              <option value={values.model}>
                {values.model} (not on the server)
              </option>
            )}
            {models.map((m) => (
              <option key={m.name} value={m.name}>
                {[m.name, m.parameters, gigabytes(m.size_bytes)]
                  .filter(Boolean)
                  .join(" · ")}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="button"
            disabled={act.busy}
            onClick={() => void test()}
          >
            {act.busy ? "Working" : "Test"}
          </button>
        </div>
      ) : (
        <p className="meta">
          {list.loading
            ? "Asking the model server what it has"
            : `Set to ${values.model}.${list.error ? "" : " The server lists no models."}`}
        </p>
      )}
      {trial && (
        <div className="trial">
          <p className="voice">“{trial.reply}”</p>
          <p className="meta">
            {trial.model} answered in {trial.seconds} s
            {trial.tokens_per_second
              ? `, writing ${trial.tokens_per_second} tokens a second`
              : ""}
          </p>
        </div>
      )}
      <Problem
        text={
          // The line at the top already says when the server can't be reached.
          act.error || (health?.status === "unhealthy" ? "" : list.error)
        }
      />
      {values.provider === "ollama" &&
        (download?.status === "downloading" ? (
          <div>
            <progress
              value={download.percent}
              max={100}
              aria-label={`Downloading ${download.model}`}
            />
            <p className="meta mt-2">
              Downloading {download.model}, {Math.round(download.percent)}%. You
              can close this window.
            </p>
          </div>
        ) : (
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (name.trim()) void pull(name.trim());
            }}
          >
            {health?.status === "missing_model" && (
              <button
                type="button"
                className="button primary w-full"
                disabled={act.busy}
                onClick={() => void pull(values.model)}
              >
                Download {values.model}
              </button>
            )}
            <div className="row">
              <input
                className="field"
                aria-label="Name of a model to download"
                placeholder="Another model, such as qwen3:4b"
                autoComplete="off"
                spellCheck={false}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <button className="button" disabled={act.busy || !name.trim()}>
                Download
              </button>
            </div>
            {download?.status === "failed" && (
              <Problem
                text={download.error ?? `${download.model} didn’t download.`}
              />
            )}
            <p className="meta">
              Names are listed at{" "}
              <a
                className="link"
                href="https://ollama.com/library"
                target="_blank"
                rel="noreferrer"
              >
                ollama.com/library
              </a>
              .
              {stats?.hardware.ram_total_gb
                ? ` This server has ${stats.hardware.ram_total_gb} GB of memory, and a model has to fit in it.`
                : ""}
            </p>
          </form>
        ))}
    </section>
  );
}

function Setting({
  label,
  about,
  value,
  children,
}: {
  label: string;
  about: string;
  value: ReactNode;
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="between">
        <span className="font-medium">{label}</span>
        <output className="meta tabular-nums">{value}</output>
      </span>
      {children}
      <span className="meta block">{about}</span>
    </label>
  );
}

type Knob = "temperature" | "max_tokens" | "concurrency";
const KNOBS: { key: Knob; label: string; about: string; step: number }[] = [
  {
    key: "temperature",
    label: "Temperature",
    about: "Lower gives steadier answers, higher gives more varied ones.",
    step: 0.05,
  },
  {
    key: "max_tokens",
    label: "Longest answer, in tokens",
    about: "Raise it if answers come back cut off or unusable.",
    step: 50,
  },
  {
    key: "concurrency",
    label: "Answers at once",
    about: "More is faster only while the model server keeps up.",
    step: 1,
  },
];

function Answering({
  values,
  onChange,
}: {
  values: Values;
  onChange: () => void;
}) {
  const [draft, setDraft] = useState(values);
  const act = useAction();
  const { notify } = useZell();
  useEffect(() => setDraft(values), [values]);
  const changed = KNOBS.some(({ key }) => draft[key] !== values[key]);
  const usual =
    KNOBS.every(({ key }) => values[key] === values.defaults[key]) &&
    values.model === values.defaults.model;
  return (
    <section className="space-y-5">
      <h3>How it answers</h3>
      {KNOBS.map(({ key, label, about, step }) => (
        <Setting key={key} label={label} about={about} value={draft[key]}>
          <input
            type="range"
            min={values.limits[key][0]}
            max={values.limits[key][1]}
            step={step}
            value={draft[key]}
            onChange={(e) =>
              setDraft({ ...draft, [key]: e.target.valueAsNumber })
            }
          />
        </Setting>
      ))}
      <Problem text={act.error} />
      <div className="row flex-wrap">
        <button
          type="button"
          className="button primary"
          disabled={!changed || act.busy}
          onClick={() =>
            void act.run(async () => {
              await send(
                "PATCH",
                "/api/settings",
                Object.fromEntries(KNOBS.map(({ key }) => [key, draft[key]])),
              );
              onChange();
              notify(
                "Saved. New runs use it, and branches keep what their original used.",
              );
            })
          }
        >
          Save
        </button>
        {!usual && (
          <button
            type="button"
            className="tool"
            disabled={act.busy}
            onClick={() =>
              void act.run(async () => {
                await send("DELETE", "/api/settings");
                onChange();
              })
            }
          >
            Back to the defaults
          </button>
        )}
      </div>
    </section>
  );
}

function Look() {
  const { theme, setTheme } = useZell();
  const themes: Theme[] =
    theme === "blueprint" ? ["light", "dark", "blueprint"] : ["light", "dark"];
  return (
    <section>
      <h3 className="mb-3">Colours</h3>
      <Choices
        full
        label="Colours"
        value={theme}
        onChange={setTheme}
        options={themes.map((t) => [t, capital(t)] as const)}
      />
    </section>
  );
}

function Files({ onClose }: { onClose: () => void }) {
  const zell = useZell();
  const act = useAction();
  const input = useRef<HTMLInputElement>(null);
  return (
    <section className="space-y-3">
      <h3>Studies and people</h3>
      <p className="meta">
        A .zell file holds a whole study: its people, every timeline, and the
        notebook. A CSV adds people. You can also drop either one anywhere on
        the page.
      </p>
      <div className="row flex-wrap">
        <button
          type="button"
          className="button"
          disabled={act.busy}
          onClick={() => input.current?.click()}
        >
          <FolderOpen />
          {act.busy ? "Opening" : "Open a file"}
        </button>
        {zell.options?.sample_study && (
          <button
            type="button"
            className="button"
            disabled={act.busy}
            onClick={() =>
              void act
                .run(() =>
                  openStudy(zell, () => send("POST", "/api/studies/sample")),
                )
                .then((ok) => ok && onClose())
            }
          >
            Open the sample study
          </button>
        )}
      </div>
      <input
        ref={input}
        type="file"
        hidden
        accept=".zell,.csv,.tsv,.txt"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file)
            void act
              .run(() => openFile(zell, file))
              .then((ok) => ok && onClose());
        }}
      />
      <Problem text={act.error} />
    </section>
  );
}

const KEYS: [string[], string][] = [
  [["Ctrl", "K"], "Search everything"],
  [["1", "to", "5"], "Switch view"],
  [["←", "→"], "Step through the cycles"],
  [["Space"], "Play the cycles"],
  [["N"], "New study"],
  [["B"], "Branch from the cycle on screen"],
  [["Esc"], "Close the person on screen"],
  [["?"], "This list"],
];

export function Shortcuts({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Keyboard shortcuts" onClose={onClose}>
      <dl className="keys">
        {KEYS.map(([keys, about]) => (
          <div key={about}>
            <dt>
              {keys.map((k) =>
                k === "to" ? <span key={k}>to</span> : <kbd key={k}>{k}</kbd>,
              )}
            </dt>
            <dd>{about}</dd>
          </div>
        ))}
      </dl>
      <p className="meta mt-5">
        In the workbench, start with /ask, /interview or /poll. “/poll Would you
        go? | Yes | No” fills in the answers too. A few things aren’t listed
        here.
      </p>
    </Dialog>
  );
}
