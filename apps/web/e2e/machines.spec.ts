import type { Locator, Page } from "@playwright/test";
import { caseName, expect, openGraph, test } from "./fixtures";
import type { Api } from "./fixtures";

/**
 * Machines (F5, E7 y E9b). Criterio de aceptación de la fase: «Huella de dominio» desde el menú contextual, con
 * pausa, la pregunta del RDAP respondida «Continuar» y, en otra ejecución, cancelada en la pregunta.
 *
 * Corre con las fuentes simuladas (`docker-compose.e2e.yml`, que `check_full.sh` levanta, con el barrido de
 * machines cada 2 s): el worker pide crt.sh, el DNS, InternetDB y el RDAP a `scripts/e2e/sources_stub.py`, y los
 * valores son fijos. El dominio es `empresa.example`: el RDAP simulado solo conoce los `*.example`.
 */
const CSRF = { "X-Rastro-CSRF": "1" };
const DOMAIN = "empresa.example";
const NAME = "Huella de dominio";
// crt.sh del simulador: 9 nombres de `empresa.example`, más los 2 que InternetDB asocia a la IP
const CRT_NAMES = [
  "www",
  "mail",
  "vpn",
  "dev",
  "test",
  "staging",
  "api",
  "old",
  "admin-legacy",
].map((n) => `${n}.${DOMAIN}`);

async function addDomain(api: Api, graphId: string): Promise<void> {
  const r = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: {
      base_version: 0,
      ops: [
        {
          op_id: crypto.randomUUID(),
          type: "add_entities",
          payload: {
            entities: [
              {
                tmp_id: "t1",
                type_id: "rastro.Domain",
                value: DOMAIN,
                x: 0,
                y: 0,
              },
            ],
          },
        },
      ],
    },
  });
  expect(r.ok(), "añadir el dominio").toBeTruthy();
}

async function rightClick(page: Page, label: string): Promise<void> {
  const canvas = page.locator("[data-graph-canvas]");
  await canvas.focus();
  await page.keyboard.press("Shift+F");
  const box = (await canvas.boundingBox())!;
  let p: { x: number; y: number } | null = null;
  const inside = (q: { x: number; y: number } | null) =>
    Boolean(
      q && q.x > 8 && q.y > 8 && q.x < box.width - 8 && q.y < box.height - 8,
    );
  await expect
    .poll(
      async () =>
        inside(
          (p = await page.evaluate(
            (v) =>
              (
                window as unknown as {
                  __rastro: {
                    screenOf(v: string): { x: number; y: number } | null;
                  };
                }
              ).__rastro.screenOf(v),
            label,
          )),
        ),
      { timeout: 15_000 },
    )
    .toBe(true);
  await page.mouse.click(box.x + p!.x, box.y + p!.y, { button: "right" });
}

