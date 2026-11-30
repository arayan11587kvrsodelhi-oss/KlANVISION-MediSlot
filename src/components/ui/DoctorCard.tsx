import { Link } from "react-router-dom";
import { Briefcase, Languages, MapPin, Star } from "lucide-react";
import type { DoctorListItem } from "@/types";
import { formatRelativeDay, formatTime } from "@/lib/date";
import { Avatar } from "./Avatar";
import { buttonClasses } from "./Button";

export function DoctorCard({ item }: { item: DoctorListItem }) {
  const { doctor: d, nextAvailable } = item;
  return (
    <article className="flex flex-col rounded-2xl border border-line bg-white p-5 shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-blue-200 hover:shadow-md motion-reduce:transform-none">
      <div className="flex items-start gap-4">
        <Avatar name={d.name} tone={d.tone} size="lg" />
        <div className="min-w-0">
          <h3 className="truncate text-base font-semibold text-ink">{d.name}</h3>
          <p className="text-sm font-medium text-primary">{d.specialization}</p>
          <p className="mt-1 flex items-center gap-1 text-sm text-muted">
            <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" aria-hidden="true" />
            {d.reviewCount > 0 ? (
              <>
                <span className="font-medium text-ink">{d.rating.toFixed(1)}</span> · {d.reviewCount} reviews
              </>
            ) : (
              "New sample profile"
            )}
          </p>
        </div>
      </div>

      <dl className="mt-5 grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
        <div className="flex items-start gap-2">
          <Briefcase className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
          <div>
            <dt className="text-xs text-muted">Experience</dt>
            <dd className="font-medium text-ink">{d.experienceYears} years</dd>
          </div>
        </div>
        <div className="flex items-start gap-2">
          <Languages className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
          <div>
            <dt className="text-xs text-muted">Languages</dt>
            <dd className="font-medium text-ink">{d.languages.length > 0 ? d.languages.join(", ") : "Not specified"}</dd>
          </div>
        </div>
        <div className="col-span-2 flex items-start gap-2">
          <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
          <div className="min-w-0">
            <dt className="text-xs text-muted">Consultation</dt>
            <dd className="truncate font-medium text-ink">
              {d.slotMinutes} min in clinic · {d.location}
            </dd>
          </div>
        </div>
      </dl>

      <div className="mt-5 rounded-xl bg-teal-soft px-3.5 py-2.5 text-sm">
        {nextAvailable ? (
          <p className="flex items-center gap-2 text-ink">
            <span className="h-2 w-2 shrink-0 rounded-full bg-teal" aria-hidden="true" />
            <span>
              Next available{" "}
              <strong className="font-semibold">
                {formatRelativeDay(nextAvailable.date)}, {formatTime(nextAvailable.time)}
              </strong>
            </span>
          </p>
        ) : (
          <p className="text-muted">No openings in the next two weeks</p>
        )}
      </div>

      <div className="mt-auto grid grid-cols-2 gap-2 pt-5">
        <Link to={`/doctors/${d.id}`} className={buttonClasses("outline", "md")}>
          View Profile
        </Link>
        <Link to={`/book?doctor=${d.id}`} className={buttonClasses("primary", "md")}>
          Book
        </Link>
      </div>
    </article>
  );
}
