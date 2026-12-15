import { test, expect, request } from "@playwright/test";
import { samplePdf, ascii85Pdf, runId } from "./fixtures";
import {
  API_URL,
  MAILPIT_URL,
  apiContext,
  confirmSenderEmail,
  createSigningLink,
  documentIdForToken,
  mailBody,
  sealCeremony,
  signingLinkFromMail,
  waitForMail,
  acceptSenderAgeRepresentation,
} from "./helpers";

// Launch-flow coverage (#423): sender email confirmation, signer
// deadline display, signup plan comparison, dashboard and account
// pages, on-device verification of an ASCII85 sealed file, and
// token-less file URLs. The sender confirmation flow is in main; the
// rest depend on pull requests that were open when this spec landed
// (#412, #414, #416, #418, #422), so those tests fail until the
// matching pull request merges. Mailpit assertions only run on the
// compose test stack (E2E_MAILPIT_URL), matching the suite convention.

test("sender confirmation: send blocked until the emailed code is confirmed, wrong code rejected", async ({
  page,
}) => {
  test.skip(!MAILPIT_URL, "needs the compose test stack's Mailpit");
  const id = runId();
  const title = `E2E Sender Code ${id}`;
  const senderEmail = `e2e-code-sender-${id}@example.com`;
  const signerEmail = `e2e-code-signer-${id}@example.com`;

  await page.goto("/send");
  await page.getByPlaceholder("e.g. Contractor Agreement").fill(title);
  await page.getByPlaceholder("you@example.com").first().fill(senderEmail);
  await page.getByPlaceholder("jane@example.com").fill(signerEmail);
  await page.locator('input[type="file"]').setInputFiles(samplePdf());
  await page.getByRole("button", { name: "Continue to place fields" }).click();
  await expect(page.getByText(/Step 2 of 3/)).toBeVisible();
  await page
    .getByRole("button", { name: "Skip - no fields needed, continue to review" })
    .click();
  await expect(page.getByText(/Step 3 of 3/)).toBeVisible();

  // Sender representation (#429) first, so the disabled state below
  // is the email confirmation gate alone.
  await acceptSenderAgeRepresentation(page);
  // Anonymous sender: the confirmation panel is up and Send is
  // disabled before any code is requested.
  await expect(page.getByText("Confirm your email first")).toBeVisible();
  const sendButton = page.getByRole("button", { name: "Send document" });
  await expect(sendButton).toBeDisabled();

  await page.getByRole("button", { name: "Email me a code" }).click();
  const codeMsg = await waitForMail(`to:${senderEmail}`, (m) =>
    m.Subject.startsWith("Confirm your email to send:"),
  );
  const codeMatch = (await mailBody(codeMsg.ID)).match(/code is: (\d{6})/);
  expect(codeMatch).not.toBeNull();
  const code = codeMatch![1];
  const wrongCode = code === "000000" ? "000001" : "000000";

  // A wrong code is rejected and Send stays disabled; nothing has
  // been emailed to the signer.
  await page.getByPlaceholder("6-digit code").fill(wrongCode);
  await page.getByRole("button", { name: "Confirm code" }).click();
  await expect(
    page.getByText("invalid or expired confirmation code"),
  ).toBeVisible();
  await expect(page.getByText("Confirm your email first")).toBeVisible();
  await expect(sendButton).toBeDisabled();
  const mail = await request.newContext();
  const signerMail = await mail.get(
    `${MAILPIT_URL}/api/v1/search?query=to:${signerEmail}`,
  );
  expect((await signerMail.json()).messages ?? []).toHaveLength(0);

  // The correct code clears the panel, enables Send, and the invite
  // goes out.
  await page.getByPlaceholder("6-digit code").fill(code);
  await page.getByRole("button", { name: "Confirm code" }).click();
  await expect(page.getByText("Confirm your email first")).toHaveCount(0);
  await expect(sendButton).toBeEnabled();
  await sendButton.click();
  await expect(page.getByText("Ready to sign")).toBeVisible();
  await signingLinkFromMail(signerEmail);
});

