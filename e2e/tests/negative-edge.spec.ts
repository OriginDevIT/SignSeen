import { test, expect, devices } from "@playwright/test";
import { samplePdf, runId, shot } from "./fixtures";
import {
  createSigningLink,
  sealCeremony,
  documentIdForToken,
  apiContext,
  confirmSenderEmail,
  recordGalleryDoc, acceptSignerAssent } from "./helpers";

// Manual test script §D, plus the stale-sender-token regression from
// issue #31: a signing link must keep working when the browser holds a
// dead sender token, because signer endpoints never use it.
test("double-sign: revisiting a sealed link says it is no longer active", async ({
  page,
  browser,
}) => {
  const id = runId();
  const { signingUrl } = await createSigningLink(page, {
    title: `E2E Double ${id}`,
    senderEmail: `e2e-double-${id}@example.com`,
    signerEmail: `e2e-signer-${id}@example.com`,
  });
  await sealCeremony(browser, signingUrl);
  await page.goto(signingUrl);
  await expect(page.getByText("This link is no longer active")).toBeVisible();
});

test("bad file: a .txt upload is rejected with a clear error", async ({
  page,
}) => {
  const id = runId();
  await page.goto("/send");
  await page.getByPlaceholder("e.g. Contractor Agreement").fill(`E2E Bad ${id}`);
  await page
    .getByPlaceholder("you@example.com")
    .first()
    .fill(`e2e-bad-${id}@example.com`);
  await page.getByPlaceholder("jane@example.com").fill(`e2e-bad-signer-${id}@example.com`);
  await page.locator('input[type="file"]').setInputFiles({
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("not a pdf"),
  });
  // Step 1 is where the upload is validated: a bad file is rejected
  // at draft creation, before any field or send step.
  await page.getByRole("button", { name: "Continue to place fields" }).click();
  await expect(
    page.getByText("file must be a PDF, DOC, or DOCX"),
  ).toBeVisible();
});

test("empty signature: Looks good without ink stays on the sign step", async ({
  page,
  browser,
}) => {
  const id = runId();
  const { signingUrl } = await createSigningLink(page, {
    title: `E2E Empty ${id}`,
    senderEmail: `e2e-empty-${id}@example.com`,
    signerEmail: `e2e-signer-${id}@example.com`,
  });
  const signerContext = await browser.newContext({ ...devices["Pixel 7"] });
  const signer = await signerContext.newPage();
  try {
    await signer.goto(signingUrl);
    await acceptSignerAssent(signer);
    await signer.getByRole("button", { name: "Start signing" }).click();
    await expect(signer.locator("canvas")).toBeVisible();
    await signer.getByRole("button", { name: /Looks good/ }).click();
    await expect(signer.getByText("Sign to seal the document")).toBeVisible();
    await expect(signer.getByText("2. Seen")).toHaveCount(0);
  } finally {
    await signerContext.close();
  }
});

test("skipped photo: seals fine, event payload carries no photo", async ({
  page,
  browser,
}) => {
  const id = runId();
  const { signingUrl, token } = await createSigningLink(page, {
    title: `E2E NoPhoto ${id}`,
    senderEmail: `e2e-nophoto-${id}@example.com`,
    signerEmail: `e2e-signer-${id}@example.com`,
  });
  await sealCeremony(browser, signingUrl);
  const api = await apiContext();
  const eventsRes = await api.get(`/api/sessions/${token}/events/`);
  const events = await eventsRes.json();
  expect(events.chain_valid).toBe(true);
  const submitted = events.events.find(
    (e: { event_type: string }) => e.event_type === "signature.submitted",
  );
  expect(submitted.payload.photo_consent).toBe(false);
  expect(submitted.payload.photo_assurance).toBeNull();
  // The certificate page of this document is the visual proof: no
  // witness photo block. It joins the review gallery (step 3).
  recordGalleryDoc({
    label: `Skipped photo - ${id}`,
    docId: await documentIdForToken(token),
    checks: ["certificate page shows no witness photo block"],
  });
});

