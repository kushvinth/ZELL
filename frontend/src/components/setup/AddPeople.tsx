import { useRef, useState } from "react";
import { Dices, Upload } from "lucide-react";
import { save, send, type Agent } from "@/lib/api";
import { count } from "@/lib/format";
import { openFile, welcome } from "@/lib/files";
import { useAction, useStored } from "@/lib/hooks";
import { useLive, useZell } from "@/lib/store";
import { Choices, Pick, Problem } from "../ui";

interface Sample {
  count: number;
  countries: string[];
  roles: string[];
  min_age: number;
  max_age: number;
  write_personas: boolean;
}
const BLANK: Sample = {
  count: 24,
  countries: [],
  roles: [],
  min_age: 18,
  max_age: 85,
  write_personas: true,
};
const some = <T,>(list: T[], most: number) =>
  [...list]
    .sort(() => Math.random() - 0.5)
    .slice(0, 1 + Math.floor(Math.random() * most));

export function AddPeople({ onAdded }: { onAdded: () => void }) {
  const zell = useZell();
  const { options, agents, notify } = zell;
  const { poke } = useLive();
  const [how, setHow] = useState<"sample" | "describe" | "import">("sample");
  const [sample, setSample] = useStored<Sample>("zell-sample", BLANK);
  const [text, setText] = useState("");
  const act = useAction();
  const input = useRef<HTMLInputElement>(null);
  const set = (patch: Partial<Sample>) => setSample({ ...sample, ...patch });
  const room = (options?.max_population ?? 0) - agents.length;
  const ages = sample.min_age <= sample.max_age;

  const add = () =>
    act.run(async () => {
      const reply = await send<{ agents: Agent[] }>(
        "POST",
        "/api/population",
        sample,
      );
      poke();
      await welcome(zell, reply.agents);
      onAdded();
    });
  const read = () =>
    act.run(async () => {
      const found = await send<Omit<Sample, "write_personas">>(
        "POST",
        "/api/population/describe",
        { text },
      );
      set(found);
      setHow("sample");
      notify("Filled in from your description. Check it, then add them.");
    });
  const open = (file?: File) =>
    file &&
    act.run(async () => {
      await openFile(zell, file, sample.write_personas);
      poke();
      onAdded();
    });

  return (
    <div className="space-y-3">
      <Choices
        full
        label="How to add people"
        value={how}
        onChange={(next) => {
          act.clear();
          setHow(next);
        }}
        options={[
          ["sample", "Sample"],
          ["describe", "Describe"],
          ["import", "Import"],
        ]}
      />
      {how === "sample" && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            void add();
          }}
        >
          <div className="grid grid-cols-3 gap-3">
            <label>
              <span className="label">People</span>
              <input
                className="field"
                type="number"
                inputMode="numeric"
                required
                min={1}
                max={Math.max(1, room)}
                value={sample.count || ""}
                onChange={(e) => set({ count: e.target.valueAsNumber || 0 })}
              />
            </label>
            <label>
              <span className="label">From age</span>
              <input
                className="field"
                type="number"
                inputMode="numeric"
                required
                min={18}
                max={100}
                value={sample.min_age || ""}
                onChange={(e) => set({ min_age: e.target.valueAsNumber || 0 })}
              />
            </label>
            <label>
              <span className="label">To age</span>
              <input
                className="field"
                type="number"
                inputMode="numeric"
                required
                min={18}
                max={100}
                value={sample.max_age || ""}
                onChange={(e) => set({ max_age: e.target.valueAsNumber || 0 })}
              />
            </label>
          </div>
          <Pick
            label="Where they live"
            all={options?.countries ?? []}
            value={sample.countries}
            empty="Anywhere, by population"
            onChange={(countries) => set({ countries })}
          />
          <Pick
            label="What they do"
            all={options?.roles ?? []}
            value={sample.roles}
            empty="Any occupation"
            onChange={(roles) => set({ roles })}
          />
          <label className="row items-start">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={sample.write_personas}
              onChange={(e) => set({ write_personas: e.target.checked })}
            />
            <span>
              Write a persona for each
              <span className="meta block">
                More varied answers. One model call per person, in the
                background.
              </span>
            </span>
          </label>
          <div className="row">
            <button
              className="button primary flex-1"
              disabled={act.busy || !ages || room < 1}
            >
              {act.busy
                ? "Adding"
                : `Add ${count(sample.count || 0, "person", "people")}`}
            </button>
            <button
              type="button"
              className="button"
              aria-label="Fill in at random"
              title="Fill in at random"
              onClick={() => {
                const from = 18 + Math.floor(Math.random() * 40);
                set({
                  count: 6 + Math.floor(Math.random() * 30),
                  countries: some(options?.countries ?? [], 5),
                  roles:
                    Math.random() < 0.5 ? [] : some(options?.roles ?? [], 4),
                  min_age: from,
                  max_age: Math.min(
                    100,
                    from + 12 + Math.floor(Math.random() * 35),
                  ),
                });
              }}
            >
              <Dices />
            </button>
          </div>
          {!ages && (
            <p className="meta">The first age has to be the lower one.</p>
          )}
          {room < 1 && (
            <p className="meta">
              This server holds {options?.max_population.toLocaleString()}{" "}
              people at most.
            </p>
          )}
        </form>
      )}
      {how === "describe" && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            void read();
          }}
        >
          <textarea
            className="field"
            rows={4}
            required
            minLength={3}
            maxLength={600}
            aria-label="Describe the people"
            placeholder="30 night-shift nurses and bus drivers in Kenya and Ghana, mostly under 45"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <button className="button primary w-full" disabled={act.busy}>
            {act.busy ? "Reading" : "Turn into a sample"}
          </button>
          <p className="meta">
            The model fills in the sample form. Nobody is added until you
            confirm it.
          </p>
        </form>
      )}
      {how === "import" && (
        <div className="space-y-3">
          <button
            type="button"
            className="dropzone"
            disabled={act.busy}
            onClick={() => input.current?.click()}
          >
            <Upload />
            {act.busy
              ? "Reading the file"
              : "Choose a CSV, or drop it anywhere"}
          </button>
          <input
            ref={input}
            type="file"
            hidden
            accept=".csv,.tsv,.txt,text/csv"
            onChange={(e) => {
              void open(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <p className="meta">
            One person per row. ZELL reads name, age, role, country, city,
            ethnicity, latitude and longitude, and keeps any other column as
            part of the persona.{" "}
            <button
              type="button"
              className="link"
              onClick={() =>
                save(
                  "zell-people.csv",
                  "name,age,role,country,city,household,voted\nAmara Obi,34,Nurse,Nigeria,Lagos,Two children,Yes\nJonas Berg,58,Bus driver,Sweden,Malmö,Lives alone,No\n",
                  "text/csv",
                )
              }
            >
              Save an example
            </button>
          </p>
        </div>
      )}
      <Problem text={act.error} />
    </div>
  );
}
