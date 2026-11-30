
import { NavLink } from "react-router-dom";
import {
  ChevronsLeft,
  ChevronsRight,
  X,
} from "lucide-react";
import type { NavItem } from "@/config/navigation";
import { cn } from "@/utils/cn";
import { Logo } from "./Logo";

interface SidebarProps {
  items: NavItem[];
  collapsed: boolean;
  open: boolean;
  onToggleCollapse: () => void;
  onClose: () => void;
}

export function Sidebar({
  items = [],
  collapsed,
  open,
  onToggleCollapse,
  onClose,
}: SidebarProps) {
  const safeItems = Array.isArray(items) ? items : [];

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-30 bg-slate-900/30 md:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}

      <aside
        aria-label="Primary navigation"
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-72 flex-col border-r border-line bg-white transition-[transform,width] duration-200 md:sticky md:top-0 md:h-screen md:translate-x-0",
          collapsed ? "md:w-20" : "md:w-64",
          open ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="flex h-16 items-center justify-between border-b border-line px-5">
          <Logo collapsedOnDesktop={collapsed} />

          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation menu"
            className="rounded-lg p-2 text-muted hover:bg-slate-100 md:hidden"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-3">
          {safeItems.map((item) => {
            const Icon = item.icon;

            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={onClose}
                title={collapsed ? item.label : undefined}
                className={({ isActive }) =>
                  cn(
                    "flex h-11 items-center gap-3 rounded-xl px-3 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-primary-soft text-primary"
                      : "text-slate-600 hover:bg-slate-100 hover:text-ink",
                    collapsed && "md:justify-center md:px-0"
                  )
                }
              >
                <Icon
                  className="h-5 w-5 shrink-0"
                  aria-hidden="true"
                />

                <span className={cn(collapsed && "md:sr-only")}>
                  {item.label}
                </span>
              </NavLink>
            );
          })}
        </nav>

        <div className="space-y-3 border-t border-line p-3">
          {!collapsed && (
            <p className="rounded-xl bg-slate-50 px-3 py-2.5 text-xs leading-relaxed text-muted">
              <span className="font-semibold text-ink">
                Demo environment.
              </span>{" "}
              Sample data only.
            </p>
          )}

          <button
            type="button"
            onClick={onToggleCollapse}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="hidden h-10 w-full items-center gap-2 rounded-xl px-3 text-sm font-medium text-muted hover:bg-slate-100 hover:text-ink md:flex"
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? (
              <ChevronsRight className="h-5 w-5" aria-hidden="true" />
            ) : (
              <ChevronsLeft className="h-5 w-5" aria-hidden="true" />
            )}

            <span className={cn(collapsed && "sr-only")}>
              Collapse
            </span>
          </button>
        </div>
      </aside>
    </>
  );
}
