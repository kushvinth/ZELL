import { memo } from "react";
import { drawPortrait } from "@/lib/portrait";

/** An agent's face. The ring marks the person who is selected, in every view. */
export const Portrait = memo(function Portrait({
  id,
  size = 32,
  selected = false,
}: {
  id: string;
  size?: number;
  selected?: boolean;
}) {
  return (
    <svg
      aria-hidden="true"
      className={selected ? "portrait selected-portrait" : "portrait"}
      width={size}
      height={size}
      viewBox="0 0 100 100"
      dangerouslySetInnerHTML={{ __html: drawPortrait(id) }}
    />
  );
});
