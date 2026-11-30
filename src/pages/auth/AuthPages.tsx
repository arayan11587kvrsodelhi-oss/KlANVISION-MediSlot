import {
  useState,
  useEffect,
  useRef,
  type FormEvent,
  type ReactNode,
  type ChangeEvent,
} from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ROLE_HOME } from "@/config/navigation";
import { useAuth, loadSession } from "@/hooks/useAuth";
import { useToast } from "@/context/ToastContext";
import { api } from "@/services/api";
import type {
  Role,
  Specialization,
  DoctorApplicationInput,
} from "@/types";
import { SPECIALIZATIONS } from "@/types";
import { Button } from "@/components/ui/Button";
import { FormAlert } from "@/components/ui/FormAlert";
import { Input } from "@/components/ui/Input";
import { Select } from "@/components/ui/Select";
import { Textarea } from "@/components/ui/Textarea";

/** Validation patterns (mirror backend/app/schemas/user.py). */
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const PHONE_RE = /^\+?[\d\s()-]{7,}$/;

type Errors = Record<string, string>;
type RegisterRole = "patient" | "doctor";

const MAX_PDF_SIZE = 10 * 1024 * 1024;

const AVAILABLE_LANGUAGES = [
  "English",
  "Spanish",
  "French",
  "Mandarin",
  "Hindi",
  "Arabic",
  "Vietnamese",
  "Other",
] as const;

/** Resolve a safe post-authentication destination. */
function postAuthPath(role: Role | undefined, next: string | null): string {
  if (next && next.startsWith("/") && !next.startsWith("//")) {
    return next;
  }

  return role ? ROLE_HOME[role] : "/";
}

/** Calculate age using completed calendar years. */
function calculateAge(dob: string): number | undefined {
  if (!dob) return undefined;

  const birthDate = new Date(`${dob}T00:00:00`);
  if (Number.isNaN(birthDate.getTime())) return undefined;

  const today = new Date();
  let age = today.getFullYear() - birthDate.getFullYear();

  const monthDiff = today.getMonth() - birthDate.getMonth();

  if (
    monthDiff < 0 ||
    (monthDiff === 0 && today.getDate() < birthDate.getDate())
  ) {
    age--;
  }

  return age >= 1 && age <= 120 ? age : undefined;
}

function isValidPdf(file: File): boolean {
  return (
    file.type === "application/pdf" &&
    file.size > 0 &&
    file.size <= MAX_PDF_SIZE
  );
}

