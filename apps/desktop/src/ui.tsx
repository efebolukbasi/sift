import type {
  ButtonHTMLAttributes,
  InputHTMLAttributes,
  HTMLAttributes,
  ReactNode,
} from "react";
import { useId, useRef, type ReactElement } from "react";
import * as D from "@radix-ui/react-dialog";
import * as T from "@radix-ui/react-tooltip";
import * as R from "@radix-ui/react-tabs";
import { X } from "lucide-react";
import { motion, useReducedMotion } from "framer-motion";

export const spring = { type: "spring", duration: 0.22, bounce: 0.03 } as const;
export function Button({
  className = "",
  variant = "secondary",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost";
}) {
  return (
    <button
      type="button"
      className={`button ${variant} ${className}`}
      {...props}
    />
  );
}
export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={`input ${props.className ?? ""}`} />;
}
export function Panel({
  className = "",
  ...rest
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={"panel " + className} {...rest} />;
}
export function Card({
  className = "",
  ...rest
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={"card " + className} {...rest} />;
}
export function Badge({ children }: { children: ReactNode }) {
  return <span className="badge">{children}</span>;
}
export function StatusDot({
  status = "success",
}: {
  status?: "success" | "running" | "warning" | "error" | "idle";
}) {
  return <span aria-hidden="true" className={"status-dot " + status} />;
}
export function Tooltip({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <T.Root>
      <T.Trigger asChild>{children}</T.Trigger>
      <T.Portal>
        <T.Content className="tooltip" sideOffset={6}>
          {label}
        </T.Content>
      </T.Portal>
    </T.Root>
  );
}
export const TooltipProvider = T.Provider;
export function IconButton({
  label,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <Tooltip label={label}>
      <button
        type="button"
        className="icon-button"
        aria-label={label}
        {...rest}
      >
        {children}
      </button>
    </Tooltip>
  );
}
function useDialogFocus(fallback: string) {
  const opener = useRef<HTMLElement | null>(null);
  return {
    onOpenAutoFocus: () => {
      opener.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
    },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault();
      const old = opener.current;
      const target =
        old?.isConnected && old !== document.body
          ? old
          : document.querySelector<HTMLElement>(fallback);
      target?.focus({ preventScroll: true });
    },
  };
}
export function Drawer({
  active,
  title,
  close,
  trigger,
  children,
}: {
  active: boolean;
  title: string;
  close: () => void;
  trigger: string;
  children: ReactElement;
}) {
  const focus = useDialogFocus(trigger);
  if (!active) return children;
  return (
    <D.Root
      open
      onOpenChange={(v) => {
        if (!v) close();
      }}
    >
      <D.Portal>
        <D.Overlay className="drawer-scrim" />
        <D.Title className="sr-only">{title}</D.Title>
        <D.Content asChild aria-describedby={undefined} {...focus}>
          {children}
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}
export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  afterClose,
  className = "",
}: {
  open: boolean;
  onOpenChange: (value: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
  afterClose?: () => void;
}) {
  const focus = useDialogFocus(".command-trigger");
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className="scrim" />
        <D.Content
          {...focus}
          onCloseAutoFocus={(e) => {
            focus.onCloseAutoFocus(e);
            afterClose?.();
          }}
          {...(description ? {} : { "aria-describedby": undefined })}
          className={"dialog " + className}
        >
          <D.Title
            className={className === "palette" ? "sr-only" : "dialog-title"}
          >
            {title}
          </D.Title>
          {description && <D.Description>{description}</D.Description>}
          {children}
          <D.Close asChild>
            <button
              type="button"
              className="dialog-close icon-button"
              aria-label="Close dialog"
            >
              <X />
            </button>
          </D.Close>
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}
export function Tabs({
  label = "Notebook views",
  indicator = "slide",
  value,
  onChange,
  items,
}: {
  value: string;
  onChange: (v: string) => void;
  items: { id: string; name: string; content: ReactNode }[];
  indicator?: "static" | "slide";
  label?: string;
}) {
  const reduced = useReducedMotion();
  const underlineId = useId();
  return (
    <R.Root value={value} onValueChange={onChange}>
      <R.List className="tabs" aria-label={label}>
        {items.map((i) => (
          <R.Trigger key={i.id} className="tab" value={i.id}>
            {i.name}
            {value === i.id &&
              (reduced || indicator === "static" ? (
                <span className="tab-underline" />
              ) : (
                <motion.span
                  layoutId={underlineId}
                  className="tab-underline"
                  transition={spring}
                />
              ))}
          </R.Trigger>
        ))}
      </R.List>
      {items.map((i) => (
        <R.Content key={i.id} value={i.id} className="tab-content">
          {i.content}
        </R.Content>
      ))}
    </R.Root>
  );
}
export function Mark() {
  return (
    <svg
      className="mark"
      width="24"
      height="22"
      viewBox="0 0 24 22"
      aria-hidden="true"
    >
      <g stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
        <path d="M1.5 4h21M4 8.5h16M6.5 13h11M9 17.5h6" />
      </g>
    </svg>
  );
}
export function Heading({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {children}
    </header>
  );
}