test("second pending doc, anonymous: same sender email hits the free 409", async ({
  page,
}) => {
  const id = runId();
  const senderEmail = `e2e-limit-${id}@example.com`;
  await createSigningLink(page, {
    title: `E2E Limit A ${id}`,
    senderEmail,
    signerEmail: `e2e-signer-${id}@example.com`,
  });
  await createSigningLink(page, {
    title: `E2E Limit B ${id}`,
    senderEmail,
    signerEmail: `e2e-signer-${id}@example.com`,
  }).catch(async () => {
    // createSigningLink expects "Ready to sign"; the 409 lands on the
    // review page at Send instead, which is the assertion below.
  });
  await expect(
    page.getByText(/Free tier allows 1 document pending signature at a time/),
  ).toBeVisible();
});

test("second pending doc, account: the limit is keyed on email, not account", async ({
  page,
}) => {
  const id = runId();
  const email = `e2e-limit-acct-${id}@example.com`;
  const password = "e2e-password-1234";
  // Fresh account with this email, then an anonymous send with the
  // same email, then a logged-in send: still the 409.
  await page.goto("/signup");
  await page.getByRole("radio", { name: "Free", exact: true }).click();
  await page.getByPlaceholder("Email").fill(email);
  await page.getByPlaceholder("Password (10+ characters)").fill(password);
  await page
    .getByRole("checkbox", { name: /I agree to the Terms of Service/ })
    .check();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Your documents" })).toBeVisible();
  await page.getByRole("button", { name: "Log Out" }).click();

  await createSigningLink(page, {
    title: `E2E Limit Anon ${id}`,
    senderEmail: email,
    signerEmail: `e2e-signer-${id}@example.com`,
  });

  await page.goto("/login");
  await page.getByPlaceholder("Email").fill(email);
  await page.getByPlaceholder("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Your documents" })).toBeVisible();
  // The limit is enforced at Send (#89), not at draft creation: the
  // draft is created fine, and the 409 lands on the review page when
  // Send is pressed.
  await page.goto("/send");
  await page.getByPlaceholder("e.g. Contractor Agreement").fill(`E2E Limit Acct ${id}`);
  await page.getByPlaceholder("jane@example.com").fill(`e2e-limit-acct-signer-${id}@example.com`);
  await page.locator('input[type="file"]').setInputFiles(samplePdf());
  await page.getByRole("button", { name: "Continue to place fields" }).click();
  await expect(page.getByText(/Step 2 of 3/)).toBeVisible();
  await page
    .getByRole("button", { name: "Skip - no fields needed, continue to review" })
    .click();
  await expect(page.getByText(/Step 3 of 3/)).toBeVisible();
  await confirmSenderEmail(page, email);
  await page.getByRole("button", { name: "Send document" }).click();
  await expect(
    page.getByText(/Free tier allows 1 document pending signature at a time/),
  ).toBeVisible();
});

test("second signing session on one document: API 409", async ({
  page,
}) => {
  const id = runId();
  const { token } = await createSigningLink(page, {
    title: `E2E Second ${id}`,
    senderEmail: `e2e-second-${id}@example.com`,
    signerEmail: `e2e-signer-${id}@example.com`,
  });
  const docId = await documentIdForToken(token);
  const api = await apiContext();
  const res = await api.post(`/api/documents/${docId}/sessions/`, {
    data: {
      signer_email: `e2e-second-2-${id}@example.com`,
      sender_age_representation: true,
    },
  });
  expect(res.status()).toBe(409);
  // A free document's second session is the sender only (#89).
  expect(await res.text()).toContain("the second signer must be you");
});

test("regression: a stale sender token in localStorage must not break a signing link", async ({
  page,
  browser,
}) => {
  const id = runId();
  const { signingUrl } = await createSigningLink(page, {
    title: `E2E Stale ${id}`,
    senderEmail: `e2e-stale-${id}@example.com`,
    signerEmail: `e2e-signer-${id}@example.com`,
  });
  const signerContext = await browser.newContext({ ...devices["Pixel 7"] });
  const signer = await signerContext.newPage();
  try {
    // Land on the origin first so localStorage is writable, plant a
    // dead sender token, then open the signing link in the same
    // context: signer endpoints must not touch it.
    await signer.goto("/");
    await signer.evaluate(() =>
      window.localStorage.setItem("signseen_token", "stale-garbage-token"),
    );
    await signer.goto(signingUrl);
    await expect(signer.getByText(`E2E Stale ${id}`)).toBeVisible();
    await acceptSignerAssent(signer);
    await signer.getByRole("button", { name: "Start signing" }).click();
    await expect(signer.locator("canvas")).toBeVisible();
  } finally {
    await signerContext.close();
  }
  await shot(page, "08-stale-token-link.png");
});
