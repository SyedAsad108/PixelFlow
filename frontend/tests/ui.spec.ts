import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { readFileSync, writeFileSync } from "node:fs";
const sample = readFileSync("public/samples/alpine.jpg");
const photo = (name: string) => ({
  name,
  mimeType: "image/jpeg",
  buffer: sample,
});
const broken = {
  name: "corrupt.jpg",
  mimeType: "image/jpeg",
  buffer: Buffer.from("broken"),
};
// JPEG comments keep the encoded size precise without changing decoded pixels.
function boundaryJpeg(size: number) {
  const data = Buffer.alloc(size, 0x78);
  sample.copy(data, 0, 0, 2);
  let offset = 2;
  let remaining = size - sample.length;
  while (remaining > 0) {
    const n = remaining <= 65537 ? remaining : Math.min(65537, remaining - 4);
    data.writeUInt16BE(0xfffe, offset);
    data.writeUInt16BE(n - 2, offset + 2);
    offset += n;
    remaining -= n;
  }
  sample.copy(data, offset, 2);
  return data;
}
async function visit(page: Page, slug = "overview") {
  await page.goto("/#" + slug);
  await expect(page.locator("main h1")).toBeVisible();
  await expect(
    page.locator("main .card:visible, main .tile:visible").first(),
  ).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
}
test.beforeEach(async ({ page }) => {
  await page.route("**/*", (route) =>
    new URL(route.request().url()).hostname === "127.0.0.1"
      ? route.continue()
      : route.abort(),
  );
});
for (const size of [26214399, 26214400]) {
  test(`browser decodes and thumbnails a ${size}-byte JPEG`, async ({
    page,
  }, info) => {
    const path = info.outputPath("accepted.jpg");
    writeFileSync(path, boundaryJpeg(size));
    await visit(page, "upload");
    const input = page.locator("input[type=file]");
    await input.setInputFiles(path);
    await expect(
      page.getByRole("button", { name: "Upload 1 image" }),
    ).toBeEnabled();
    await page.getByRole("button", { name: "Upload 1 image" }).click();
    await expect(page.getByText("1 of 1 processed · 0 failed")).toBeVisible();
    await page.getByRole("button", { name: /accepted.jpg/ }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("300 × 200")).toBeVisible();
    const downloaded = await dialog
      .getByRole("link", { name: "Download thumbnail" })
      .evaluate(async (a) => {
        const blob = await (await fetch((a as HTMLAnchorElement).href)).blob();
        const image = await createImageBitmap(blob);
        return [blob.type, image.width, image.height];
      });
    expect(downloaded).toEqual(["image/jpeg", 300, 200]);
  });
}
test("local gallery, filtered pagination, details, escape and JPEG download", async ({
  page,
}) => {
  await visit(page);
  await page.getByRole("link", { name: "View gallery" }).click();
  await expect(page.locator(".tile")).toHaveCount(12);
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.locator(".tile")).toHaveCount(2);
  await page.getByLabel("Filter by status").selectOption("COMPLETED");
  await page.getByLabel("Filter by batch").selectOption({ index: 1 });
  await expect(page.locator(".tile")).toHaveCount(5);
  await page.getByLabel("Search images").fill("something else");
  await expect(page.getByText("No matching images")).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await page.getByRole("button", { name: /alpine-lake/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("300 × 200")).toBeVisible();
  const download = page.waitForEvent("download");
  await dialog.getByRole("link", { name: "Download thumbnail" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe("alpine-lake-thumb.jpg");
  expect(readFileSync(await file.path())).toEqual(
    readFileSync("public/previews/alpine.jpg"),
  );
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
});
test("mixed files, browser processing, reload recovery and scoped removal", async ({
  page,
}) => {
  await visit(page, "upload");
  await page
    .locator("input[type=file]")
    .setInputFiles([
      photo("user-photo.jpg"),
      broken,
      { name: "wrong.gif", mimeType: "image/gif", buffer: Buffer.from("gif") },
    ]);
  await expect(page.getByRole("alert")).toContainText("matching extension");
  await page.getByRole("button", { name: "Upload 2 images" }).click();
  await expect(page.getByText("100%", { exact: true })).toHaveCount(2);
  await page.reload();
  await expect(page.getByText("2 of 2 processed · 1 failed")).toBeVisible();
  await page.getByRole("link", { name: "View batch" }).click();
  await expect(page.locator(".tile")).toHaveCount(2);
  await page.getByRole("button", { name: /user-photo/ }).click();
  await expect(page.getByText("300 × 200")).toBeVisible();
  const result = await page.getByRole("dialog").evaluate(async (el) => {
    const a = el.querySelector("a")!;
    const bytes = await (await fetch(a.href)).blob();
    const img = await createImageBitmap(bytes);
    return [bytes.type, img.width, img.height];
  });
  expect(result).toEqual(["image/jpeg", 300, 200]);
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: /Failed jobs/ }).click();
  await page.getByRole("button", { name: /corrupt.jpg/ }).click();
  await expect(page.getByRole("dialog")).toContainText("INVALID_IMAGE");
  await expect(page.getByRole("dialog")).toContainText(
    "No queue in browser mode",
  );
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Demo settings" }).click();
  await page.getByRole("button", { name: "Clear local uploads" }).click();
  await page.getByText("Confirm removal").click();
  await expect(page.getByText("corrupt.jpg")).toHaveCount(0);
  await expect(page.getByText("damaged-scan.jpg")).toBeVisible();
});
test("drag and drop single file, validation and processing progress", async ({
  page,
}) => {
  await visit(page, "upload");
  await page.locator("input[type=file]").setInputFiles([
    { name: "zero.png", mimeType: "image/png", buffer: Buffer.alloc(0) },
    {
      name: "huge.jpg",
      mimeType: "image/jpeg",
      buffer: Buffer.alloc(26214401),
    },
  ]);
  await expect(page.getByText("This file is empty.")).toBeVisible();
  await expect(page.getByText("File exceeds 25 MiB.")).toBeVisible();
  await page.getByText("Clear selection").click();
  await page.locator("input[type=file]").setInputFiles({
    name: "boundary.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.alloc(26214400),
  });
  await expect(page.getByText("Upload 1 image", { exact: true })).toBeEnabled();
  await page.getByText("Clear selection").click();
  await page.locator(".drop").evaluate(async (target) => {
    const data = new DataTransfer();
    data.items.add(
      new File(
        [await (await fetch("/samples/coast.jpg")).blob()],
        "dropped.jpg",
        { type: "image/jpeg" },
      ),
    );
    target.dispatchEvent(
      new DragEvent("drop", { dataTransfer: data, bubbles: true }),
    );
  });
  await page.getByText("Upload 1 image", { exact: true }).click();
  await expect(page.getByText("1 of 1 processed · 0 failed")).toBeVisible();
  await expect(page.getByLabel("Processing progress")).toHaveJSProperty(
    "value",
    1,
  );
});
test("simulated chart keyboard navigation, time range and read-only benchmark", async ({
  page,
}) => {
  await visit(page, "monitoring");
  await expect(page.getByText(/Simulated metrics/)).toBeVisible();
  await expect(page.getByText("SQS Queue Depth")).toBeVisible();
  await expect(page.getByText("ECS Fargate Workers")).toBeVisible();
  await expect(page.getByText("3 / 3", { exact: true })).toBeVisible();
  await expect(page.getByText("1–5").first()).toBeVisible();
  await expect(page.getByText("Setting desired count to 5.")).toBeVisible();
  await expect(
    page.getByRole("slider", { name: "Live queue and worker samples" }),
  ).toBeVisible();
  await page.getByLabel("Auto-refresh interval").selectOption("10");
  await page.getByRole("button", { name: "Refresh now" }).click();
  await expect(page.getByText(/Last updated:/)).toBeVisible();
  const chart = page.getByRole("slider", { name: "Queue depth samples" });
  await page.getByLabel("Queue depth period").selectOption("5");
  await chart.focus();
  await chart.press("ArrowLeft");
  await expect(chart).toHaveAttribute("aria-valuenow", "3");
  await page.getByRole("link", { name: "Benchmarks" }).click();
  await expect(page.getByText("194.41 s")).toBeVisible();
  await page.getByLabel("Experiment").selectOption("LT-08");
  await expect(
    page
      .getByText("Failed jobs", { exact: true })
      .locator("..")
      .filter({ has: page.locator("dd") }),
  ).toContainText("10");
  await expect(page.getByText(/Recorded AWS results/)).toBeVisible();
});
test("mobile navigation and all six routes fit 375px", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 810 });
  await visit(page);
  for (const name of [
    "Upload images",
    "Gallery",
    "Monitoring",
    "Failed jobs",
    "Benchmarks",
    "Overview",
  ]) {
    await page.getByLabel("Open menu").click();
    await page
      .getByRole("dialog")
      .getByRole("link", { name: new RegExp(name) })
      .click();
    await expect(page.locator("main h1")).toHaveText(name);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(375);
  }
});
test("accessibility scan across all six views", async ({ page }) => {
  const issues = new Set<string>();
  for (const slug of [
    "overview",
    "upload",
    "gallery",
    "monitoring",
    "failures",
    "benchmarks",
  ]) {
    await visit(page, slug);
    const result = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    for (const violation of result.violations)
      issues.add(
        violation.id +
          " " +
          violation.nodes[0].target.join(" ") +
          " " +
          violation.nodes[0].failureSummary,
      );
  }
  expect([...issues]).toEqual([]);
});
test("delayed metrics, operator denial and paused admission", async ({
  page,
}) => {
  await visit(page, "monitoring");
  const settings = page.getByRole("button", { name: "Local demo" });
  await settings.click();
  await page.getByLabel("Monitoring scenario").selectOption("delayed");
  await page.getByLabel("Pause new uploads").check();
  await page.keyboard.press("Escape");
  await expect(page.getByText(/Data stale/).first()).toBeVisible();
  await settings.click();
  await page.getByLabel("Monitoring scenario").selectOption("denied");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("alert")).toContainText("access denied");
  await expect(page.getByRole("slider")).toHaveCount(0);
  await page.getByRole("link", { name: "Upload images" }).click();
  await page.locator("input[type=file]").setInputFiles(photo("paused.jpg"));
  await expect(
    page.getByRole("button", { name: "Upload 1 image" }),
  ).toBeDisabled();
});
test("PNG and WebP decode locally, oversized header is rejected", async ({
  page,
}) => {
  await visit(page, "upload");
  await page.locator(".drop").evaluate(async (target) => {
    const canvas = document.createElement("canvas");
    canvas.width = 350;
    canvas.height = 700;
    const data = new DataTransfer();
    for (const ext of ["png", "webp"]) {
      const type = "image/" + ext;
      const blob = await new Promise<Blob>((resolve) =>
        canvas.toBlob((b) => resolve(b!), type),
      );
      data.items.add(new File([blob], "valid." + ext, { type }));
      if (ext === "png") {
        const bytes = await blob.arrayBuffer();
        new DataView(bytes).setUint32(16, 90000);
        data.items.add(new File([bytes], "oversized.png", { type }));
      }
    }
    target.dispatchEvent(
      new DragEvent("drop", { dataTransfer: data, bubbles: true }),
    );
  });
  await page.getByText("Upload 3 images", { exact: true }).click();
  await expect(page.getByText("3 of 3 processed · 1 failed")).toBeVisible();
  await page.getByRole("button", { name: /oversized.png.*Failed/i }).click();
  await expect(page.getByRole("dialog")).toContainText("PIXEL_LIMIT");
});
test("upload batch limit allows up to 10,000 files and rejects 10,001", async ({
  page,
}) => {
  await visit(page, "upload");
  await page.locator(".drop").evaluate((target) => {
    const data = new DataTransfer();
    for (let i = 0; i < 10000; i++) {
      data.items.add(
        new File(["a"], `img-${i}.jpg`, { type: "image/jpeg" }),
      );
    }
    target.dispatchEvent(
      new DragEvent("drop", { dataTransfer: data, bubbles: true }),
    );
  });
  await expect(page.getByText(/10,000 selected/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Upload 10000 images" }),
  ).toBeEnabled();
  await page.locator(".drop").evaluate((target) => {
    const data = new DataTransfer();
    data.items.add(new File(["a"], "img-10000.jpg", { type: "image/jpeg" }));
    target.dispatchEvent(
      new DragEvent("drop", { dataTransfer: data, bubbles: true }),
    );
  });
  await expect(
    page.getByText("Choose up to 10,000 files per local batch."),
  ).toBeVisible();
});
test("upload page integrates live 4-stage pipeline, previews and auto-polls without reload", async ({
  page,
}) => {
  await visit(page, "upload");
  await expect(page.getByText("1. Upload")).toBeVisible();
  await expect(page.getByText("2. SQS Queue")).toBeVisible();
  await expect(page.getByText("3. ECS Fargate Workers")).toBeVisible();
  await expect(page.getByText("4. Results")).toBeVisible();
  const themeCheck = await page.evaluate(() => {
    const bodyBg = getComputedStyle(document.body).backgroundColor;
    const boxes = [...document.querySelectorAll(".p4-card")].map((el) =>
      Math.round(el.getBoundingClientRect().height),
    );
    return { bodyBg, boxes };
  });
  expect(themeCheck.bodyBg).toBe("rgb(8, 13, 25)");
  expect(new Set(themeCheck.boxes).size).toBe(1);
  await expect(
    page.getByRole("slider", { name: "Live queue and worker samples" }),
  ).toBeVisible();
  await expect(page.getByText("Setting desired count to 5.")).toBeVisible();
  await page.locator("input[type=file]").setInputFiles(photo("live-preview.jpg"));
  await expect(page.locator(".thumb-chip")).toHaveCount(1);

  const slider = page.getByRole("slider", {
    name: "Live queue and worker samples",
  });
  await expect
    .poll(async () => Number(await slider.getAttribute("aria-valuemax")), {
      timeout: 8000,
    })
    .toBeGreaterThanOrEqual(1);
});
test("all application routes share the global dark theme", async ({ page }) => {
  for (const slug of [
    "overview",
    "upload",
    "gallery",
    "monitoring",
    "failures",
    "benchmarks",
  ]) {
    await visit(page, slug);
    const colors = await page.evaluate(() => ({
      body: getComputedStyle(document.body).backgroundColor,
      aside: getComputedStyle(document.querySelector("aside")!).backgroundColor,
      header: getComputedStyle(document.querySelector("header")!).backgroundColor,
      card: getComputedStyle(document.querySelector(".card")!).backgroundColor,
      selectBg: document.querySelector("select")
        ? getComputedStyle(document.querySelector("select")!).backgroundColor
        : "rgb(21, 30, 54)",
    }));
    expect(colors.body).toBe("rgb(8, 13, 25)");
    expect(colors.aside).toBe("rgb(10, 16, 32)");
    expect(colors.header).toContain("rgba(10, 16, 32");
    expect(colors.card).toBe("rgb(16, 24, 45)");
    expect(colors.selectBg).toBe("rgb(21, 30, 54)");
  }
});
test("current batch metrics stay strictly separated from overall workspace totals", async ({
  page,
}) => {
  await visit(page, "upload");
  const currentPanel = page.getByLabel("Current batch metrics");
  const workspacePanel = page.getByLabel("Overall workspace totals");
  await expect(currentPanel).toBeVisible();
  await expect(workspacePanel).toBeVisible();
  // Before starting a new batch, Current Batch must report 0 (never lifetime fixture completed count).
  await expect(currentPanel.locator(".scope-cell").nth(0)).toContainText("0");
  await expect(currentPanel.locator(".scope-cell").nth(8)).toContainText("0");
  // Meanwhile Overall Workspace reports seeded fixture totals separately.
  await expect(workspacePanel).toContainText("14");
  await expect(
    page.getByLabel("Autoscaling policy details"),
  ).toContainText("SQS visible ≥ 20");
});

test("multi-variant preset generates formats/sizes and failures distinguish permanent vs operational retry", async ({
  page,
}) => {
  await visit(page, "upload");
  await page.getByRole("button", { name: "Multi-variant preset (150/400/800)" }).click();
  await page.locator("input[type=file]").setInputFiles(photo("preset.jpg"));
  await page.getByRole("button", { name: "Upload 1 image" }).click();
  await expect(page.getByText("1 of 1 processed · 0 failed")).toBeVisible();
  await page.getByRole("button", { name: /preset\.jpg/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("6 variants")).toBeVisible();
  await expect(dialog.getByRole("tab", { name: /WEBP 800px/ })).toBeVisible();
  await dialog.getByRole("tab", { name: /WEBP 800px/ }).click();
  await expect(dialog.getByRole("link", { name: "Download WEBP (800px)" })).toBeVisible();
  await page.keyboard.press("Escape");

  await visit(page, "failures");
  await page.getByRole("button", { name: /damaged-scan\.jpg/ }).click();
  await expect(page.getByRole("dialog").getByText("PERMANENT", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Retry failed job" }),
  ).toHaveCount(0);
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: /transient-timeout-upload\.jpg/ }).click();
  const opDialog = page.getByRole("dialog");
  await expect(opDialog.getByText("OPERATIONAL", { exact: true })).toBeVisible();
  await opDialog.getByRole("button", { name: "Retry failed job" }).click();
  await expect(opDialog.getByText(/Job queued for retry/)).toBeVisible();
  await page.keyboard.press("Escape");

  await visit(page, "monitoring");
  await expect(page.getByText("Reliability & compression savings")).toBeVisible();
  await expect(page.getByText("CloudWatch alarms & incidents")).toBeVisible();
});
