import { expect, test, type APIRequestContext } from "@playwright/test";
import { execFileSync } from "node:child_process";
import path from "node:path";

const api = process.env.PLAYWRIGHT_API_URL ?? "http://localhost:8000";
const bucket = `browser-test-${Date.now()}`;
let fixture: {
  bucket: string;
  prefix: string;
  claim: string;
  document_key: string;
  document_name: string;
  image_name: string;
};
let created: string[] = [];
const fixtureCommand = (...args: string[]) =>
  execFileSync(
    "uv",
    [
      "run",
      "--project",
      "../backend",
      "--extra",
      "multimodal",
      "python",
      "tests/fixtures/object_store.py",
      ...args,
    ],
    { encoding: "utf8" },
  );
const config = () => ({
  name: `minio:${bucket}`,
  endpoint: "localhost:59000",
  bucket,
  prefix: "claims/",
  access_key: "crossquery",
  secret_key: "crossquery-local-dev",
  secure: false,
  sync_interval_seconds: 60,
});
async function ready(request: APIRequestContext, id: string) {
  await expect
    .poll(
      async () => {
        const source = await (
          await request.get(`${api}/multimodal/sources`)
        ).json();
        const current = source.find((value: { id: string }) => value.id === id);
        if (current?.status === "failed") throw new Error(current.error);
        const assets = await (
          await request.get(`${api}/multimodal/assets?source_id=${id}`)
        ).json();
        return (
          current?.status === "connected" &&
          assets.assets.length >= 2 &&
          assets.assets.every(
            (asset: { status: string }) => asset.status === "ready",
          )
        );
      },
      { timeout: 120000, intervals: [500, 1000, 2000] },
    )
    .toBe(true);
  return (
    await (await request.get(`${api}/multimodal/assets?source_id=${id}`)).json()
  ).assets;
}
async function connect(request: APIRequestContext) {
  const response = await request.post(`${api}/multimodal/sources`, {
    data: config(),
  });
  expect(response.status()).toBe(202);
  const source = await response.json();
  created.push(source.id);
  await ready(request, source.id);
  return source;
}
test.beforeAll(() => {
  fixture = JSON.parse(fixtureCommand("create", bucket));
});
test.afterEach(async ({ request }) => {
  for (const id of created) {
    await expect
      .poll(async () => {
        const response = await request.delete(
          `${api}/multimodal/sources/${id}`,
        );
        return response.status();
      })
      .toBe(200);
  }
  created = [];
});
test.afterAll(() => {
  fixtureCommand("delete", bucket);
});

