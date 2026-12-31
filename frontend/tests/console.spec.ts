import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const runtimeErrors = new WeakMap<Page, string[]>();
test.beforeEach(async ({ page }) => {
  const errors: string[] = [];
  runtimeErrors.set(page, errors);
  page.on("pageerror", (error) => errors.push(error.message));
});
test.afterEach(async ({ page }) => {
  expect(runtimeErrors.get(page)).toEqual([]);
});

async function login(page: Page, key = "e2e-admin-key", target = "assets") {
  await page.goto(target);
  await page.getByRole("textbox", { name: "API Key", exact: true }).fill(key);
  await page.getByRole("button", { name: "连接工作空间", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "素材库", exact: true }),
  ).toBeVisible();
}
async function nav(page: Page, label: string) {
  await page
    .getByRole("navigation", { name: "主要导航" })
    .getByRole("link", { name: label, exact: true })
    .click();
}

test("invalid credentials are rejected and a real project credential signs in", async ({
  page,
}) => {
  await page.goto("assets");
  await page
    .getByRole("textbox", { name: "API Key", exact: true })
    .fill("invalid-key");
  await page.getByRole("button", { name: "连接工作空间", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Invalid API key");
  await page
    .getByRole("textbox", { name: "API Key", exact: true })
    .fill("e2e-admin-key");
  await page.getByRole("button", { name: "连接工作空间", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "素材库", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("E2E 临时测试项目", { exact: true }),
  ).toBeVisible();
});

test("asset filters, detail content, title edit and revision enqueue use the API", async ({
  page,
}) => {
  await login(page);
  await page
    .getByRole("textbox", { name: "搜索素材标题" })
    .fill("E2E 产品说明");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "E2E 产品说明", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "E2E 修订示例", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "E2E 产品说明", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "素材详情" });
  await expect(
    drawer.getByText("测试产品的使用说明与安全提示。", { exact: true }).first(),
  ).toBeVisible();
  await expect(drawer.getByLabel("发布版本")).toHaveValue("");
  await drawer.getByRole("button", { name: "信息与标签", exact: true }).click();
  await drawer
    .getByRole("textbox", { name: "素材标题", exact: true })
    .fill("E2E 产品说明已编辑");
  const edited = page.waitForResponse(
    (response) =>
      response.url().endsWith("/v1/assets/e2e-asset-0") &&
      response.request().method() === "PATCH",
  );
  await drawer.getByRole("button", { name: "保存信息", exact: true }).click();
  expect((await edited).status()).toBe(200);
  await expect(
    drawer.getByText("素材信息已更新。", { exact: true }),
  ).toBeVisible();
  await drawer.getByRole("button", { name: "内容修订", exact: true }).click();
  await drawer.getByRole("textbox", { name: "修订内容（JSON）" }).fill(
    JSON.stringify({
      parent_chunks: [
        {
          parent_id: "e2e-parent-0",
          text: "E2E 修订后的完整父块内容。",
          heading_path: "使用说明",
        },
      ],
    }),
  );
  page.once("dialog", (dialog) => dialog.accept());
  const revision = page.waitForResponse(
    (response) =>
      response.url().endsWith("/revisions") &&
      response.request().method() === "POST",
  );
  await drawer.getByRole("button", { name: "提交修订并重新索引" }).click();
  expect((await revision).status()).toBe(202);
  await expect(drawer.getByText(/修订已入队/)).toBeVisible();
  await expect(
    drawer.getByText("当前存在可用发布版本", { exact: true }),
  ).toBeVisible();
  await drawer.getByRole("button", { name: "关闭详情" }).click();
});

test("text upload is accepted and visible in real asset and job lists", async ({
  page,
}) => {
  await login(page);
  await nav(page, "上传中心");
  await page.locator("input[type=file]").setInputFiles({
    name: "e2e-upload.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Explicit temporary E2E upload fixture."),
  });
  const response = page.waitForResponse(
    (item) =>
      item.url().endsWith("/v1/assets") && item.request().method() === "POST",
  );
  await page
    .getByRole("button", { name: "开始上传 1 项", exact: true })
    .click();
  expect((await response).status()).toBe(202);
  await expect(page.getByText("已入队", { exact: true })).toBeVisible();
  await nav(page, "处理任务");
  await expect(
    page.getByRole("link", { name: "e2e-upload.txt", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "e2e-upload.txt", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "素材详情" })).toBeVisible();
  await expect(page.getByText("内容尚未发布", { exact: true })).toBeVisible();
});

