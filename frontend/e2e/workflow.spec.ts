import { mkdirSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { expect, type Page, test } from "@playwright/test";
import { freePort, SwitchyardServer } from "./server";

// The planner's whole workflow against the installed application:
// introduce a disruption, inspect the conflict, repair it by hand, validate,
// compare scenarios, undo and redo, survive a stale edit, restart and reopen.
//
// SWITCHYARD_BIN is the `switchyard` command to test (scripts/e2e.sh installs
// it from the release bundle). SWITCHYARD_SHOTS is where screenshots go.

const command = process.env.SWITCHYARD_BIN ?? resolve(import.meta.dirname, "../../.venv/bin/switchyard");
const shots = process.env.SWITCHYARD_SHOTS ?? resolve(import.meta.dirname, "../test-results/screenshots");

// Trains of the generated regional sample (seed 1). 2K51-0527 and 2R01-0515
// meet on the single line between Fenwick and Ravensmoor.
const DELAYED = "2K51-0527";
const OPPOSING = "2R01-0515";

async function shot(page: Page, name: string): Promise<void> {
  await page.screenshot({ path: join(shots, `${name}.png`) });
}

function revision(page: Page) {
  return page.getByTestId("revision");
}

async function expectState(page: Page, rev: number, verdict: "Feasible" | "Conflicted"): Promise<void> {
  await expect(revision(page)).toContainText(`Revision ${rev}`);
  await expect(revision(page).getByTestId("verdict")).toHaveText(verdict);
}

async function apply(page: Page): Promise<void> {
  const button = page.getByTestId("apply");
  await expect(button).toBeEnabled();
  await button.click();
  await expect(page.getByTestId("draft")).toHaveCount(0);
}

async function openPanel(page: Page, name: "Issues" | "Train" | "Disruptions" | "History"): Promise<void> {
  await page.getByRole("tab", { name: new RegExp(`^${name}`) }).click();
}

async function openView(page: Page, name: "Time–distance" | "Occupation" | "Network" | "Compare"): Promise<void> {
  await page.getByRole("button", { name, exact: true }).click();
}

test("plan, repair, compare, undo, restart and reopen", async ({ page }) => {
  mkdirSync(shots, { recursive: true });
  const workdir = mkdtempSync(join(tmpdir(), "switchyard-e2e-"));
  const server = new SwitchyardServer(command, join(workdir, "plan.sqlite"), await freePort());

  // Everything the page loads must come from the local server.
  const foreign: string[] = [];
  const problems: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (!["blob:", "data:"].includes(url.protocol) && url.host !== `127.0.0.1:${server.port}`) {
      foreign.push(request.url());
    }
  });
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    // A failed request is logged by the browser; the stale commit below is expected to get a 409.
    if (message.type() === "error" && !message.text().includes("409")) {
      problems.push(message.text());
    }
  });

  await server.start();
  try {
    // --- a new scenario --------------------------------------------------------------------
    await page.goto(server.url);
    await expect(page.getByRole("heading", { name: "Welcome to Switchyard" })).toBeVisible();
    await shot(page, "01-welcome");
    await page.getByRole("button", { name: "Create", exact: true }).click();
    await expectState(page, 1, "Feasible");
    await expect(page.locator("[data-testid=time-distance] polyline.train").first()).toBeVisible();
    await shot(page, "02-timetable");

    // --- introduce a disruption: 2K51 leaves Ravensmoor five minutes late -----------------
    await openPanel(page, "Train");
    await page.getByLabel("Train", { exact: true }).selectOption(DELAYED);
    await page.getByRole("button", { name: "Add delay to draft" }).click();
    await expect(page.getByTestId("draft-op")).toHaveCount(2);
    await expect(page.getByTestId("preview-summary")).toContainText("1 new");
    await shot(page, "03-delay-preview");
    await apply(page);
    await expectState(page, 2, "Conflicted");

    // --- inspect the conflict ------------------------------------------------------------
    await openPanel(page, "Issues");
    const conflict = page.getByTestId("conflict");
    await expect(conflict).toHaveCount(1);
    await expect(conflict).toContainText(/opposing movement/i);
    await expect(conflict).toContainText(OPPOSING);
    await conflict.getByRole("button").click();
    await expect(conflict).toHaveClass(/selected/);
    await expect(page.locator("[data-testid=time-distance] .conflict-mark.selected")).toHaveCount(1);
    await shot(page, "04-conflict");
    await openView(page, "Network");
    await expect(page.locator("[data-testid=schematic] .section.conflicted")).not.toHaveCount(0);
    await shot(page, "05-network");

    // --- try a platform change and drop it: the preview shows what would happen -----------
    await openView(page, "Occupation");
    await page.getByLabel("Station", { exact: true }).selectOption({ label: "Fenwick" });
    const bar = page.getByTestId("row-FNW.1").locator(`[data-testid^="bar-${OPPOSING}-"]`);
    const from = await bar.boundingBox();
    const to = await page.getByTestId("row-FNW.2").locator(".row-bg").boundingBox();
    if (from === null || to === null) {
      throw new Error("occupation bars are not visible");
    }
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await page.mouse.down();
    await page.mouse.move(from.x + from.width / 2, to.y + to.height / 2, { steps: 8 });
    await page.mouse.up();
    await expect(page.getByTestId("draft-op")).toContainText(`${OPPOSING} c4: track FNW.2`);
    await expect(page.getByTestId("apply")).toBeEnabled();
    await shot(page, "06-platform-preview");
    await page.getByRole("button", { name: "Discard", exact: true }).click();
    await expect(page.getByTestId("draft")).toHaveCount(0);

    // --- repair by hand: hold 2R01 at Fenwick for five more minutes ----------------------
    await openView(page, "Time–distance");
    await openPanel(page, "Train");
    await page.getByLabel("Train", { exact: true }).selectOption(OPPOSING);
    await page.getByTestId(`handle-${OPPOSING}-c4-dep`).click();
    for (let i = 0; i < 5; i += 1) {
      await page.keyboard.press("Alt+Shift+ArrowRight");
    }
    await expect(page.getByTestId("draft-op")).toHaveText(new RegExp(`${OPPOSING}: shift \\+300 s from c4 dep`));
    await expect(page.getByTestId("preview-summary")).toContainText("1 resolved");
    await expect(page.getByTestId("preview-summary").getByTestId("verdict").last()).toHaveText("Feasible");
    await shot(page, "07-repair-preview");
    await page.getByLabel("Change description").fill("Hold 2R01 at Fenwick for the late 2K51");
    await apply(page);

    // --- validate ------------------------------------------------------------------------
    await expectState(page, 3, "Feasible");
    await openPanel(page, "Issues");
    await expect(page.getByText("Every conflict, rule and coverage check passes.")).toBeVisible();
    await shot(page, "08-repaired");

    // Exports of the validated revision.
    await page.getByRole("button", { name: "Export ▾" }).click();
    const reportDownload = page.waitForEvent("download");
    await page.getByRole("menuitem", { name: "Report (HTML)" }).click();
    const report = await reportDownload;
    expect(report.suggestedFilename()).toBe("switchyard-1-r3.html");
    await report.saveAs(join(shots, "report-r3.html"));
    expect(readFileSync(join(shots, "report-r3.html"), "utf8")).toContain("FEASIBLE");
    await page.getByRole("button", { name: "Export ▾" }).click();
    const csvDownload = page.waitForEvent("download");
    await page.getByRole("menuitem", { name: "Timetable (CSV)" }).click();
    const csvPath = join(workdir, "timetable.csv");
    await (await csvDownload).saveAs(csvPath);
    expect(readFileSync(csvPath, "utf8").split("\r\n")[0]).toBe(
      "train,headcode,category,call,location,track,activity,arr,dep,min_dwell_s",
    );

    // --- compare with the original timetable ----------------------------------------------
    await openView(page, "Compare");
    await expect(page.getByLabel("Comparison base revision")).toHaveValue("1");
    const kpis = page.getByTestId("kpis");
    await expect(kpis).toContainText("Destination delay");
    await expect(kpis).toContainText("+10 min");
    await expect(page.getByTestId("call-changes")).toContainText(OPPOSING);
    await shot(page, "09-compare-revisions");

    // ... and with another scenario: the disrupted timetable, branched and left unrepaired.
    await openPanel(page, "History");
    await page.getByTestId("revision-2").getByRole("button", { name: "Branch…" }).click();
    await page.getByLabel("Branch name").fill("Unrepaired");
    await page.getByRole("button", { name: "Create branch" }).click();
    await expect(page.getByLabel("Scenario", { exact: true })).toHaveValue("2");
    await expectState(page, 1, "Conflicted");
    await page.getByLabel("Comparison base scenario").selectOption({ label: "Regional network" });
    await expect(page.getByLabel("Comparison base revision")).toHaveValue("3");
    await expect(kpis).toContainText("0 resolved · 1 new");
    await shot(page, "10-compare-scenarios");
    await page.getByLabel("Scenario", { exact: true }).selectOption({ label: "Regional network" });
    await expectState(page, 3, "Feasible");

    // --- undo and redo ---------------------------------------------------------------------
    await page.getByRole("button", { name: "↶ Undo" }).click();
    await expectState(page, 4, "Conflicted");
    await page.getByRole("button", { name: "↷ Redo" }).click();
    await expectState(page, 5, "Feasible");
    await openPanel(page, "History");
    await expect(page.getByTestId("history").locator(".revision")).toHaveCount(5);
    await shot(page, "11-history");

    // --- a stale edit: the scenario changes elsewhere while a draft is open ---------------
    await openPanel(page, "Disruptions");
    await page.getByLabel("Resource type").selectOption("section");
    await page.getByLabel("Closed resource").selectOption({ index: 1 });
    await page.getByLabel("Disruption start").fill("04:10");
    await page.getByLabel("Disruption start").press("Enter");
    await page.getByLabel("Disruption end").fill("04:20");
    await page.getByLabel("Disruption end").press("Enter");
    await page.getByRole("button", { name: "Add to draft" }).click();
    await expect(page.getByTestId("apply")).toBeEnabled();
    const status = await page.evaluate(async () => {
      const token = document.querySelector<HTMLMetaElement>('meta[name="switchyard-token"]')?.content ?? "";
      const headers = { "Content-Type": "application/json", "X-Switchyard-Token": token };
      const doc = await (await fetch("/api/scenarios/1/revisions/5/document", { headers })).json();
      const call = doc.trains["2K13-1100"].path[0];
      const response = await fetch("/api/scenarios/1/edits", {
        method: "POST",
        headers,
        body: JSON.stringify({
          base_rev: 5,
          label: "Changed from another window",
          operations: [
            {
              op: "put_disruption",
              id: "delay-elsewhere",
              disruption: { kind: "delay", train: "2K13-1100", call: call.id, event: "dep", not_before: call.dep },
            },
          ],
        }),
      });
      return response.status;
    });
    expect(status).toBe(201);
    await page.getByTestId("apply").click();
    await expect(page.getByTestId("set-aside")).toContainText("now at revision 6");
    await expect(page.getByTestId("draft")).toHaveCount(0);
    await shot(page, "12-stale-draft");
    await page.getByRole("button", { name: "Review on revision 6" }).click();
    await expect(page.getByTestId("draft-op")).toContainText("close ");
    await apply(page);
    await expectState(page, 7, "Feasible");

    // --- restart the server and reopen the project ------------------------------------------
    await server.stop();
    await server.start();
    await page.reload();
    await expect(page.getByLabel("Scenario", { exact: true })).toHaveValue("1");
    await expectState(page, 7, "Feasible");
    await openPanel(page, "History");
    await expect(page.getByTestId("history").locator(".revision")).toHaveCount(7);
    await expect(page.getByTestId("revision-3")).toContainText("Hold 2R01 at Fenwick for the late 2K51");
    await expect(page.getByRole("button", { name: "↶ Undo" })).toBeEnabled();
    await expect(page.getByLabel("Scenario", { exact: true }).locator("option")).toHaveText([
      "Regional network",
      "Unrepaired",
    ]);
    await openView(page, "Time–distance");
    await shot(page, "13-reopened");
    await page.getByRole("button", { name: "↶ Undo" }).click();
    await expectState(page, 8, "Feasible");
  } finally {
    await server.stop();
  }

  expect(foreign, "requests that left the local server").toEqual([]);
  expect(problems, "page errors").toEqual([]);
});
