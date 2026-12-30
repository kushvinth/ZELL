import type { ReactNode } from "react";
import { Download } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { API_BASE, download, runPath, type Run } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { useZell } from "@/lib/store";

const REPORTS = [
  ["pdf", "PDF report"],
  ["html", "Web page"],
  ["tex", "LaTeX source"],
  ["md", "Markdown"],
] as const;

type Format = readonly [id: string, label: string];

/** Files the server builds. `path` is the export address, up to its format. */
export function SaveMenu({
  path,
  data,
  quiet = false,
  children,
}: {
  path: string;
  /** The same thing as data, after the reports. */
  data: readonly Format[];
  quiet?: boolean;
  children?: ReactNode;
}) {
  const { notify } = useZell();
  const act = useAction();
  const save = (format: string) =>
    act.run(async () => {
      try {
        notify(`Saved ${await download(`${path}format=${format}`)}.`);
      } catch (e) {
        notify((e as Error).message, { bad: true });
      }
    });
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger
        className={quiet ? "tool" : "button small"}
        disabled={act.busy}
        aria-label="Export"
        title="Export"
      >
        <Download />
        {!quiet && (act.busy ? "Preparing" : "Export")}
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          className="floating menu"
          align="end"
          sideOffset={4}
          collisionPadding={12}
        >
          {[...REPORTS, ...data].map(([format, label]) => (
            <DropdownMenu.Item key={format} onSelect={() => void save(format)}>
              {label}
              <span className="meta ml-auto">.{format}</span>
            </DropdownMenu.Item>
          ))}
          {children && <DropdownMenu.Separator />}
          {children}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

export function ExportMenu({ run }: { run: Run }) {
  const { notify, runs } = useZell();
  const several =
    !!run.parent_run_id || runs.some((r) => r.parent_run_id === run.run_id);
  const pandas = async () => {
    const from = API_BASE || location.origin;
    const code = `import pandas as pd\n\nanswers = pd.read_csv("${from}${runPath(run.run_id)}/export?format=csv")\nanswers.groupby([${several ? '"timeline", "study_arm", ' : ""}"cycle"])[["leaving", "mood"]].mean()`;
    try {
      await navigator.clipboard.writeText(code);
      notify("Copied. Paste it into a notebook on this computer.");
    } catch {
      notify("The browser didn’t allow copying. Save the CSV instead.", {
        bad: true,
      });
    }
  };
  return (
    <SaveMenu
      path={`${runPath(run.run_id)}/export?`}
      data={[
        ["csv", "Answers as CSV"],
        ["jsonl", "Answers as JSON Lines"],
        ["zell", "Study file to share"],
      ]}
    >
      <DropdownMenu.Item onSelect={() => void pandas()}>
        Copy as pandas code
      </DropdownMenu.Item>
    </SaveMenu>
  );
}