/** Menú contextual del dominio → «Huella de dominio» → diálogo de lanzar → «Lanzar machine». */
async function launchFootprint(
  page: Page,
  opts: { confirm: boolean },
): Promise<Locator> {
  await rightClick(page, DOMAIN);
  const menu = page.getByRole("menu");
  await expect(menu).toBeVisible();
  await menu
    .getByRole("group", { name: "Machines" })
    .getByRole("menuitem", { name: new RegExp(NAME) })
    .click();
  const dialog = page.getByRole("dialog", { name: "Lanzar machine" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText(NAME, { exact: true })).toBeVisible();
  // el RDAP trae un aviso de la fuente que se acepta una vez; la confirmación evita la pregunta implícita
  const accept = dialog.getByRole("checkbox", {
    name: "Acepto los avisos de las fuentes",
  });
  if (await accept.isVisible()) await accept.check();
  const confirm = dialog.getByRole("checkbox", {
    name: /Confirmo ahora los pasos/,
  });
  if (opts.confirm) await confirm.check();
  await dialog.getByRole("button", { name: "Lanzar machine" }).click();
  await expect(dialog).toBeHidden();
  return page.getByRole("region", { name: NAME });
}

const values = async (
  api: Api,
  graphId: string,
  type: string,
): Promise<string[]> =>
  (await api.state(graphId)).entities
    .filter((e) => e.type_id === type)
    .map((e) => e.value)
    .sort();

test.describe("machines F5", () => {
  let caseId = "";
  let name = "";
  let graphA = "";
  let graphB = "";

  test.beforeEach(async ({ api }) => {
    name = caseName("f5");
    caseId = (await api.createCase(name)).id;
    graphA = await api.createGraph(caseId, "Huella completa");
    graphB = await api.createGraph(caseId, "Huella cancelada");
    await addDomain(api, graphA);
    await addDomain(api, graphB);
  });
  test.afterEach(async ({ api }) => {
    await api.deleteCase(caseId, name);
  });

  test("Huella de dominio: pausa, reanudar, responder «Continuar» y terminar con RDAP", async ({
    page,
    api,
  }) => {
    test.setTimeout(180_000);
    await openGraph(page, caseId, graphA);
    const panel = await launchFootprint(page, { confirm: true });
    await expect(panel).toBeVisible();
    await expect(
      panel
        .getByRole("list", { name: "Pasos de la machine" })
        .getByRole("listitem"),
    ).toHaveCount(8); // los 8 pasos de primer nivel de domain_footprint.yaml (el «parallel» es uno)

    // pausa en cuanto arranca: el paso en curso termina y el siguiente no empieza
    await panel.getByRole("button", { name: "Pausar" }).click();
    await expect(panel.getByText("En pausa", { exact: true })).toBeVisible({
      timeout: 30_000,
    });
    const frozen = await api.state(graphA);
    expect(
      frozen.entities.some((e) => e.type_id === "rastro.IPv4Address"),
      "pausada antes de resolver las IP",
    ).toBe(false);
    expect(frozen.entities.some((e) => e.type_id === "rastro.Port")).toBe(
      false,
    );
    await page.waitForTimeout(3_000); // un par de barridos de 2 s: sigue pausada
    await expect(panel.getByText("En pausa", { exact: true })).toBeVisible();

    // reanudar: llega a la pregunta del RDAP, que se abre sola
    await panel.getByRole("button", { name: "Reanudar" }).click();
    const prompt = page.getByRole("dialog", {
      name: "La machine espera tu respuesta",
    });
    await expect(prompt).toBeVisible({ timeout: 60_000 });
    await expect(
      prompt.getByText(/Consultar el RDAP del dominio/),
    ).toBeVisible();
    await expect(
      panel.getByText("Esperando tu respuesta", { exact: true }),
    ).toBeVisible();
    expect(await values(api, graphA, "rastro.Port")).toEqual([
      "22",
      "3389",
      "443",
      "80",
    ]);
    expect(
      await values(api, graphA, "rastro.EmailAddress"),
      "sin RDAP antes de responder",
    ).toEqual([]);

    await prompt.getByRole("button", { name: "Continuar" }).click();
    await expect(prompt).toBeHidden();
    await expect(panel.getByText("Terminada", { exact: true })).toBeVisible({
      timeout: 60_000,
    });

    // el grafo del servidor tiene todo lo esperado
    await expect
      .poll(async () => values(api, graphA, "rastro.EmailAddress"), {
        timeout: 15_000,
      })
      .toEqual(["contacto@empresa.example"]);
    expect(await values(api, graphA, "rastro.Organization")).toEqual([
      "Empresa Ejemplo SA",
      "Registrador Ejemplo SL",
    ]);
    expect(await values(api, graphA, "rastro.IPv4Address")).toEqual([
      "203.0.113.10",
    ]);
    expect(await values(api, graphA, "rastro.CVE")).toEqual([
      "CVE-2099-0001",
      "CVE-2099-0002",
    ]);
    expect(await values(api, graphA, "rastro.MXRecord")).toEqual([
      "mx1.example.net",
    ]);
    const names = await values(api, graphA, "rastro.DNSName");
    expect(names).toEqual([...CRT_NAMES, "www.example", "app.example"].sort());
  });

  test("Huella de dominio: detener la machine en la pregunta deja el grafo sin RDAP", async ({
    page,
    api,
  }) => {
    test.setTimeout(180_000);
    await openGraph(page, caseId, graphB);
    const panel = await launchFootprint(page, { confirm: true });
    const prompt = page.getByRole("dialog", {
      name: "La machine espera tu respuesta",
    });
    await expect(prompt).toBeVisible({ timeout: 60_000 });
    await prompt.getByRole("button", { name: "Detener la machine" }).click();
    await expect(prompt).toBeHidden();
    await expect(panel.getByText("Cancelada", { exact: true })).toBeVisible({
      timeout: 30_000,
    });
    // sigue cancelada tras unos barridos y el RDAP no llegó al grafo
    await page.waitForTimeout(5_000);
    await expect(panel.getByText("Cancelada", { exact: true })).toBeVisible();
    expect(await values(api, graphB, "rastro.EmailAddress")).toEqual([]);
    expect(await values(api, graphB, "rastro.Organization")).toEqual([]);
    expect(await values(api, graphB, "rastro.Port")).toEqual([
      "22",
      "3389",
      "443",
      "80",
    ]);
  });
});

/**
 * Machines (F5-E7): las pantallas de machines no desbordan a 375 px. El editor se abre con su trozo de CodeMirror
 * bajo demanda.
 */
test("móvil a 375 px: la lista y el editor de machines no desbordan", async ({
  page,
  api, // inicia la sesión: sin ella solo se ve el formulario de entrada
}) => {
  void api;
  await page.setViewportSize({ width: 375, height: 812 });
  for (const path of ["/machines", "/machines/new"]) {
    await page.goto(path);
    await expect(page.getByRole("main")).toBeVisible();
    await expect(
      page.getByRole("form", { name: "Iniciar sesión" }),
    ).toHaveCount(0);
    await page.waitForTimeout(600);
    const [sw, iw] = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      innerWidth,
    ]);
    expect(sw, `desborde en ${path}`).toBeLessThanOrEqual(iw);
  }
  await expect(page.locator(".cm-content")).toHaveAttribute(
    "aria-label",
    "Definición YAML de la machine",
  );
});

/** F5 · E8: la administración de la automatización no desborda a 375 px (se comprobó también con `vite` y mocks). */
test("móvil a 375 px: Administración › Automatización no desborda", async ({
  page,
  api, // inicia la sesión: sin ella solo se ve el formulario de entrada
}) => {
  void api;
  await page.setViewportSize({ width: 375, height: 812 });
  for (const path of ["/admin/automation", "/admin/automation?tab=webhooks"]) {
    await page.goto(path);
    await expect(page.getByRole("main")).toBeVisible();
    await expect(
      page.getByRole("form", { name: "Iniciar sesión" }),
    ).toHaveCount(0);
    await page.waitForTimeout(600);
    const [sw, iw] = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      innerWidth,
    ]);
    expect(sw, `desborde en ${path}`).toBeLessThanOrEqual(iw);
  }
});
