import { useEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

export function Dialog({
  title,
  children,
  onClose,
  wide = false,
  bare = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
  /** Leave out the heading. The title still names the window. */
  bare?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    const opener = document.activeElement as HTMLElement | null;
    el.showModal();
    // The window itself, or the browser would pick the close button.
    if (!bare) el.focus();
    return () => {
      el.close();
      opener?.focus?.();
    };
  }, [bare]);
  return (
    <dialog
      ref={ref}
      tabIndex={-1}
      aria-label={title}
      className={bare ? "bare" : wide ? "wide" : undefined}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      {bare ? (
        children
      ) : (
        <>
          <div className="dialog-head">
            <h2>{title}</h2>
            <button
              type="button"
              className="tool"
              aria-label="Close"
              onClick={onClose}
            >
              <X />
            </button>
          </div>
          <div className="dialog-body">{children}</div>
        </>
      )}
    </dialog>
  );
}
