import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
const screens = [
  ["empty", "/", "Start a research project"],
  ["notebook", "/notebook/moving_average", "Moving average"],
  ["overview", "/overview", "Branch overview"],
  ["compare", "/compare", "Compare branches"],
  ["settings", "/settings", "Settings"],
  ["commands", "/commands", "Search commands"],
  ["components", "/dev/ui", "Interface library"],
];
for (const [name, path, title] of screens)
  test(name + " screen", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(path);
    await expect(
      page.getByRole("heading", { name: title, exact: true }).first(),
    ).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    if (name === "notebook" || name === "commands")
      await expect(page.locator(".cm-editor").first()).toBeVisible();
    const overflows = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflows).toBe(false);
    expect(errors).toEqual([]);
    if (
      process.env.SIFT_SCREENSHOTS === "1" ||
      test.info().config.updateSnapshots === "all"
    ) {
      const dir = resolve("docs/screenshots");
      await mkdir(dir, { recursive: true });
      await page.screenshot({
        path: resolve(dir, name + ".png"),
        animations: "disabled",
      });
    }
  });
test("project drafts survive reload and command search opens the requested branch", async ({
  page,
}) => {
  await page.goto("/");
  await page
    .getByRole("button", { name: "New project", exact: true })
    .last()
    .click();
  await page.getByLabel("Project name").fill("Local draft");
  await page
    .getByLabel("Research question")
    .fill("Does smoothing reduce error?");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Local draft" }),
  ).toBeVisible();
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox").fill("Rolling median");
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Rolling median" }),
  ).toBeVisible();
});
test("recorded outputs retain source and replay controls", async ({ page }) => {
  await page.goto("/notebook/moving_average");
  await page.getByRole("button", { name: "Replay", exact: true }).click();
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  await expect(page.getByRole("button", { name: "Resume" })).toBeEnabled();
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Stop", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: /Cell .*display_data/ }).click();
  await expect(page.getByRole("dialog")).toContainText("measure");
  await expect(page.getByRole("dialog")).toContainText(/[a-f0-9]{64}/);
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "Outputs" }).click();
  await page.getByRole("button", { name: "Signal reconstruction" }).click();
  await expect(
    page.getByRole("img", {
      name: "Observed signal and reconstructed estimate",
    }),
  ).toHaveCount(0);
});
test("sidebars resize and reopen at the desktop minimum", async ({ page }) => {
  await page.goto("/notebook/moving_average");
  const handle = page.getByRole("separator", { name: "Resize sidebar" });
  await handle.focus();
  await page.keyboard.press("ArrowRight");
  await expect(handle).toHaveAttribute("aria-valuenow", "240");
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await page.getByRole("button", { name: "Open sidebar" }).click();
  await expect(handle).toBeVisible();
  await page.setViewportSize({ width: 800, height: 600 });
  await page
    .getByRole("button", { name: "Show activity", exact: true })
    .click();
  await expect(
    page.getByRole("dialog", { name: "Branch activity" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("dialog", { name: "Branch activity" }),
  ).toHaveCount(0);
});

test("drawers and command search restore keyboard focus", async ({ page }) => {
  await page.setViewportSize({ width: 800, height: 600 });
  await page.goto("/notebook/moving_average");
  const opener = page.getByRole("button", {
    name: "Show activity",
    exact: true,
  });
  await opener.focus();
  await page.keyboard.press("Enter");
  const drawer = page.getByRole("dialog", { name: "Branch activity" });
  await expect(drawer.getByRole("button", { name: "Replay" })).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(
    drawer.getByRole("button", { name: "Hide activity drawer" }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(opener).toBeFocused();
  const commands = page.getByRole("button", { name: /Commands/ });
  await commands.focus();
  await page.keyboard.press("Control+k");
  await expect(page.getByRole("combobox")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(commands).toBeFocused();
});
