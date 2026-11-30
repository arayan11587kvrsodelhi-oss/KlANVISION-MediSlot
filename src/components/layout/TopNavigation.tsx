import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { LogOut, Menu, X } from "lucide-react";
import { ROLE_LABEL } from "@/config/navigation";
import { useAuth, resetSession } from "@/hooks/useAuth";
import { useToast } from "@/context/ToastContext";
import { api } from "@/services/api";
import { Avatar } from "@/components/ui/Avatar";
import { buttonClasses } from "@/components/ui/Button";
import { Logo } from "./Logo";
import { RoleSwitcher } from "./RoleSwitcher";

interface TopNavigationProps {
  variant: "public" | "app";
  onMenuClick?: () => void;
}

const PUBLIC_LINKS = [
  { to: "/doctors", label: "Find a Doctor", state: undefined },
  { to: "/", label: "How it works", state: { scrollTo: "how-it-works" } },
  { to: "/register?role=doctor", label: "For Doctors", state: undefined },
];

export function TopNavigation({ variant, onMenuClick }: TopNavigationProps) {
  const { user } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);

  const handleSignOut = async () => {
    try {
      await api.logout();
      resetSession();
      navigate("/login");
    } catch (err) {
      // Do not pretend the session ended when the server rejected the request.
      toast(err instanceof Error ? err.message : "Sign out failed. Please try again.", "error");
    }
  };

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-white">
      <div className="mx-auto flex h-16 max-w-7xl items-center gap-3 px-4 sm:px-6">
        {variant === "app" && (
          <button
            type="button"
            onClick={onMenuClick}
            aria-label="Open navigation menu"
            className="-ml-2 rounded-lg p-2 text-ink hover:bg-slate-100 md:hidden"
          >
            <Menu className="h-5 w-5" aria-hidden="true" />
          </button>
        )}
        <Link to="/" aria-label="MediSlot home" className="rounded-lg">
          <Logo />
        </Link>

        {variant === "public" && (
          <nav aria-label="Main" className="ml-8 hidden items-center gap-1 md:flex">
            {PUBLIC_LINKS.map((link) => (
              <Link
                key={link.label}
                to={link.to}
                state={link.state}
                className="rounded-lg px-3 py-2 text-sm font-medium text-muted hover:bg-slate-100 hover:text-ink"
              >
                {link.label}
              </Link>
            ))}
          </nav>
        )}

        <div className="ml-auto flex items-center gap-2 sm:gap-3">
          <RoleSwitcher />

          {!user && variant === "public" && (
            <>
              <Link
                to="/login"
                className="hidden rounded-xl px-3 py-2 text-sm font-semibold text-ink hover:bg-slate-100 sm:inline-flex"
              >
                Sign in
              </Link>
              <Link
                to="/register"
                className={buttonClasses("primary", "sm")}
              >
                Get started
              </Link>
            </>
          )}

          {user && (
            <div className="flex items-center gap-2 border-l border-line pl-3">
              <div className="hidden items-center gap-2.5 sm:flex">
                <Avatar name={user.name} size="sm" />
                <div className="leading-tight">
                  <p className="text-sm font-semibold text-ink">{user.name}</p>
                  <p className="text-xs text-muted">{ROLE_LABEL[user.role]}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={handleSignOut}
                aria-label="Sign out"
                title="Sign out"
                className="rounded-xl p-2 text-muted hover:bg-slate-100 hover:text-ink"
              >
                <LogOut className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
          )}

          {variant === "public" && (
            <button
              type="button"
              onClick={() => setMenuOpen((o) => !o)}
              aria-label={menuOpen ? "Close menu" : "Open menu"}
              aria-expanded={menuOpen}
              className="rounded-lg p-2 text-ink hover:bg-slate-100 md:hidden"
            >
              {menuOpen ? <X className="h-5 w-5" aria-hidden="true" /> : <Menu className="h-5 w-5" aria-hidden="true" />}
            </button>
          )}
        </div>
      </div>
    </header>
  );
}