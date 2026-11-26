import { expect, test } from "@playwright/test";

const password = "QaOnly-Password-2026!";
const screenshotDir = process.env.QA_SCREENSHOT_DIR || "../outputs/qa_campaign_20261116/playwright";
const roles = [
  ["SUPER_ADMIN", "qa.super_admin@invalid.example"],
  ["ADMIN", "qa.admin@invalid.example"],
  ["SUPPORT", "qa.support@invalid.example"],
  ["COMMITTEE_MEMBER", "qa.committee_member@invalid.example"],
  ["PORTFOLIO_MANAGER", "gp.qa@microcred.com.tn"],
  ["AGENCY_MANAGER", "qa.agency_manager@invalid.example"],
  ["REGIONAL_MANAGER_NORD", "qa.regional_manager_nord@invalid.example"],
  ["REGIONAL_MANAGER_SUD", "qa.regional_manager_sud@invalid.example"],
];

async function login(page, email) {
  await page.goto("/");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Connexion" }).click();
  await expect(page.locator(".app-shell")).toBeVisible();
}

for (const [role, email] of roles) {
  test(`QA UI navigation - ${role}`, async ({ page }) => {
    const runtimeErrors = [];
    page.on("pageerror", error => runtimeErrors.push(error.message));
    await login(page, email);
    const menuLabels = await page.locator(".sidebar-nav .nav-item .label").allTextContents();
    expect(menuLabels.length).toBeGreaterThan(0);
    for (const label of menuLabels) {
      await page.getByRole("button", { name: label, exact: true }).click();
      await expect(page.locator(".content")).toBeVisible();
      await page.waitForTimeout(200);
    }
    expect(runtimeErrors).toEqual([]);
    await page.screenshot({ path: `${screenshotDir}/${role.toLowerCase()}-navigation.png`, fullPage: true });
  });
}

test("QA UI responsive - dashboard", async ({ page }) => {
  await login(page, "qa.super_admin@invalid.example");
  for (const [name, width, height] of [
    ["mobile-390", 390, 844], ["mobile-430", 430, 932], ["tablet-768", 768, 1024],
    ["tablet-1024", 1024, 768], ["desktop-1366", 1366, 768], ["desktop-1920", 1920, 1080],
  ]) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(250);
    const dimensions = await page.evaluate(() => ({ width: window.innerWidth, scrollWidth: document.documentElement.scrollWidth }));
    expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.width + 1);
    const legends = page.locator(".dashboard-chart-legend");
    for (let index = 0; index < await legends.count(); index += 1) {
      const box = await legends.nth(index).boundingBox();
      expect(box?.width || 0).toBeLessThanOrEqual(width);
      const viewport = legends.nth(index).locator("xpath=preceding-sibling::*[contains(@class, 'chart-viewport')][1]");
      const viewportBox = await viewport.boundingBox();
      expect(box?.y || 0).toBeGreaterThanOrEqual(viewportBox?.y + viewportBox?.height || 0);
    }
    const panels = page.locator(".chart-grid > .chart-panel");
    for (let index = 1; index < await panels.count(); index += 1) {
      const previousBox = await panels.nth(index - 1).boundingBox();
      const currentBox = await panels.nth(index).boundingBox();
      expect(currentBox?.y || 0).toBeGreaterThanOrEqual(previousBox?.y + previousBox?.height || 0);
    }
    await page.screenshot({ path: `${screenshotDir}/${name}.png`, fullPage: true });
  }
});