test("failed revision exposes the latest error while retaining the prior published version", async ({
  page,
}) => {
  await login(page);
  await page.getByRole("button", { name: "E2E 修订示例", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "素材详情" });
  await expect(
    drawer.getByText("当前存在可用发布版本", { exact: true }),
  ).toBeVisible();
  await expect(drawer.getByText(/最新任务有错误/)).toBeVisible();
  await drawer.getByText("查看任务错误", { exact: true }).click();
  await expect(
    drawer.locator("pre").filter({ hasText: "E2E_TEST_FAILURE" }),
  ).toBeVisible();
  await expect(drawer.getByLabel("发布版本").locator("option")).toHaveCount(2);
  await expect(
    drawer.getByText("测试产品的使用说明与安全提示。", { exact: true }).first(),
  ).toBeVisible();
});

test("tag creation and instance config save persist through the API", async ({
  page,
}) => {
  await login(page);
  await nav(page, "标签管理");
  await page
    .getByRole("textbox", { name: "标签名称", exact: true })
    .fill("E2E 新建图片标签");
  const created = page.waitForResponse(
    (response) =>
      response.url().endsWith("/v1/admin/tags") &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "创建标签", exact: true }).click();
  expect((await created).status()).toBe(201);
  await expect(
    page.getByRole("cell", { name: "E2E 新建图片标签", exact: true }),
  ).toBeVisible();
  await nav(page, "模型与配置");
  await page.locator("#bge_m3_timeout_s").fill("121");
  page.once("dialog", (dialog) => dialog.accept());
  const saved = page.waitForResponse(
    (response) =>
      response.url().endsWith("/v1/admin/config") &&
      response.request().method() === "PATCH",
  );
  await page.getByRole("button", { name: "保存配置", exact: true }).click();
  const savedResponse = await saved;
  expect(savedResponse.status()).toBe(200);
  expect(savedResponse.request().postDataJSON()).toEqual({
    values: { bge_m3_timeout_s: 121 },
  });
  await expect(page.getByText(/配置已保存/)).toBeVisible();
});

test("voice authorization creation and confirmed revocation use isolated records", async ({
  page,
}) => {
  await login(page);
  await nav(page, "声音授权");
  await page
    .getByRole("textbox", { name: "授权引用", exact: true })
    .fill("e2e-voice-consent");
  await page
    .getByRole("textbox", { name: "证据引用", exact: true })
    .fill("e2e-evidence-record");
  await page.getByRole("button", { name: "登记授权", exact: true }).click();
  const row = page.getByRole("row").filter({ hasText: "e2e-voice-consent" });
  await expect(row.getByText("有效", { exact: true })).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await row.getByRole("button", { name: "撤销", exact: true }).click();
  await expect(row.getByText("已撤销", { exact: true })).toBeVisible();
});

test("guide has no automatic model request and debug is explicitly triggered", async ({
  page,
}) => {
  await login(page);
  let searches = 0;
  page.on("request", (request) => {
    if (request.url().includes("/v1/assets/search")) searches++;
  });
  await nav(page, "API 调用指南");
  await expect(
    page.getByRole("heading", { name: "API 调用指南", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "语义检索", exact: true }).click();
  await page.getByRole("button", { name: "cURL · Bash", exact: true }).click();
  await expect(page.locator(".code-panel")).toContainText("$API_KEY");
  expect(searches).toBe(0);
  await page
    .getByRole("textbox", { name: "素材 ID", exact: true })
    .fill("e2e-asset-1");
  const status = page.waitForResponse((response) =>
    response.url().endsWith("/v1/assets/e2e-asset-1/status"),
  );
  await page.getByRole("button", { name: "发送请求", exact: true }).click();
  expect((await status).status()).toBe(200);
  await expect(page.getByText("HTTP 200", { exact: true })).toBeVisible();
  expect(searches).toBe(0);
});

test("client credentials hide management routes and reject direct admin navigation", async ({
  page,
}) => {
  await login(page, "e2e-client-key");
  const navigation = page.getByRole("navigation", { name: "主要导航" });
  await expect(
    navigation.getByRole("link", { name: "标签管理", exact: true }),
  ).toHaveCount(0);
  await expect(
    navigation.getByRole("link", { name: "模型与配置", exact: true }),
  ).toHaveCount(0);
  await page.goto("settings");
  await expect(
    page.getByRole("heading", { name: "素材库", exact: true }),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/console\/assets$/);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "素材库", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => sessionStorage.getItem("asset-console-session")),
  ).toBe("e2e-client-key");
});

test("pending upload prompts before logout and clears the session after confirmation", async ({
  page,
}) => {
  await login(page);
  await nav(page, "上传中心");
  await page.locator("input[type=file]").setInputFiles({
    name: "e2e-not-submitted.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Pending fixture, never submitted."),
  });
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.getByRole("button", { name: "退出登录", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "上传中心", exact: true }),
  ).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "退出登录", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "欢迎回来", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => sessionStorage.getItem("asset-console-session")),
  ).toBeNull();
});

