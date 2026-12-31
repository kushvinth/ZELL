import type { ReactNode } from "react";
import { Dialog } from "radix-ui";
import { X } from "lucide-react";

/** A panel beside the view where there is room, and a sheet over it where there isn't. */
export function Side({
  side,
  title,
  docked,
  open,
  onClose,
  actions,
  children,
}: {
  side: "left" | "right";
  title: string;
  docked: boolean;
  open: boolean;
  onClose?: () => void;
  actions?: ReactNode;
  children: ReactNode;
}) {
  if (!open) return null;
  const close = (
    <button type="button" className="tool" aria-label="Close" onClick={onClose}>
      <X />
    </button>
  );
  if (docked)
    return (
      <aside className="rail docked" data-side={side} aria-label={title}>
        <div className="rail-head">
          <h2 className="truncate">{title}</h2>
          <div className="row gap-0">
            {actions}
            {onClose && close}
          </div>
        </div>
        {children}
      </aside>
    );
  return (
    <Dialog.Root open onOpenChange={(next) => !next && onClose?.()}>
      <Dialog.Portal>
        <Dialog.Overlay className="sheet-back" />
        <Dialog.Content
          className="rail sheet"
          data-side={side}
          aria-describedby={undefined}
        >
          <div className="rail-head">
            <Dialog.Title className="truncate">{title}</Dialog.Title>
            <div className="row gap-0">
              {actions}
              {close}
            </div>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