test("signer deadline: ceremony intro and invite email state the deadline", async ({
  page,
}) => {
  test.skip(!MAILPIT_URL, "needs the compose test stack's Mailpit");
  const id = runId();
  const title = `E2E Deadline ${id}`;
  const senderEmail = `e2e-deadline-sender-${id}@example.com`;
  const signerEmail = `e2e-deadline-signer-${id}@example.com`;
  // Ten days out: inside the 30-day signing-link window.
  const deadline = new Date(Date.now() + 10 * 24 * 60 * 60 * 1000);
  const deadlineIso = deadline.toISOString().slice(0, 10);
  const deadlineLong = deadline.toLocaleDateString("en-US", {
    year: "numeric",
    month: "long",
    day: "numeric",
    timeZone: "UTC",
  });

  await page.goto("/send");
  await page.getByPlaceholder("e.g. Contractor Agreement").fill(title);
  await page.getByPlaceholder("you@example.com").first().fill(senderEmail);
  await page.getByPlaceholder("jane@example.com").fill(signerEmail);
  await page.locator('input[type="date"]').fill(deadlineIso);
  await page.locator('input[type="file"]').setInputFiles(samplePdf());
  await page.getByRole("button", { name: "Continue to place fields" }).click();
  await expect(page.getByText(/Step 2 of 3/)).toBeVisible();
  await page
    .getByRole("button", { name: "Skip - no fields needed, continue to review" })
    .click();
  await expect(page.getByText(/Step 3 of 3/)).toBeVisible();
  await confirmSenderEmail(page, senderEmail);
  await page.getByRole("button", { name: "Send document" }).click();
  await expect(page.getByText("Ready to sign")).toBeVisible();

  // The invite email carries the deadline as a date.
  const invite = await waitForMail(`to:${signerEmail}`, (m) =>
    m.Subject.startsWith("Please sign:"),
  );
  expect(await mailBody(invite.ID)).toContain(
    `Please sign by ${deadlineIso}.`,
  );

  // The ceremony intro carries it as a long-form date.
  const { signingUrl } = await signingLinkFromMail(signerEmail);
  await page.goto(signingUrl);
  await expect(page.getByText(`Please sign by ${deadlineLong}.`)).toBeVisible();
  await expect(page.getByRole("button", { name: "Start signing" })).toBeVisible();
});

test("signup: Free and Premium comparison boxes, exact plan labels, annual default", async ({
  page,
}) => {
  await page.goto("/signup");
  const header = page.getByRole("heading", { name: "Create an account" });
  await expect(header).toBeVisible();

  const freeBox = page.getByRole("region", { name: "Free plan" });
  const premiumBox = page.getByRole("region", { name: "Premium plan" });
  await expect(freeBox.getByRole("heading", { name: "Free", exact: true })).toBeVisible();
  await expect(
    premiumBox.getByRole("heading", { name: "Premium", exact: true }),
  ).toBeVisible();
  await expect(freeBox.getByText("1 document pending at a time")).toBeVisible();
  await expect(freeBox.getByText("100 MB storage")).toBeVisible();
  await expect(
    premiumBox.getByText("20 signers per document, sequential or parallel"),
  ).toBeVisible();
  await expect(premiumBox.getByText("5 GB storage")).toBeVisible();
  await expect(premiumBox.getByText("No attribution mark")).toBeVisible();

  // The boxes sit below the header, side by side, above the form.
  const headerBox = await header.boundingBox();
  const freeBounds = await freeBox.boundingBox();
  const premiumBounds = await premiumBox.boundingBox();
  const emailBounds = await page.getByPlaceholder("Email").boundingBox();
  expect(headerBox).not.toBeNull();
  expect(freeBounds).not.toBeNull();
  expect(premiumBounds).not.toBeNull();
  expect(emailBounds).not.toBeNull();
  expect(freeBounds!.y).toBeGreaterThan(headerBox!.y);
  expect(premiumBounds!.x).toBeGreaterThan(freeBounds!.x);
  expect(
    Math.abs(premiumBounds!.y - freeBounds!.y),
  ).toBeLessThan(freeBounds!.height);
  expect(emailBounds!.y).toBeGreaterThanOrEqual(
    freeBounds!.y + freeBounds!.height - 1,
  );

  // Exact option labels, with the annual plan selected by default.
  const freeRadio = page.getByRole("radio", { name: "Free", exact: true });
  const annualRadio = page.getByRole("radio", {
    name: "Premium - $50/year (16.67% discount)",
    exact: true,
  });
  const monthlyRadio = page.getByRole("radio", {
    name: "Premium - $5/month",
    exact: true,
  });
  await expect(annualRadio).toBeChecked();
  await expect(freeRadio).not.toBeChecked();
  await expect(monthlyRadio).not.toBeChecked();

  await freeRadio.click();
  await expect(freeRadio).toBeChecked();
  await expect(annualRadio).not.toBeChecked();
  await monthlyRadio.click();
  await expect(monthlyRadio).toBeChecked();
  await expect(freeRadio).not.toBeChecked();
});