test("desktop and 375px navigation render without page-level horizontal overflow", async ({
  page,
}) => {
  await login(page);
  await expect(
    page.getByRole("heading", { name: "素材库", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "E2E 修订示例", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: "test-results/desktop-assets.png",
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(
    page.getByRole("button", { name: "打开导航", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "打开导航", exact: true }).click();
  await nav(page, "API 调用指南");
  await expect(
    page.getByRole("heading", { name: "API 调用指南", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "打开导航", exact: true }).click();
  await nav(page, "素材库");
  await expect(
    page.getByRole("button", { name: "E2E 修订示例", exact: true }),
  ).toBeVisible();
  await expect
    .poll(() =>
      page
        .locator(".sidebar")
        .evaluate((element) => element.getBoundingClientRect().right),
    )
    .toBeLessThanOrEqual(0);
  await page.screenshot({
    path: "test-results/mobile-assets.png",
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});

test("key screens have no critical or serious accessibility violations", async ({
  page,
}) => {
  async function audit(screen: string) {
    const result = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    const violations = result.violations.filter((violation) =>
      ["critical", "serious"].includes(violation.impact || ""),
    );
    expect
      .soft(
        violations.map((violation) => ({
          screen,
          id: violation.id,
          impact: violation.impact,
          description: violation.description,
          nodes: violation.nodes.map((node) => ({
            target: node.target,
            summary: node.failureSummary,
          })),
        })),
      )
      .toEqual([]);
  }
  await page.goto("assets");
  await expect(
    page.getByRole("heading", { name: "欢迎回来", exact: true }),
  ).toBeVisible();
  await audit("login");
  await page
    .getByRole("textbox", { name: "API Key", exact: true })
    .fill("e2e-admin-key");
  await page.getByRole("button", { name: "连接工作空间", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "E2E 修订示例", exact: true }),
  ).toBeVisible();
  await audit("assets");
  await nav(page, "上传中心");
  await expect(
    page.getByRole("heading", { name: "上传中心", exact: true }),
  ).toBeVisible();
  await audit("upload");
  await page.locator("input[type=file]").setInputFiles({
    name: "e2e-a11y.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Accessibility-only fixture, never uploaded."),
  });
  await audit("upload-with-queue");
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "清空队列", exact: true }).click();
  await nav(page, "API 调用指南");
  await expect(
    page.getByRole("heading", { name: "API 调用指南", exact: true }),
  ).toBeVisible();
  await audit("guide");
});

test("download preserves the original file extension and filename", async ({
  page,
}) => {
  await login(page);
  await page.getByRole("button", { name: "E2E 修订示例", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "素材详情" });
  await expect(
    drawer.getByRole("button", { name: "下载原件", exact: true }),
  ).toBeVisible();
  const received = page.waitForEvent("download");
  await drawer.getByRole("button", { name: "下载原件", exact: true }).click();
  const download = await received;
  expect(download.suggestedFilename()).toBe("sample-1.txt");
  expect(await download.failure()).toBeNull();
});

test("semantic hit opens the matching published version and highlights the character range", async ({
  page,
}) => {
  await page.route("**/v1/assets/search", async (route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          {
            asset_id: "e2e-asset-1",
            version: "e2e-version-1",
            parent_id: "e2e-parent-1",
            child_id: "e2e-child-1",
            start_char: 0,
            end_char: 4,
            excerpt: "测试产品",
            type: "text",
            title: "E2E 显式测试检索命中",
            target_type: "text_child",
            heading_path: "使用说明",
            tag_ids: ["e2e-text-tag"],
            score: 0.95,
            metadata: {},
          },
        ],
      }),
    });
  });
  await login(page);
  await page.getByRole("button", { name: "语义检索", exact: true }).click();
  await page
    .getByRole("textbox", { name: "语义检索内容", exact: true })
    .fill("显式测试检索查询");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  const detailResponse = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      response.request().method() === "GET" &&
      url.pathname === "/v1/assets/e2e-asset-1" &&
      url.searchParams.get("version_id") === "e2e-version-1"
    );
  });
  await page
    .locator(".search-result")
    .filter({ hasText: "E2E 显式测试检索命中" })
    .click();
  const response = await detailResponse;
  expect(response.status()).toBe(200);
  expect((await response.json()).version).toBe("e2e-version-1");
  const drawer = page.getByRole("dialog", { name: "素材详情" });
  await expect(drawer.getByLabel("发布版本")).toHaveValue("e2e-version-1");
  await expect(
    drawer.getByText("已定位检索命中", { exact: true }),
  ).toBeVisible();
  await expect(drawer.locator(".matched-content mark")).toHaveText("测试产品");
});
