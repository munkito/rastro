import { QueryClient } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME_KEY } from "../auth/useAuth";
import { useGraphStore } from "../graph/store";
import { mockFetch, renderApp, user } from "@/test/utils";
import type { GlobalRole } from "@/lib/types";
import { FileMenu } from "./FileMenu";
import { ImportExportHost } from "./ImportExportHost";
import { useImportExport } from "./store";

function render(role: GlobalRole, readOnly: boolean) {
  useGraphStore.setState({ readOnly });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  client.setQueryData(ME_KEY, user(role));
  renderApp(
    <>
      <FileMenu graphId="g1" />
      <ImportExportHost graphId="g1" />
    </>,
    "/",
    client,
  );
}
const items = async () => {
  await userEvent
    .setup()
    .click(screen.getByRole("button", { name: "Archivo" }));
  return screen.getAllByRole("menuitem").map((i) => i.textContent);
};

const exportUrl = (f: ReturnType<typeof mockFetch>) =>
  f.mock.calls.map((c) => String(c[0])).find((u) => u.includes("/export"));

let saved: { name: string; blob: Blob }[];
beforeEach(() => {
  saved = [];
  useImportExport.setState({
    importOpen: false,
    exportOpen: false,
    exporting: false,
    exportError: null,
    exportDone: null,
  });
  URL.createObjectURL = vi.fn(() => "blob:x");
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    saved.push({ name: this.download, blob: new Blob() });
  });
});
afterEach(() => {
  useGraphStore.setState({ readOnly: false });
  vi.restoreAllMocks();
});

describe("menú «Archivo» por rol", () => {
  it("analista que puede escribir: importar y los tres formatos", async () => {
    render("analyst", false);
    expect(await items()).toEqual([
      "Importar…",
      "Exportar como .rastro…",
      "Exportar como GraphML",
      "Exportar como CSV",
      "Generar informe…",
      "Exportar imagen…",
    ]);
  });
  it("administrador igual", async () => {
    render("admin", false);
    expect(await items()).toHaveLength(6);
  });
  it("analista en un grafo de solo lectura: solo exportar", async () => {
    render("analyst", true);
    expect(await items()).toEqual([
      "Exportar como .rastro…",
      "Exportar como GraphML",
      "Exportar como CSV",
      "Generar informe…",
      "Exportar imagen…",
    ]);
  });
  it.each(["viewer", "auditor"] as const)(
    "%s solo saca la imagen (F4b-03)",
    async (role) => {
      render(role, true);
      expect(await items()).toEqual(["Exportar imagen…"]);
    },
  );
});

describe("exportar", () => {
  it("GraphML se descarga directamente con el nombre que manda el servidor", async () => {
    const fetchMock = mockFetch(() => ({ body: {} }));
    fetchMock.mockImplementation(
      async () =>
        new Response("<graphml/>", {
          status: 200,
          headers: {
            "Content-Disposition": 'attachment; filename="mi-grafo.graphml"',
          },
        }),
    );
    render("analyst", false);
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Archivo" }));
    await userEvent
      .setup()
      .click(screen.getByRole("menuitem", { name: "Exportar como GraphML" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]!.name).toBe("mi-grafo.graphml");
    expect(exportUrl(fetchMock)).toBe(
      "/api/graphs/g1/export?format=core.graphml&evidences=0",
    );
    expect(
      await screen.findByText("Descargado «mi-grafo.graphml»."),
    ).toBeInTheDocument();
  });

  it(".rastro abre un diálogo con las evidencias desmarcadas y un aviso de datos personales", async () => {
    const fetchMock = mockFetch(() => ({ body: {} }));
    const u = userEvent.setup();
    render("analyst", false);
    await u.click(screen.getByRole("button", { name: "Archivo" }));
    await u.click(
      screen.getByRole("menuitem", { name: "Exportar como .rastro…" }),
    );
    const box = screen.getByRole("checkbox", {
      name: "Incluir respuestas en bruto (evidencias)",
    });
    expect(box).not.toBeChecked();
    expect(
      screen.getByText(/pueden contener datos personales/),
    ).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Exportar" }));
    await waitFor(() => expect(exportUrl(fetchMock)).toBeDefined());
    expect(exportUrl(fetchMock)).toBe(
      "/api/graphs/g1/export?format=core.rastro&evidences=0",
    );
  });

  it("con la casilla marcada pide evidences=1", async () => {
    const fetchMock = mockFetch(() => ({ body: {} }));
    const u = userEvent.setup();
    render("admin", false);
    await u.click(screen.getByRole("button", { name: "Archivo" }));
    await u.click(
      screen.getByRole("menuitem", { name: "Exportar como .rastro…" }),
    );
    await u.click(
      screen.getByRole("checkbox", {
        name: "Incluir respuestas en bruto (evidencias)",
      }),
    );
    await u.click(screen.getByRole("button", { name: "Exportar" }));
    await waitFor(() => expect(exportUrl(fetchMock)).toBeDefined());
    expect(exportUrl(fetchMock)).toBe(
      "/api/graphs/g1/export?format=core.rastro&evidences=1",
    );
  });

  it("Escape cierra el diálogo sin exportar", async () => {
    const fetchMock = mockFetch(() => ({ body: {} }));
    const u = userEvent.setup();
    render("analyst", false);
    await u.click(screen.getByRole("button", { name: "Archivo" }));
    await u.click(
      screen.getByRole("menuitem", { name: "Exportar como .rastro…" }),
    );
    await u.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(exportUrl(fetchMock)).toBeUndefined();
  });

  it.each([
    [
      403,
      "forbidden",
      "Solo los analistas y administradores con acceso al caso pueden exportar.",
    ],
    [503, "export_timeout", "La exportación ha tardado demasiado."],
    [
      429,
      "export_busy",
      "Hay otra exportación en curso o has pedido demasiadas. Espera un momento y repite.",
    ],
    [
      413,
      "export_too_large",
      "El grafo es demasiado grande para exportarlo de una vez.",
    ],
    [500, "boom", "Ha ocurrido un error inesperado."],
  ])(
    "error %i: se avisa con un texto claro y se puede cerrar",
    async (status, detail, text) => {
      mockFetch(() => ({ status, body: { detail } }));
      const u = userEvent.setup();
      render("analyst", false);
      await u.click(screen.getByRole("button", { name: "Archivo" }));
      await u.click(
        screen.getByRole("menuitem", { name: "Exportar como CSV" }),
      );
      const alert = await screen.findByRole("alert");
      expect(alert).toHaveTextContent("No se pudo exportar.");
      expect(alert).toHaveTextContent(text);
      expect(saved).toHaveLength(0);
      await u.click(screen.getByRole("button", { name: "Cerrar aviso" }));
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    },
  );
});