function AuthLayout({
  title,
  description,
  children,
  footer,
}: {
  title: string;
  description: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="mx-auto max-w-lg px-4 py-12 sm:px-6 sm:py-16">
      <div className="rounded-2xl border border-line bg-white p-6 shadow-sm sm:p-8">
        <h1 className="text-2xl font-bold tracking-tight text-ink">
          {title}
        </h1>
        <p className="mt-2 text-sm text-muted">{description}</p>
        <div className="mt-6">{children}</div>
      </div>

      {footer && (
        <div className="mt-6 text-center text-sm text-muted">
          {footer}
        </div>
      )}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Login                                                                       */
/* -------------------------------------------------------------------------- */

export function LoginPage() {
  const navigate = useNavigate();

  const {
    user,
    isBackendUnavailable,
    isServerError,
    error: authError,
    refresh,
  } = useAuth();

  const [params] = useSearchParams();
  const toast = useToast();

  const [form, setForm] = useState({
    email: "",
    password: "",
  });

  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const next = params.get("next");

  useEffect(() => {
    if (user) {
      navigate(postAuthPath(user.role, next), {
        replace: true,
      });
    }
  }, [user, next, navigate]);

  const sessionProblem =
    !user && (isBackendUnavailable || isServerError)
      ? authError
      : null;

  function validate(): boolean {
    const e: Errors = {};

    if (!EMAIL_RE.test(form.email.trim())) {
      e.email = "Enter a valid email address.";
    }

    if (!form.password) {
      e.password = "Enter your password.";
    }

    setErrors(e);
    return Object.keys(e).length === 0;
  }

  async function onSubmit(ev: FormEvent<HTMLFormElement>) {
    ev.preventDefault();

    if (submitting) return;

    setFormError("");

    if (!validate()) return;

    setSubmitting(true);

    try {
      const result = await api.login(
        form.email.trim(),
        form.password
      );

      const role = result.user?.role as Role | undefined;

      await loadSession();

      toast("Signed in successfully.", "success");

      navigate(postAuthPath(role, next), {
        replace: true,
      });
    } catch (err) {
      setFormError(
        err instanceof Error
          ? err.message
          : "Sign in failed."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthLayout
      title="Sign in"
      description="Access your MediSlot account to manage appointments."
      footer={
        <>
          New to MediSlot?{" "}
          <Link
            to="/register"
            className="font-semibold text-primary hover:text-primary-hover"
          >
            Create an account
          </Link>
        </>
      }
    >
      <form
        onSubmit={onSubmit}
        noValidate
        className="space-y-5"
      >
        {sessionProblem && (
          <div className="space-y-2">
            <FormAlert message={sessionProblem} tone="info" />

            <button
              type="button"
              onClick={refresh}
              className="text-sm font-semibold text-primary hover:text-primary-hover"
            >
              Retry connection
            </button>
          </div>
        )}

        {formError && <FormAlert message={formError} />}

        <Input
          label="Email address"
          type="email"
          autoComplete="email"
          value={form.email}
          onChange={(e) => {
            setForm((f) => ({
              ...f,
              email: e.target.value,
            }));
            setErrors((prev) => ({
              ...prev,
              email: "",
            }));
          }}
          error={errors.email}
          placeholder="name@example.com"
        />

        <Input
          label="Password"
          type="password"
          autoComplete="current-password"
          value={form.password}
          onChange={(e) => {
            setForm((f) => ({
              ...f,
              password: e.target.value,
            }));
            setErrors((prev) => ({
              ...prev,
              password: "",
            }));
          }}
          error={errors.password}
        />

        <div className="flex justify-end">
          <Link
            to="/forgot-password"
            className="text-sm font-medium text-primary hover:text-primary-hover"
          >
            Forgot password?
          </Link>
        </div>

        <Button
          type="submit"
          size="lg"
          fullWidth
          loading={submitting}
          disabled={submitting}
        >
          Sign in
        </Button>
      </form>
    </AuthLayout>
  );
}

/* -------------------------------------------------------------------------- */
/* Patient registration                                                       */
/* -------------------------------------------------------------------------- */

export function PatientRegisterForm() {
  const navigate = useNavigate();
  const toast = useToast();

  const [form, setForm] = useState({
    name: "",
    email: "",
    phone: "",
    dob: "",
    gender: "",
    password: "",
  });

  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const derivedAge = calculateAge(form.dob);

  const set = (key: keyof typeof form) => (value: string) => {
    setForm((f) => ({
      ...f,
      [key]: value,
    }));

    setErrors((prev) => ({
      ...prev,
      [key]: "",
    }));
  };

  function validate(): boolean {
    const e: Errors = {};

    if (form.name.trim().length < 2) {
      e.name = "Enter your full name.";
    }

    if (!EMAIL_RE.test(form.email.trim())) {
      e.email = "Enter a valid email address.";
    }

    if (!PHONE_RE.test(form.phone.trim())) {
      e.phone =
        "Enter a valid phone number with country code.";
    }

    if (!form.dob) {
      e.dob = "Enter your date of birth.";
    } else if (
      form.dob > new Date().toISOString().slice(0, 10)
    ) {
      e.dob = "Date of birth cannot be in the future.";
    } else if (derivedAge === undefined) {
      e.dob =
        "Date of birth implies an age outside the supported range.";
    }

    if (!form.gender) {
      e.gender = "Select your gender.";
    } else if (
      !["Male", "Female", "Other"].includes(form.gender)
    ) {
      e.gender = "Invalid gender selection.";
    }

    if (!form.password) {
      e.password = "Enter a password.";
    } else if (form.password.length < 8) {
      e.password = "Passwords must be at least 8 characters.";
    }

    setErrors(e);
    return Object.keys(e).length === 0;
  }

  async function onSubmit(ev: FormEvent<HTMLFormElement>) {
    ev.preventDefault();

    if (submitting) return;

    setFormError("");

    if (!validate()) return;

    setSubmitting(true);

    try {
      await api.registerPatient({
        name: form.name.trim(),
        email: form.email.trim(),
        phone: form.phone.trim(),
        dateOfBirth: form.dob,
        age: derivedAge,
        gender: form.gender as
          | "Male"
          | "Female"
          | "Other",
        password: form.password,
      });

      await loadSession();

      toast("Welcome to MediSlot.", "success");

      navigate("/patient", {
        replace: true,
      });
    } catch (err) {
      setFormError(
        err instanceof Error
          ? err.message
          : "Registration failed."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form
      onSubmit={onSubmit}
      noValidate
      className="space-y-5"
    >
      {formError && <FormAlert message={formError} />}

      <Input
        label="Full name"
        autoComplete="name"
        value={form.name}
        onChange={(e) => set("name")(e.target.value)}
        error={errors.name}
      />

      <div className="grid gap-5 sm:grid-cols-2">
        <Input
          label="Email address"
          type="email"
          autoComplete="email"
          value={form.email}
          onChange={(e) => set("email")(e.target.value)}
          error={errors.email}
          placeholder="name@example.com"
        />

        <Input
          label="Phone number"
          type="tel"
          autoComplete="tel"
          value={form.phone}
          onChange={(e) => set("phone")(e.target.value)}
          error={errors.phone}
          placeholder="+91 98765 43210"
        />
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        <Input
          label="Date of birth"
          type="date"
          value={form.dob}
          max={new Date().toISOString().slice(0, 10)}
          onChange={(e) => set("dob")(e.target.value)}
          error={errors.dob}
        />

        <Select
          label="Gender"
          value={form.gender}
          onChange={(e) => set("gender")(e.target.value)}
          error={errors.gender}
        >
          <option value="">Select gender</option>
          <option value="Male">Male</option>
          <option value="Female">Female</option>
          <option value="Other">Other</option>
        </Select>
      </div>

      {derivedAge !== undefined && !errors.dob && (
        <p className="text-xs text-muted">
          Age on record: {derivedAge}
        </p>
      )}

      <Input
        label="Password"
        type="password"
        autoComplete="new-password"
        value={form.password}
        onChange={(e) => set("password")(e.target.value)}
        error={errors.password}
        hint="At least 8 characters."
      />

      <Button
        type="submit"
        size="lg"
        fullWidth
        loading={submitting}
        disabled={submitting}
      >
        Create patient account
      </Button>

      <p className="text-center text-sm text-muted">
        Already registered?{" "}
        <Link
          to="/login"
          className="font-semibold text-primary hover:text-primary-hover"
        >
          Sign in
        </Link>
      </p>
    </form>
  );
}

/* -------------------------------------------------------------------------- */
/* Doctor application                                                         */
/* -------------------------------------------------------------------------- */

export function DoctorApplicationForm() {
  const toast = useToast();

  const [form, setForm] = useState<DoctorApplicationInput>({
    email: "",
    fullName: "",
    phone: "",
    specialization: "" as Specialization,
    medicalDegree: "",
    medicalRegistrationNumber: "",
    stateMedicalCouncil: "",
    experienceYears: 0,
    currentClinic: "",
    clinicAddress: "",
    languagesSpoken: [],
    bio: "",
    password: "",
    confirmPassword: "",
  });

  const [openLanguagesDropdown, setOpenLanguagesDropdown] =
    useState(false);

  const languageDropdownRef = useRef<HTMLDivElement>(null);

  const [files, setFiles] = useState<{
    resume: File | null;
    qualification: File | null;
    registrationEvidence: File | null;
  }>({
    resume: null,
    qualification: null,
    registrationEvidence: null,
  });

  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState("");
  const [formSuccess, setFormSuccess] = useState<{
    applicationReference: string;
  } | null>(null);

  const [submitting, setSubmitting] = useState(false);

  const setField =
    (key: keyof DoctorApplicationInput) =>
    (value: string | string[] | number) => {
      setForm((f) => ({
        ...f,
        [key]: value,
      }));

      setErrors((prev) => ({
        ...prev,
        [key]: "",
      }));
    };

  const toggleLanguage = (language: string) => {
    const currentLanguages = form.languagesSpoken;

    const updatedLanguages = currentLanguages.includes(language)
      ? currentLanguages.filter((item) => item !== language)
      : [...currentLanguages, language];

    setField("languagesSpoken")(updatedLanguages);
  };

  const removeLanguage = (language: string) => {
    setField("languagesSpoken")(
      form.languagesSpoken.filter((item) => item !== language)
    );
  };

  // Close the dropdown when the user clicks outside it or presses Escape.
  useEffect(() => {
    if (!openLanguagesDropdown) return;

    function handlePointerDown(event: PointerEvent) {
      if (
        languageDropdownRef.current &&
        !languageDropdownRef.current.contains(event.target as Node)
      ) {
        setOpenLanguagesDropdown(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpenLanguagesDropdown(false);
      }
    }

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);

    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [openLanguagesDropdown]);

  const setFile =
    (key: keyof typeof files) =>
    (file: File | null) => {
      setFiles((f) => ({
        ...f,
        [key]: file,
      }));

      setErrors((prev) => ({
        ...prev,
        [key]: "",
      }));
    };

  function validate(): boolean {
    const e: Errors = {};

    if (!EMAIL_RE.test(form.email.trim())) {
      e.email = "Enter a valid email address.";
    }

    if (form.fullName.trim().length < 2) {
      e.fullName = "Enter your full name.";
    }

    if (!PHONE_RE.test(form.phone.trim())) {
      e.phone =
        "Enter a valid phone number with country code.";
    }

    if (!form.specialization) {
      e.specialization = "Select your specialization.";
    } else if (
      !SPECIALIZATIONS.includes(form.specialization)
    ) {
      e.specialization = "Invalid specialization.";
    }

    if (!form.medicalDegree.trim()) {
      e.medicalDegree =
        "Enter your medical degree (e.g., MD, MBBS).";
    }

    if (!form.medicalRegistrationNumber.trim()) {
      e.medicalRegistrationNumber =
        "Enter your medical registration number.";
    }

    if (!form.stateMedicalCouncil.trim()) {
      e.stateMedicalCouncil =
        "Enter the state medical council name.";
    }

    if (
      !Number.isFinite(form.experienceYears) ||
      !Number.isInteger(form.experienceYears) ||
      form.experienceYears < 0 ||
      form.experienceYears > 80
    ) {
      e.experienceYears =
        "Enter a valid number of experience years (0-80).";
    }

    if (!form.currentClinic.trim()) {
      e.currentClinic =
        "Enter your current clinic or hospital name.";
    }

    if (!form.clinicAddress.trim()) {
      e.clinicAddress = "Enter your clinic address.";
    }

    if (form.languagesSpoken.length === 0) {
      e.languagesSpoken = "Select at least one language.";
    }

    if (!files.resume) {
      e.resume = "Upload your resume (PDF).";
    } else if (!isValidPdf(files.resume)) {
      e.resume =
        "Resume must be a valid, non-empty PDF under 10 MB.";
    }

    if (!files.qualification) {
      e.qualification =
        "Upload your qualification certificate (PDF).";
    } else if (!isValidPdf(files.qualification)) {
      e.qualification =
        "Qualification certificate must be a valid PDF under 10 MB.";
    }

    if (!files.registrationEvidence) {
      e.registrationEvidence =
        "Upload your medical registration certificate (PDF).";
    } else if (!isValidPdf(files.registrationEvidence)) {
      e.registrationEvidence =
        "Registration certificate must be a valid PDF under 10 MB.";
    }

    setErrors(e);

    return Object.keys(e).length === 0;
  }

  async function onSubmit(ev: FormEvent<HTMLFormElement>) {
    ev.preventDefault();

    if (submitting) return;

    setFormError("");
    setFormSuccess(null);

    if (!validate()) return;

    setSubmitting(true);

    try {
      const result = await api.submitDoctorApplication(
        {
          ...form,
          email: form.email.trim(),
          fullName: form.fullName.trim(),
          phone: form.phone.trim(),
          languagesSpoken: [...form.languagesSpoken],
        },
        {
          resume: files.resume!,
          qualification: files.qualification!,
          registrationEvidence: files.registrationEvidence!,
        }
      );

      setFormSuccess({
        applicationReference: result.application_reference,
      });

      toast(result.message, "success");
    } catch (err) {
      setFormError(
        err instanceof Error
          ? err.message
          : "Application submission failed."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form
      onSubmit={onSubmit}
      noValidate
      className="space-y-5"
    >
      {formSuccess ? (
        <div
          className="rounded-xl border border-teal/30 bg-teal-soft p-4"
          role="status"
        >
          <h3 className="font-semibold text-ink">
            Application Submitted Successfully
          </h3>

          <p className="mt-2 text-sm text-muted">
            Your application reference is{" "}
            <code className="rounded bg-white/50 px-1.5 py-0.5 font-mono text-xs">
              {formSuccess.applicationReference}
            </code>.
            Save this for your records.
          </p>

          <div className="mt-4 space-y-2 text-sm text-muted">
            <p>
              <strong>Next steps:</strong>
            </p>
            <p>
              1. An administrator will review your application
              and verify your credentials.
            </p>
            <p>
              2. If approved, you will receive an activation
              email with a single-use token.
            </p>
            <p>
              3. Use that token to set your password and
              activate your account.
            </p>
            <p>
              4. Your profile will appear in the public doctor
              directory only after activation and credential
              verification.
            </p>
          </div>

          <p className="mt-4 text-xs text-muted">
            Account activation happens only after administrator
            review, credential verification, and approval.
            The invitation token expires in 48 hours.
          </p>
        </div>
      ) : (
        <>
          {formError && <FormAlert message={formError} />}

          <Input
            label="Email address"
            type="email"
            autoComplete="email"
            value={form.email}
            onChange={(e) =>
              setField("email")(e.target.value)
            }
            error={errors.email}
            placeholder="name@example.com"
          />

          <Input
            label="Full name"
            autoComplete="name"
            value={form.fullName}
            onChange={(e) =>
              setField("fullName")(e.target.value)
            }
            error={errors.fullName}
            placeholder="Dr. Jane Smith"
          />

          <Input
            label="Phone number"
            type="tel"
            autoComplete="tel"
            value={form.phone}
            onChange={(e) =>
              setField("phone")(e.target.value)
            }
            error={errors.phone}
            placeholder="+91 98765 43210"
          />

          <Select
            label="Specialization"
            value={form.specialization}
            onChange={(e) =>
              setField("specialization")(
                e.target.value as Specialization
              )
            }
            error={errors.specialization}
          >
            <option value="">Select specialization</option>
            {SPECIALIZATIONS.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </Select>

          <Input
            label="Medical degree"
            value={form.medicalDegree}
            onChange={(e) =>
              setField("medicalDegree")(e.target.value)
            }
            error={errors.medicalDegree}
            placeholder="MD, MBBS, DO, etc."
          />

          <Input
            label="Medical registration number"
            value={form.medicalRegistrationNumber}
            onChange={(e) =>
              setField("medicalRegistrationNumber")(
                e.target.value
              )
            }
            error={errors.medicalRegistrationNumber}
            placeholder="e.g., MED123456"
          />

          <Input
            label="State medical council"
            value={form.stateMedicalCouncil}
            onChange={(e) =>
              setField("stateMedicalCouncil")(e.target.value)
            }
            error={errors.stateMedicalCouncil}
            placeholder="e.g., Delhi Medical Council"
          />

          <div className="grid gap-5 sm:grid-cols-2">
            <Input
              label="Experience (years)"
              type="number"
              min="0"
              max="80"
              step="1"
              value={form.experienceYears}
              onChange={(e) =>
                setField("experienceYears")(
                  e.target.value === ""
                    ? 0
                    : Number(e.target.value)
                )
              }
              error={errors.experienceYears}
              placeholder="10"
            />

            {/* Custom Languages Spoken multi-select */}
            <div className="min-w-0">
              <label
                htmlFor="doctor-languages-trigger"
                className="mb-1.5 block text-sm font-medium text-ink"
              >
                Languages spoken
              </label>

              <div
                ref={languageDropdownRef}
                className="relative"
              >
                <button
                  id="doctor-languages-trigger"
                  type="button"
                  aria-haspopup="listbox"
                  aria-expanded={openLanguagesDropdown}
                  aria-controls="doctor-languages-options"
                  aria-invalid={errors.languagesSpoken ? true : undefined}
                  onClick={() =>
                    setOpenLanguagesDropdown((open) => !open)
                  }
                  disabled={submitting}
                  className={`flex min-h-11 w-full items-center justify-between gap-3 rounded-xl border bg-white px-3.5 py-2.5 text-left text-[15px] text-ink transition-colors focus:border-primary focus:outline-none focus:ring-4 focus:ring-blue-100 disabled:bg-slate-50 ${
                    errors.languagesSpoken
                      ? "border-red-500"
                      : "border-slate-300"
                  }`}
                >
                  <span
                    className={
                      form.languagesSpoken.length > 0
                        ? "truncate"
                        : "text-muted"
                    }
                  >
                    {form.languagesSpoken.length > 0
                      ? `${form.languagesSpoken.length} language${
                          form.languagesSpoken.length === 1 ? "" : "s"
                        } selected`
                      : "Select languages"}
                  </span>

                  <svg
                    className={`h-4 w-4 shrink-0 text-muted transition-transform ${
                      openLanguagesDropdown ? "rotate-180" : ""
                    }`}
                    viewBox="0 0 20 20"
                    fill="none"
                    aria-hidden="true"
                  >
                    <path
                      d="m5 7.5 5 5 5-5"
                      stroke="currentColor"
                      strokeWidth="1.7"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>

                {openLanguagesDropdown && (
                  <div
                    id="doctor-languages-options"
                    role="group"
                    aria-label="Choose languages spoken"
                    className="absolute left-0 right-0 z-30 mt-2 max-h-64 overflow-y-auto rounded-xl border border-slate-200 bg-white p-2 shadow-lg"
                  >
                    {AVAILABLE_LANGUAGES.map((language) => {
                      const selected =
                        form.languagesSpoken.includes(language);

                      return (
                        <label
                          key={language}
                          className="flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-ink transition-colors hover:bg-slate-50"
                        >
                          <input
                            type="checkbox"
                            checked={selected}
                            onChange={() => toggleLanguage(language)}
                            disabled={submitting}
                            className="h-4 w-4 rounded border-slate-300 accent-primary focus:ring-primary"
                          />

                          <span>{language}</span>

                          {selected && (
                            <span className="ml-auto text-xs font-medium text-primary">
                              Selected
                            </span>
                          )}
                        </label>
                      );
                    })}
                  </div>
                )}
              </div>

              {form.languagesSpoken.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-2">
                  {form.languagesSpoken.map((language) => (
                    <span
                      key={language}
                      className="inline-flex items-center gap-1.5 rounded-full border border-primary/20 bg-primary/5 px-2.5 py-1 text-xs font-medium text-primary"
                    >
                      {language}

                      <button
                        type="button"
                        aria-label={`Remove ${language}`}
                        onClick={() => removeLanguage(language)}
                        disabled={submitting}
                        className="rounded-full text-primary/70 hover:text-primary focus:outline-none focus:ring-2 focus:ring-primary"
                      >
                        <svg
                          viewBox="0 0 16 16"
                          className="h-3.5 w-3.5"
                          fill="none"
                          aria-hidden="true"
                        >
                          <path
                            d="m4 4 8 8M12 4l-8 8"
                            stroke="currentColor"
                            strokeWidth="1.6"
                            strokeLinecap="round"
                          />
                        </svg>
                      </button>
                    </span>
                  ))}
                </div>
              )}

              {errors.languagesSpoken && (
                <p className="mt-1.5 text-xs font-medium text-red-600">
                  {errors.languagesSpoken}
                </p>
              )}
            </div>
          </div>

          <Input
            label="Current clinic / hospital"
            value={form.currentClinic}
            onChange={(e) =>
              setField("currentClinic")(e.target.value)
            }
            error={errors.currentClinic}
            placeholder="e.g., City General Hospital"
          />

          <Input
            label="Clinic address"
            value={form.clinicAddress}
            onChange={(e) =>
              setField("clinicAddress")(e.target.value)
            }
            error={errors.clinicAddress}
            placeholder="123 Main St, City, State ZIP"
          />

          <Textarea
            label="Professional bio"
            value={form.bio}
            onChange={(e) =>
              setField("bio")(e.target.value)
            }
            error={errors.bio}
            placeholder="Brief professional summary..."
            rows={4}
          />

          <div className="space-y-3 border-t border-line pt-5">
            <h4 className="font-semibold text-ink">
              Required Documents (PDF only, max 10 MB each)
            </h4>

            <div className="grid gap-4 sm:grid-cols-3">
              {(
                [
                  {
                    key: "resume",
                    label: "Resume / CV",
                    error: errors.resume,
                  },
                  {
                    key: "qualification",
                    label: "Qualification Certificate",
                    error: errors.qualification,
                  },
                  {
                    key: "registrationEvidence",
                    label: "Medical Registration Certificate",
                    error: errors.registrationEvidence,
                  },
                ] as const
              ).map(({ key, label, error }) => (
                <div key={key}>
                  <label
                    htmlFor={`doctor-file-${key}`}
                    className="mb-1 block text-sm font-medium text-ink"
                  >
                    {label}
                  </label>

                  <input
                    id={`doctor-file-${key}`}
                    type="file"
                    accept=".pdf,application/pdf"
                    onChange={(
                      e: ChangeEvent<HTMLInputElement>
                    ) =>
                      setFile(
                        key
                      )(e.target.files?.[0] ?? null)
                    }
                    className={`w-full rounded-lg border border-line p-2 text-sm file:mr-4 file:rounded-lg file:border-0 file:bg-primary file:px-4 file:py-2 file:text-sm file:font-semibold file:text-primary-foreground hover:file:bg-primary/90 ${
                      error ? "border-red-500" : ""
                    }`}
                    disabled={submitting}
                  />

                  {error && (
                    <p className="text-sm text-red-500">
                      {error}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </div>

          <Button
            type="submit"
            size="lg"
            fullWidth
            loading={submitting}
            disabled={submitting}
          >
            Submit Application
          </Button>
        </>
      )}
    </form>
  );
}

/* -------------------------------------------------------------------------- */
/* Registration page                                                          */
/* -------------------------------------------------------------------------- */

export function RegisterPage() {
  const [params, setParams] = useSearchParams();

  const role: RegisterRole =
    params.get("role") === "doctor"
      ? "doctor"
      : "patient";

  function changeRole(nextRole: RegisterRole) {
    setParams(
      nextRole === "doctor"
        ? { role: "doctor" }
        : {},
      { replace: true }
    );
  }

  function handleTabKeyDown(
    event: React.KeyboardEvent<HTMLButtonElement>,
    currentRole: RegisterRole
  ) {
    if (
      event.key === "ArrowRight" ||
      event.key === "ArrowDown"
    ) {
      event.preventDefault();
      changeRole(
        currentRole === "patient" ? "doctor" : "patient"
      );
    }

    if (
      event.key === "ArrowLeft" ||
      event.key === "ArrowUp"
    ) {
      event.preventDefault();
      changeRole(
        currentRole === "doctor" ? "patient" : "doctor"
      );
    }

    if (event.key === "Home") {
      event.preventDefault();
      changeRole("patient");
    }

    if (event.key === "End") {
      event.preventDefault();
      changeRole("doctor");
    }
  }

  return (
    <AuthLayout
      title="Create your account"
      description={
        role === "doctor"
          ? "Apply for a doctor account. Your application will be reviewed by an administrator who will verify your credentials. If approved, you'll receive an activation invitation to set your password."
          : "Register as a patient to book and manage appointments."
      }
      footer={
        <>
          Already have an account?{" "}
          <Link
            to="/login"
            className="font-semibold text-primary hover:text-primary-hover"
          >
            Sign in
          </Link>
        </>
      }
    >
      <div
        className="mb-5 flex space-x-2"
        role="tablist"
        aria-label="Account type"
      >
        {(["patient", "doctor"] as const).map((r) => (
          <button
            key={r}
            type="button"
            role="tab"
            id={`register-tab-${r}`}
            aria-controls="register-panel"
            aria-selected={role === r}
            tabIndex={role === r ? 0 : -1}
            aria-label={
              r === "patient"
                ? "Patient account type"
                : "Doctor account type"
            }
            onClick={() => changeRole(r)}
            onKeyDown={(e) => handleTabKeyDown(e, r)}
            className={`rounded-lg px-5 py-2.5 text-sm font-semibold transition-colors ${
              role === r
                ? "bg-primary text-primary-foreground"
                : "border border-line text-muted hover:bg-gray-50"
            }`}
          >
            {r === "patient" ? "Patient" : "Doctor"}
          </button>
        ))}
      </div>

      <div
        id="register-panel"
        role="tabpanel"
        aria-labelledby={`register-tab-${role}`}
      >
        {role === "doctor" ? (
          <DoctorApplicationForm />
        ) : (
          <PatientRegisterForm />
        )}
      </div>
    </AuthLayout>
  );
}

/* -------------------------------------------------------------------------- */
/* Forgot password                                                            */
/* -------------------------------------------------------------------------- */

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState("");
  const [sent, setSent] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(ev: FormEvent<HTMLFormElement>) {
    ev.preventDefault();

    if (submitting) return;

    setFormError("");

    const e: Errors = {};

    if (!EMAIL_RE.test(email.trim())) {
      e.email = "Enter a valid email address.";
    }

    setErrors(e);

    if (Object.keys(e).length > 0) return;

    setSubmitting(true);

    try {
      await api.requestPasswordReset(email.trim());

      // Avoid exposing whether an account exists.
      setSent(true);
    } catch (err) {
      setFormError(
        err instanceof Error
          ? err.message
          : "Could not submit the request."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      description="Enter the email address linked to your MediSlot account."
      footer={
        <>
          Remembered it?{" "}
          <Link
            to="/login"
            className="font-semibold text-primary hover:text-primary-hover"
          >
            Back to sign in
          </Link>
        </>
      }
    >
      {sent ? (
        <div
          className="rounded-xl border border-teal/30 bg-teal-soft p-4 text-sm text-ink"
          role="status"
        >
          If an account exists for{" "}
          <span className="font-semibold">
            {email.trim()}
          </span>
          , password reset instructions have been sent.
        </div>
      ) : (
        <form
          onSubmit={onSubmit}
          noValidate
          className="space-y-5"
        >
          {formError && <FormAlert message={formError} />}

          <Input
            label="Email address"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(ev) => {
              setEmail(ev.target.value);
              setErrors((prev) => ({
                ...prev,
                email: "",
              }));
            }}
            error={errors.email}
            placeholder="name@example.com"
          />

          <Button
            type="submit"
            size="lg"
            fullWidth
            loading={submitting}
            disabled={submitting}
          >
            Send reset link
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