test("dashboard: four header actions, account settings on the account page", async ({
  page,
}) => {
  await page.goto("/login");
  await page.getByPlaceholder("Email").fill("e2e-free@example.com");
  await page.getByPlaceholder("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(
    page.getByRole("heading", { name: "Your documents" }),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/dashboard$/);

  const sendLink = page.getByRole("link", {
    name: "Send a Document",
    exact: true,
  });
  const verifyLink = page.getByRole("link", {
    name: "Verify a Document",
    exact: true,
  });
  const accountLink = page.getByRole("link", { name: "Account", exact: true });
  await expect(sendLink).toBeVisible();
  await expect(sendLink).toHaveAttribute("href", "/send");
  await expect(verifyLink).toBeVisible();
  await expect(verifyLink).toHaveAttribute("href", "/verify");
  await expect(accountLink).toBeVisible();
  await expect(accountLink).toHaveAttribute("href", "/account");
  await expect(
    page.getByRole("button", { name: "Log Out", exact: true }),
  ).toBeVisible();

  // Account settings no longer live on the dashboard.
  await expect(page.getByRole("heading", { name: "Branding" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "API keys" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Webhooks" })).toHaveCount(0);

  await accountLink.click();
  await expect(page).toHaveURL(/\/account$/);
  await expect(page.getByRole("heading", { name: "Account", exact: true })).toBeVisible();
  await expect(page.getByText("e2e-free@example.com")).toBeVisible();
  await expect(page.getByText("Free plan")).toBeVisible();
  await expect(page.getByText(/Storage: .* of .* MB/)).toBeVisible();
  await expect(page.getByText("Signing alerts")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Branding" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "API keys" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Webhooks" })).toBeVisible();

  await page.getByRole("link", { name: "Back to Dashboard" }).click();
  await expect(
    page.getByRole("heading", { name: "Your documents" }),
  ).toBeVisible();
});

test("on-device verify: sealed ASCII85 document verifies valid in the browser", async ({
  page,
  browser,
}) => {
  test.skip(!MAILPIT_URL, "needs the compose test stack's Mailpit");
  const id = runId();
  const title = `E2E ASCII85 ${id}`;
  const { signingUrl, token } = await createSigningLink(page, {
    title,
    senderEmail: `e2e-ascii85-sender-${id}@example.com`,
    signerEmail: `e2e-ascii85-signer-${id}@example.com`,
    file: ascii85Pdf(),
  });
  await sealCeremony(browser, signingUrl);

  const docId = await documentIdForToken(token);
  const api = await apiContext();
  const docRes = await api.get(`/api/documents/${docId}/`, {
    headers: { "X-Session-Token": token },
  });
  expect(docRes.ok()).toBeTruthy();
  const doc = await docRes.json();
  // Tracking details are sender-only (#433): a signer session
  // token gets file links only, no status or title.
  expect(doc.status).toBeUndefined();
  expect(doc.title).toBeUndefined();
  const signedRes = await api.get(doc.signed_file);
  expect(signedRes.ok()).toBeTruthy();
  const signedBytes = await signedRes.body();
  // The sealed copy must still carry the ASCII85 stream, or this
  // spec would not exercise the decoder it exists for.
  expect(signedBytes.toString("latin1")).toContain("ASCII85Decode");

  await page.goto("/verify");
  await page.getByRole("button", { name: "Check on this device" }).click();
  await expect(page.getByText(/Your file never leaves this browser/)).toBeVisible();
  await page.locator('input[type="file"]').setInputFiles({
    name: "signed-ascii85.pdf",
    mimeType: "application/pdf",
    buffer: signedBytes,
  });
  await page.getByRole("button", { name: "Verify on this device" }).click();
  await expect(
    page.getByText("Valid - this is a genuine document sealed by SignSeen."),
  ).toBeVisible();
  await expect(page.getByText(title)).toBeVisible();
  await expect(
    page.getByText(/could not be read on this device/),
  ).toHaveCount(0);
});

test("file URLs: token-less browser navigation gets 403 JSON, not a 500", async ({
  page,
}) => {
  test.skip(!MAILPIT_URL, "needs the compose test stack's Mailpit");
  const id = runId();
  const { token } = await createSigningLink(page, {
    title: `E2E File URL ${id}`,
    senderEmail: `e2e-fileurl-sender-${id}@example.com`,
    signerEmail: `e2e-fileurl-signer-${id}@example.com`,
  });
  const docId = await documentIdForToken(token);

  // A browser pasting a download URL without its token sends
  // Accept: text/html. The answer is the same 403 JSON an API
  // client gets, for both file kinds.
  for (const kind of ["signed", "original"]) {
    const response = await page.goto(
      `${API_URL}/api/documents/${docId}/files/${kind}/`,
    );
    expect(response).not.toBeNull();
    expect(response!.status()).toBe(403);
    expect(response!.headers()["content-type"]).toContain(
      "application/json",
    );
    const body = JSON.parse(await page.locator("body").innerText());
    expect(body.error).toBeTruthy();
  }
});
