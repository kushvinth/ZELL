import { send } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { openStudy } from "@/lib/files";
import { useZell } from "@/lib/store";
import { drawPortrait } from "@/lib/portrait";
import { Problem } from "./ui";

/** Two timelines that part, drawn with the same dots every view uses. */
export function Fork({ className }: { className?: string }) {
  const shared = [28, 88, 148];
  const after = [226, 286];
  const face = (id: string, x: number, y: number) => (
    <g clipPath={`url(#face-${y})`}>
      <clipPath id={`face-${y}`}>
        <circle cx={x} cy={y} r="20" />
      </clipPath>
      <svg
        x={x - 20}
        y={y - 20}
        width="40"
        height="40"
        viewBox="0 0 100 100"
        dangerouslySetInnerHTML={{ __html: drawPortrait(id) }}
      />
    </g>
  );
  return (
    <svg
      viewBox="0 0 368 148"
      className={className}
      role="img"
      aria-label="One timeline that splits in two after its third cycle"
    >
      <g fill="none" strokeWidth="2.5">
        <path d="M28 74H148" stroke="var(--mid)" />
        <path d="M148 74C190 74 184 36 226 36H336" stroke="var(--changed)" />
        <path
          d="M148 74C190 74 184 112 226 112H336"
          stroke="var(--unchanged)"
        />
      </g>
      {shared.map((x) => (
        <circle
          key={x}
          cx={x}
          cy="74"
          r="7"
          fill="var(--mid)"
          stroke="hsl(var(--card))"
          strokeWidth="3"
        />
      ))}
      {after.map((x) => (
        <g key={x} stroke="hsl(var(--card))" strokeWidth="3">
          <circle cx={x} cy="36" r="7" fill="var(--changed)" />
          <circle cx={x} cy="112" r="7" fill="var(--unchanged)" />
        </g>
      ))}
      <circle
        cx="148"
        cy="74"
        r="12"
        fill="none"
        stroke="hsl(var(--primary))"
        strokeWidth="2"
      />
      <g stroke="hsl(var(--card))">
        <circle cx="336" cy="36" r="23" fill="hsl(var(--card))" />
        <circle cx="336" cy="112" r="23" fill="hsl(var(--card))" />
      </g>
      {face("zell-first-guest", 336, 36)}
      {face("zell-first-guest", 336, 112)}
    </svg>
  );
}

export function Welcome() {
  const zell = useZell();
  const { options, setDrawer } = zell;
  const { busy, error, run } = useAction();
  const sample = options?.sample_study;
  return (
    <div className="welcome">
      <section className="floating">
        <Fork className="w-full max-w-[368px]" />
        <h1>Run a society twice. Change one thing.</h1>
        <p className="text-muted-foreground">
          Give a population an event and read what each person does, cycle by
          cycle. Then branch from any cycle, change one thing, and compare the
          same people in both timelines. ZELL also reruns the unchanged one, so
          you can tell a real effect from chance.
        </p>
        <div className="row flex-wrap">
          {sample && (
            <button
              type="button"
              className="button primary"
              disabled={busy}
              onClick={() =>
                run(() =>
                  openStudy(zell, () => send("POST", "/api/studies/sample")),
                )
              }
            >
              {busy ? "Opening" : "Open the sample study"}
            </button>
          )}
          <button
            type="button"
            className={sample ? "button" : "button primary"}
            onClick={() => setDrawer("study")}
          >
            {sample ? "Start your own" : "Start a study"}
          </button>
        </div>
        <Problem text={error} />
      </section>
    </div>
  );
}
