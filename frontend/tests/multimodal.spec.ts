import { expect, test, type APIRequestContext } from "@playwright/test";
import path from "node:path";

const api = process.env.PLAYWRIGHT_API_URL ?? "http://localhost:8000";
let created: string[] = [];
async function ready(request: APIRequestContext, id: string) {
  await expect
    .poll(
      async () => {
        const response = await request.get(`${api}/multimodal/assets/${id}`);
        const asset = await response.json();
        if (asset.status === "failed") throw new Error(asset.error);
        return asset.status;
      },
      { timeout: 120_000, intervals: [500, 1000, 2000] },
    )
    .toBe("ready");
}

test.afterEach(async ({ request }) => {
  for (const id of created)
    await request.delete(`${api}/multimodal/assets/${id}`);
  created = [];
});

test("upload, filter, search, reindex and remove document evidence", async ({
  page,
  request,
}) => {
  const claim = `CL-TEST-${Date.now()}`;
  const filename = `statement-${Date.now()}.txt`;
  await page.goto("/multimodal");
  await page.getByRole("tab", { name: "Manage library" }).click();
  await page.getByLabel("Evidence files").setInputFiles({
    name: filename,
    mimeType: "text/plain",
    buffer: Buffer.from(
      "A rear-end vehicle collision damaged the policyholder's car. Claim evidence.",
    ),
  });
  await page.getByLabel("Entity ID", { exact: true }).fill(claim);
  const uploadResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/multimodal/assets") &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Upload and index" }).click();
  const asset = await (await uploadResponse).json();
  created.push(asset.id);
  await ready(request, asset.id);
  await page.getByRole("button", { name: "Refresh library" }).click();
  await expect(
    page.getByRole("heading", { name: filename, exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Search evidence" }).click();
  await page
    .getByLabel("Search evidence", { exact: true })
    .fill("automobile crash and collision damage");
  await page.getByLabel("Filter by claim").fill(claim);
  await page.getByLabel("Media type").selectOption("document");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: filename, exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Open source", exact: true }),
  ).toHaveAttribute("href", `${api}${asset.content_url}`);
  await page.screenshot({
    path: "test-results/multimodal-search.png",
    fullPage: true,
  });
  await page.getByRole("tab", { name: "Manage library" }).click();
  const retry = page.waitForResponse((response) =>
    response.url().endsWith(`/assets/${asset.id}/reindex`),
  );
  await page
    .getByRole("button", { name: `Reindex ${filename}`, exact: true })
    .click();
  expect((await retry).status()).toBe(202);
  await ready(request, asset.id);
  await page.getByRole("button", { name: "Refresh library" }).click();
  const removal = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/assets/${asset.id}`) &&
      response.request().method() === "DELETE",
  );
  await page
    .getByRole("button", { name: `Delete ${filename}`, exact: true })
    .click();
  expect((await removal).status()).toBe(200);
  await expect(
    page.getByRole("heading", { name: filename, exact: true }),
  ).toHaveCount(0);
});

test("reference-image search returns the uploaded visual source", async ({
  page,
  request,
}) => {
  const name = `visual-${Date.now()}.png`;
  const source = path.join(process.cwd(), "tests/fixtures/red.png");
  const response = await request.post(`${api}/multimodal/assets`, {
    multipart: {
      file: {
        name,
        mimeType: "image/png",
        buffer: await (await import("node:fs/promises")).readFile(source),
      },
    },
  });
  expect(response.status()).toBe(202);
  const asset = await response.json();
  created.push(asset.id);
  await ready(request, asset.id);
  await page.goto("/multimodal");
  await page.getByRole("button", { name: "Use a reference image" }).click();
  await page
    .getByLabel("Reference image", { exact: true })
    .setInputFiles(source);
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  await expect(page.getByRole("img", { name, exact: true })).toBeVisible();
});

test("mobile layout has no horizontal page overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/multimodal");
  await expect(
    page.getByRole("heading", { name: "Find the evidence behind the answer." }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Manage library" }).click();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "test-results/multimodal-mobile.png",
    fullPage: true,
  });
});

test("unsupported uploads show an actionable error", async ({ page }) => {
  await page.goto("/multimodal");
  await page.getByRole("tab", { name: "Manage library" }).click();
  await page.getByLabel("Evidence files").setInputFiles({
    name: "unsupported.exe",
    mimeType: "application/octet-stream",
    buffer: Buffer.from("test"),
  });
  await page.getByRole("button", { name: "Upload and index" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Unsupported format .exe" })).toContainText(
    "Unsupported format .exe",
  );
});

test("Ask renders attributed media from a fused SSE answer", async ({
  page,
  request,
}) => {
  const name = `fused-evidence-${Date.now()}.txt`;
  const upload = await request.post(`${api}/multimodal/assets`, {
    multipart: {
      file: {
        name,
        mimeType: "text/plain",
        buffer: Buffer.from("A collision statement for this claim."),
      },
    },
  });
  const asset = await upload.json();
  created.push(asset.id);
  await ready(request, asset.id);
  const result = {
    question: "Compile the case file",
    intent: "Gather evidence",
    summary: "One claim and its recorded statement.",
    sources: ["postgres:insurance", "media:library"],
    final_alias: "case_file",
    columns: ["claim_no"],
    rows: [{ claim_no: "CL-TEST" }],
    row_count: 1,
    attribution: true,
    column_sources: { claim_no: ["postgres:insurance"] },
    media: [
      {
        asset_id: asset.id,
        name,
        modality: "document",
        content_url: asset.content_url,
        source: asset.source,
        excerpt: "A collision statement for this claim.",
        score: 0.8,
        start: null,
        end: null,
        page: null,
      },
    ],
  };
  await page.route(`${api}/query`, (route) =>
    route.fulfill({
      json: { run_id: "ui-evidence-test" },
      headers: { "Access-Control-Allow-Origin": "*" },
    }),
  );
  await page.route(`${api}/query/ui-evidence-test/stream`, (route) =>
    route.fulfill({
      contentType: "text/event-stream",
      headers: { "Access-Control-Allow-Origin": "*" },
      body: `event: done\ndata: ${JSON.stringify({ result, metrics: { planning_ms: 10, execution_ms: 20, subquery_count: 2, total_rows: 1, retries: 0, valid: true } })}\n\n`,
    }),
  );
  await page.goto("/");
  await page.getByRole("button", { name: "Run query", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Supporting evidence" }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Open source", exact: true }),
  ).toHaveAttribute("href", `${api}${asset.content_url}`);
});
