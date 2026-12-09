"use client";

import type { ReactNode } from "react";
import { useEffect, useId, useRef } from "react";

export type DrawerSize = "sm" | "md" | "lg";

type SideDrawerProps = {
  open: boolean;
  onClose: () => void;
  title: string;
  eyebrow?: string;
  subtitle?: string;
  badge?: ReactNode;
  footer?: ReactNode;
  size?: DrawerSize;
  busy?: boolean;
  children: ReactNode;
};

/**
 * Unified right-aligned slide-over drawer built on native `<dialog>`.
 *
 * - Native top-layer stacking lets `ReasonDialog` open cleanly on top of any drawer.
 * - Internal `.side-drawer-body` scrolls independently, compatible with macOS WKWebView's
 *   locked outer viewport (`html/body { overflow: hidden }`).
 * - Locks Escape and backdrop dismissal while `busy` is true so in-flight governance
 *   mutations cannot be silently dismissed.
 */
export function SideDrawer(props: SideDrawerProps) {
  if (!props.open) return null;
  return <SideDrawerDialog {...props} />;
}

function SideDrawerDialog({
  onClose,
  title,
  eyebrow,
  subtitle,
  badge,
  footer,
  size = "md",
  busy = false,
  children,
}: SideDrawerProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const node = ref.current;
    if (node && !node.open) node.showModal();
    return () => {
      if (node?.open) node.close();
    };
  }, []);

  return (
    <dialog
      ref={ref}
      className={`side-drawer side-drawer-${size}`}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onClose();
      }}
      onClick={(event) => {
        if (event.target === ref.current && !busy) onClose();
      }}
    >
      <header className="side-drawer-header">
        <div className="side-drawer-heading">
          {eyebrow && <div className="eyebrow">{eyebrow}</div>}
          <div className="side-drawer-title-row">
            <h2 id={titleId}>{title}</h2>
            {badge}
          </div>
          {subtitle && <p className="side-drawer-subtitle">{subtitle}</p>}
        </div>
        <button
          type="button"
          className="icon-button"
          aria-label="关闭抽屉"
          disabled={busy}
          onClick={onClose}
        >
          ×
        </button>
      </header>
      <div className="side-drawer-body">{children}</div>
      {footer && <footer className="side-drawer-footer">{footer}</footer>}
    </dialog>
  );
}
