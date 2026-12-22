import { ChevronRight, Copy } from "lucide-react";
import { useTranslation } from "react-i18next";

/** Una aportación a la procedencia (tabla `provenance`): una por cada transform que trajo o confirmó el dato. */
export interface ProvenanceItem {
  transform_id?: string;
  transform_version?: string;
  executed_at?: string;
  executed_by?: string;
  source_name?: string;
  source_url?: string;
  raw_response_sha256?: string;
  /** Atribución de la fuente (F6b-1): licencia o texto que exige quien publica los datos. */
  attribution?: string | null;
  /** Los resultados de un conjunto de datos llevan la fecha de los datos. */
  parameters?: { dataset_generation_at?: string } | null;
}

/** Nombre del algoritmo: no se traduce. */
const HASH_LABEL = "SHA-256";
const asItem = (x: unknown): ProvenanceItem =>
  x && typeof x === "object" ? (x as ProvenanceItem) : {};
const isHttp = (u: string | undefined) => Boolean(u && /^https?:\/\//i.test(u));

/** Tarjetas de procedencia de DESIGN_SYSTEM §7: transform y versión, fuente, fecha, usuario y SHA-256. */
export function Provenance({
  items,
  kind = "entity",
}: {
  items: unknown[] | undefined;
  kind?: "entity" | "link";
}) {
  const { t, i18n } = useTranslation();
  const list = (items ?? []).map(asItem);
  if (!list.length)
    return (
      <p className="text-ink-2">
        {t(
          kind === "link"
            ? "graph.provenance.empty_link"
            : "graph.provenance.empty",
        )}
      </p>
    );
  const fmt = (d: string) => {
    const x = new Date(d);
    return Number.isNaN(x.getTime()) ? d : x.toLocaleString(i18n.language);
  };
  // La más reciente primero y visible; el resto, plegado, para no empujar el panel hacia abajo
  const time = (p: ProvenanceItem) =>
    p.executed_at ? Date.parse(p.executed_at) || 0 : 0;
  const sorted = list
    .map((p, i) => ({ p, i }))
    .sort((a, b) => time(b.p) - time(a.p) || a.i - b.i);
  const card = ({ p, i }: { p: ProvenanceItem; i: number }) => (
    <li
      key={i}
      className="grid gap-s1 rounded-md border border-line p-s2 text-13"
    >
      <p className="font-medium">
        <span className="font-mono">
          {p.transform_id ?? t("graph.provenance.manual")}
        </span>
        {p.transform_version && (
          <span className="font-mono text-ink-2"> @{p.transform_version}</span>
        )}
      </p>
      {p.source_name && (
        <p>
          <span className="text-ink-2">{t("graph.provenance.source")}: </span>
          {isHttp(p.source_url) ? (
            <a
              href={p.source_url}
              target="_blank"
              rel="noopener noreferrer nofollow"
              className="text-accent underline"
            >
              {p.source_name}
            </a>
          ) : (
            p.source_name
          )}
        </p>
      )}
      {p.attribution && (
        <p className="text-12 text-ink-2">{p.attribution}</p>
      )}
      {p.parameters?.dataset_generation_at && (
        <p className="text-12 text-ink-2">
          {t("graph.provenance.data_date")}: {fmt(p.parameters.dataset_generation_at)}
        </p>
      )}
      {p.executed_at && (
        <p>
          <span className="text-ink-2">{t("graph.provenance.date")}: </span>
          {fmt(p.executed_at)}
        </p>
      )}
      {p.executed_by && (
        <p>
          <span className="text-ink-2">{t("graph.provenance.author")}: </span>
          {p.executed_by}
        </p>
      )}
      {p.raw_response_sha256 && (
        <p className="flex items-center gap-s1">
          <span className="text-ink-2">{HASH_LABEL}: </span>
          <span className="font-mono" title={p.raw_response_sha256}>
            {p.raw_response_sha256.slice(0, 12)}…
          </span>
          <button
            type="button"
            aria-label={t("graph.provenance.copy")}
            title={t("graph.provenance.copy")}
            onClick={() =>
              void navigator.clipboard?.writeText(p.raw_response_sha256!)
            }
            className="inline-flex size-11 items-center justify-center rounded-md hover:bg-panel-2 pointer-fine:size-8"
          >
            <Copy size={16} strokeWidth={1.75} aria-hidden />
          </button>
        </p>
      )}
    </li>
  );
  const [first, ...rest] = sorted;
  return (
    <div className="grid gap-s2">
      <ul className="grid gap-s2">{first && card(first)}</ul>
      {rest.length > 0 && (
        <details className="group">
          <summary className="inline-flex min-h-11 cursor-pointer list-none items-center gap-s1 rounded-md text-13 text-accent hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent pointer-fine:min-h-8 [&::-webkit-details-marker]:hidden">
            <ChevronRight
              size={16}
              strokeWidth={1.75}
              aria-hidden
              className="transition-transform group-open:rotate-90 motion-reduce:transition-none"
            />
            {t("graph.provenance.more", { count: rest.length })}
          </summary>
          <ul className="mt-s2 grid gap-s2">{rest.map(card)}</ul>
        </details>
      )}
    </div>
  );
}
