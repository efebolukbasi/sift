import { expect, test } from "@playwright/test";

test("an activity link reveals an offscreen cell and disconnected controls stay disabled", async ({
  page,
}) => {
  const project = {
    id: "c4296881-c20c-46f7-9321-5a90a221098d",
    name: "Notebook navigation",
    question: "Inspect a long notebook.",
  };
  const snapshot = {
    ...project,
    state: "running",
    kernel: "ready",
    run: "demo",
    active_cell: null,
    cells: Array.from({ length: 80 }, (_, i) => ({
      id: "cell-" + i,
      source: "print(1)",
      cell_type: "code",
      metadata: {},
      outputs: [],
      execution_count: null,
    })),
    events: [
      {
        seq: 1,
        run: "demo",
        kind: "run",
        at: "2026-01-01T12:00:00Z",
        cell: "cell-79",
        title: "Running cell",
        detail: "",
      },
    ],
  };
  await page.addInitScript((p) => {
    localStorage.setItem("sift.projects.v1", JSON.stringify([p]));
    Object.assign(window, {
      isTauri: true,
      __TAURI_INTERNALS__: {
        invoke: async (cmd: string) => {
          if (cmd === "engine_status") return "ready";
          if (cmd === "provider_list") return [];
          return { url: "http://127.0.0.1:19382", token: "local-fixture" };
        },
      },
    });
  }, project);
  await page.route("http://127.0.0.1:19382/projects", (route) =>
    route.fulfill({ json: snapshot }),
  );
  let disconnect: (() => void) | undefined;
  await page.routeWebSocket("ws://127.0.0.1:19382/**", (ws) => {
    ws.onMessage(() => ws.send(JSON.stringify(snapshot)));
    disconnect = () => ws.close();
  });
  await page.goto("/projects/" + project.id);
  await page.getByRole("button", { name: "Cell 80", exact: true }).click();
  await expect(
    page.getByRole("article", { name: "Cell 80", exact: true }),
  ).toBeFocused();
  await page.setViewportSize({ width: 800, height: 600 });
  await expect(
    page.getByRole("button", { name: "Pause", exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox").fill("Steer agent");
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("textbox", { name: "Steer agent" }),
  ).toBeFocused();
  disconnect!();
  await expect(
    page.getByRole("button", { name: "Pause", exact: true }),
  ).toBeDisabled();
  await expect(page.getByText("Disconnected", { exact: true })).toBeVisible();
});