test("connect MinIO in Connections and search existing bucket evidence", async ({
  page,
  request,
}) => {
  await page.goto("/connections");
  await page.getByLabel("Connection type").selectOption("minio");
  await page.getByLabel("Connection name").fill(config().name);
  await page.getByLabel("Object store endpoint").fill(config().endpoint);
  await page.getByLabel("Bucket", { exact: true }).fill(bucket);
  await page.getByLabel("Object prefix").fill("claims/");
  await page
    .getByLabel("Access key", { exact: true })
    .fill(config().access_key);
  await page
    .getByLabel("Secret key", { exact: true })
    .fill(config().secret_key);
  const response = page.waitForResponse(
    (value) =>
      value.url().endsWith("/multimodal/sources") &&
      value.request().method() === "POST",
  );
  await page
    .getByRole("button", { name: "Add connection", exact: true })
    .click();
  const source = await (await response).json();
  created.push(source.id);
  await ready(request, source.id);
  await page.goto("/multimodal");
  await expect(
    page.getByRole("button", { name: "Upload and index" }),
  ).toHaveCount(0);
  await page.getByRole("tab", { name: "Sources & evidence" }).click();
  await page
    .getByRole("button", { name: `Browse ${config().name}`, exact: true })
    .click();
  await expect(
    page.getByRole("cell", { name: fixture.document_key, exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Search evidence" }).click();
  await page.getByLabel("Search source").selectOption(source.id);
  await page
    .getByLabel("Search evidence", { exact: true })
    .fill("automobile collision damage");
  await page.getByLabel("Filter by claim").fill(fixture.claim);
  await page.getByLabel("Media type").selectOption("document");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: fixture.document_name, exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: "test-results/multimodal-source-search.png",
    fullPage: true,
  });
});

test("bucket sync discovers newly added objects without app uploads", async ({
  page,
  request,
}) => {
  const source = await connect(request);
  const filename = `new-statement-${Date.now()}.txt`;
  fixtureCommand(
    "add",
    bucket,
    `claims/CL-2024-90001/${filename}`,
    "New collision evidence already in the source bucket",
  );
  await page.goto("/multimodal");
  await page.getByRole("tab", { name: "Sources & evidence" }).click();
  await page
    .getByRole("button", { name: `Sync ${config().name}`, exact: true })
    .click();
  await expect
    .poll(
      async () => {
        const data = await (
          await request.get(`${api}/multimodal/assets?source_id=${source.id}`)
        ).json();
        return data.assets.some(
          (asset: { name: string; status: string }) =>
            asset.name === filename && asset.status === "ready",
        );
      },
      { timeout: 30000 },
    )
    .toBe(true);
  await page.getByRole("button", { name: "Refresh library" }).click();
  await expect(
    page.getByRole("heading", { name: filename, exact: true }),
  ).toBeVisible();
});

test("reference-image query retrieves an object from the connected bucket", async ({
  page,
  request,
}) => {
  const source = await connect(request);
  await page.goto("/multimodal");
  await page.getByRole("button", { name: "Use a reference image" }).click();
  await page.getByLabel("Search source").selectOption(source.id);
  await page
    .getByLabel("Reference image", { exact: true })
    .setInputFiles(path.join(process.cwd(), "tests/fixtures/red.png"));
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: fixture.image_name, exact: true }),
  ).toBeVisible();
});

test("mobile source management has no horizontal page overflow", async ({
  page,
  request,
}) => {
  await connect(request);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/multimodal");
  await page.getByRole("tab", { name: "Sources & evidence" }).click();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "test-results/multimodal-sources-mobile.png",
    fullPage: true,
  });
});

test("a missing source bucket is reported without creating it", async ({
  page,
}) => {
  await page.goto("/connections");
  await page.getByLabel("Connection type").selectOption("minio");
  await page.getByLabel("Connection name").fill("missing-source");
  await page.getByLabel("Object store endpoint").fill(config().endpoint);
  await page
    .getByLabel("Bucket", { exact: true })
    .fill(`missing-${Date.now()}`);
  await page
    .getByLabel("Access key", { exact: true })
    .fill(config().access_key);
  await page
    .getByLabel("Secret key", { exact: true })
    .fill(config().secret_key);
  await page
    .getByRole("button", { name: "Add connection", exact: true })
    .click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Bucket does not exist" }),
  ).toBeVisible();
});

test("Ask displays source-attributed evidence from a fused answer", async ({
  page,
  request,
}) => {
  const source = await connect(request);
  const assets = await ready(request, source.id);
  const asset = assets.find(
    (value: { name: string }) => value.name === fixture.document_name,
  );
  const result = {
    question: "Case file",
    intent: "Gather evidence",
    summary: "A claim and its source statement.",
    sources: ["postgres:insurance", "media:library"],
    final_alias: "case_file",
    columns: ["claim_no"],
    rows: [{ claim_no: fixture.claim }],
    row_count: 1,
    attribution: true,
    column_sources: { claim_no: ["postgres:insurance"] },
    media: [
      {
        asset_id: asset.id,
        name: asset.name,
        modality: "document",
        content_url: asset.content_url,
        source: asset.source,
        excerpt: "Existing source bucket statement.",
        score: 0.8,
        start: null,
        end: null,
        page: null,
      },
    ],
  };
  await page.route(`${api}/query`, (route) =>
    route.fulfill({
      json: { run_id: "source-report-test" },
      headers: { "Access-Control-Allow-Origin": "*" },
    }),
  );
  await page.route(`${api}/query/source-report-test/stream`, (route) =>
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
  await expect(
    page.getByRole("heading", { name: fixture.document_name, exact: true }),
  ).toBeVisible();
});
