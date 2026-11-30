import { cn } from "@/utils/cn";

interface LogoProps {
  /** Hide the wordmark on desktop when the sidebar is collapsed. */
  collapsedOnDesktop?: boolean;
  className?: string;
}

export function Logo({ collapsedOnDesktop = false, className }: LogoProps) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <svg viewBox="0 0 32 32" className="h-8 w-8 shrink-0" aria-hidden="true">
        <rect width="32" height="32" rx="9" fill="#2563EB" />
        <path d="M16 8.5v15M8.5 16h15" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" />
        <circle cx="24.5" cy="7.5" r="3.5" fill="#0D9488" stroke="#fff" strokeWidth="1.5" />
      </svg>
      <span className={cn("text-lg font-bold tracking-tight text-ink", collapsedOnDesktop && "md:hidden")}>MediSlot</span>
    </span>
  );
}
