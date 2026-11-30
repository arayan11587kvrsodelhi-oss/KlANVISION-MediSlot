import type { AvatarTone } from "@/types";
import { initialsOf } from "@/lib/appointments";
import { cn } from "@/utils/cn";

const TONE: Record<AvatarTone, string> = {
  blue: "bg-blue-100 text-blue-700",
  teal: "bg-teal-100 text-teal-800",
  violet: "bg-violet-100 text-violet-700",
  amber: "bg-amber-100 text-amber-800",
  rose: "bg-rose-100 text-rose-700",
};

const SIZE = {
  sm: "h-8 w-8 text-xs",
  md: "h-10 w-10 text-sm",
  lg: "h-14 w-14 text-base",
  xl: "h-20 w-20 text-xl",
};

interface AvatarProps {
  name: string;
  tone?: AvatarTone;
  size?: keyof typeof SIZE;
}

export function Avatar({ name, tone = "blue", size = "md" }: AvatarProps) {
  return (
    <span
      aria-hidden="true"
      className={cn("inline-flex shrink-0 items-center justify-center rounded-full font-semibold", TONE[tone], SIZE[size])}
    >
      {initialsOf(name)}
    </span>
  );
}
