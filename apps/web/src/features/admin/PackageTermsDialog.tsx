import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert } from "@/ui/Alert";
import { Button } from "@/ui/Button";
import { Dialog } from "@/ui/Dialog";
import { errorText } from "@/lib/errors";
import type { AdminPackage } from "./transformsApi";

interface Props {
  pkg: AdminPackage | null;
  busy: boolean;
  error: unknown;
  onAccept: () => void;
  onClose: () => void;
}

/** Condiciones de un paquete apagado por defecto: se aceptan antes de activarlo (F6b-2, D2). */
export function PackageTermsDialog({
  pkg,
  busy,
  error,
  onAccept,
  onClose,
}: Props) {
  const { t } = useTranslation();
  const [accepted, setAccepted] = useState(false);
  const [missing, setMissing] = useState(false);
  const boxRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    setAccepted(false);
    setMissing(false);
  }, [pkg?.id]);
  const submit = () => {
    if (!accepted) {
      setMissing(true);
      boxRef.current?.focus();
      return;
    }
    onAccept();
  };
  return (
    <Dialog
      open={pkg !== null}
      title={t("admin.transforms.terms.title", { name: pkg?.name ?? "" })}
      onClose={onClose}
    >
      <section
        aria-labelledby="pkg-on-terms"
        className="mb-s3 rounded-md border border-warn p-s3"
      >
        <h3 id="pkg-on-terms" className="mb-s2 text-14 font-semibold">
          {t("admin.transforms.terms.heading")}
        </h3>
        <p id="pkg-on-terms-body" className="mb-s2 whitespace-pre-line text-14">
          {pkg?.disclaimer}
        </p>
        <label className="flex min-h-[44px] items-center gap-s2 text-14 font-medium pointer-fine:min-h-8">
          <input
            ref={boxRef}
            type="checkbox"
            checked={accepted}
            aria-describedby={
              missing ? "pkg-on-terms-err" : "pkg-on-terms-body"
            }
            aria-invalid={missing ? true : undefined}
            onChange={(e) => {
              setAccepted(e.target.checked);
              if (e.target.checked) setMissing(false);
            }}
            className="h-4 w-4 accent-[var(--accent)]"
          />
          {t("admin.transforms.terms.accept")}
        </label>
        {missing && (
          <p id="pkg-on-terms-err" className="text-13 text-err">
            {t("admin.transforms.terms.required")}
          </p>
        )}
        <p className="mt-s1 text-13 text-ink-2">
          {t("admin.transforms.terms.audit")}
        </p>
      </section>
      {error ? <Alert className="mb-s3">{errorText(t, error)}</Alert> : null}
      <div className="flex justify-end gap-s2">
        <Button variant="ghost" onClick={onClose}>
          {t("admin.transforms.cancel")}
        </Button>
        <Button variant="primary" loading={busy} onClick={submit}>
          {t("admin.transforms.terms.enable")}
        </Button>
      </div>
    </Dialog>
  );
}
