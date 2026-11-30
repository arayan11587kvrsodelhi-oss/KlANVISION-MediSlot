import { Link } from "react-router-dom";
import { Logo } from "./Logo";

function FooterColumn({ title, links }: { title: string; links: { to: string; label: string }[] }) {
  return (
    <div>
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      <ul className="mt-4 space-y-2.5">
        {links.map((link) => (
          <li key={link.label}>
            <Link to={link.to} className="text-sm text-muted hover:text-primary">
              {link.label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Footer() {
  return (
    <footer className="mt-auto border-t border-line bg-white">
      <div className="mx-auto grid max-w-7xl gap-10 px-4 py-12 sm:px-6 md:grid-cols-4">
        <div className="md:col-span-2">
          <Logo />
          <p className="mt-4 max-w-sm text-sm leading-relaxed text-muted">
            A healthcare appointment and management platform connecting patients, doctors and administrators. This
            public version is a portfolio prototype built on synthetic data.
          </p>
        </div>
        <FooterColumn
          title="Patients"
          links={[
            { to: "/doctors", label: "Find a doctor" },
            { to: "/login", label: "Sign in" },
            { to: "/register", label: "Create a patient account" },
          ]}
        />
        <FooterColumn
          title="Doctors and teams"
          links={[
            { to: "/register?role=doctor", label: "Join as a doctor" },
            { to: "/login", label: "Doctor sign in" },
            { to: "/forgot-password", label: "Forgot password" },
          ]}
        />
      </div>
      <div className="border-t border-line">
        <div className="mx-auto max-w-7xl px-4 py-5 sm:px-6">
          <p className="text-xs leading-relaxed text-muted">
            <span className="font-semibold text-ink">Demo environment.</span> All doctors, patients, appointments and
            metrics are synthetic sample data. Doctor profiles are not real practitioners and this site does not provide
            medical advice. In an emergency, call your local emergency number.
          </p>
          <p className="mt-2 text-xs text-muted">© 2026 MediSlot prototype</p>
        </div>
      </div>
    </footer>
  );
}
