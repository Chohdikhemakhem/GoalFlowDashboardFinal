import { expect, test } from "@playwright/test";

const password = "QaOnly-Password-2026!";

async function loginAsSuperAdmin(page) {
  await page.goto("/");
  await page.getByLabel("Email").fill("qa.super_admin@invalid.example");
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Connexion" }).click();
  await expect(page.locator(".chart-grid")).toBeVisible();
}

test("Dashboard chart controls filter locally and reuse the scoped encours data", async ({ page }) => {
  await loginAsSuperAdmin(page);
  await page.waitForTimeout(300);
  const chartsRequests = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/v1/metrics/charts")) chartsRequests.push(request.url());
  });

  const qualityChart = page.locator(".chart-grid > .chart-panel").first();
  const cohort = qualityChart.getByRole("button", { name: /Cohorte 1-15/i });
  const qualityScale = () => qualityChart.locator("svg text").evaluateAll((nodes) => nodes
    .map((node) => node.textContent || "")
    .filter((text) => text.endsWith("%")));
  await expect.poll(qualityScale).not.toEqual([]);
  const allSeriesScale = await qualityScale();

  await cohort.click();
  await expect(cohort).toHaveAttribute("aria-pressed", "true");
  await expect(qualityChart.locator(".dashboard-chart-legend-item.is-selected")).toHaveCount(1);
  expect(chartsRequests).toEqual([]);
  await expect.poll(async () => (await qualityScale()).join("|"))
    .not.toBe(allSeriesScale.join("|"));

  await cohort.click();
  await expect(cohort).toHaveAttribute("aria-pressed", "false");
  await expect(qualityChart.locator(".dashboard-chart-legend-item.is-selected")).toHaveCount(0);

  const performanceChart = page.locator(".chart-grid > .chart-panel").nth(1);
  await performanceChart.getByRole("tab", { name: "Encours", exact: true }).click();
  await expect(performanceChart.locator("h3")).toContainText("Encours par agence");
  await expect(performanceChart.getByText("Encours / GLP", { exact: true })).toBeVisible();

  await performanceChart.getByRole("button", { name: "Global", exact: true }).click();
  await expect(performanceChart.locator("h3")).toContainText("Evolution encours MicroCred");
  // A dataset with one period produces a dot without an SVG curve; both are
  // valid representations of the same Encours series.
  await expect(performanceChart.locator(".recharts-bar-rectangle").first()).toBeVisible();
  await expect(performanceChart.locator(".recharts-line-dot, .recharts-line-curve")).toHaveCount(0);
});
