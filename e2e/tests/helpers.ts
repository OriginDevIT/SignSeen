import { test, expect, request, devices, type Browser, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { samplePdf, samplePhoto, drawSignature } from "./fixtures";

export const API_URL = process.env.E2E_API_URL ?? "http://localhost:8000";
export const MAILPIT_URL = process.env.E2E_MAILPIT_URL; // optional, compose test stack only

export function apiContext() {
  return request.newContext({ baseURL: API_URL });
}

// Create a document + signing link through the desktop /send wizard
// (#89): step 1 creates a draft (no sessions, no emails), step 2 is
// skipped, step 3 sends. The signer email is required by the form
// since the email-first send change (#58), so it is a required option
// here: a spec that forgets it would stall at "Ready to sign" instead
// of failing at the call.
export async function createSigningLink(
  page: Page,
  opts: {
    title: string;
    senderEmail: string;
    signerEmail: string;
    /** Sender option (#73): require a witness photo (premium senders). */
    photoRequired?: boolean;
    /** Upload this file instead of the sample PDF. */
    file?: ReturnType<typeof samplePdf>;
  },
): Promise<{ signingUrl: string; token: string }> {
  await page.goto("/send");
  await page.getByPlaceholder("e.g. Contractor Agreement").fill(opts.title);
  await page.getByPlaceholder("you@example.com").first().fill(opts.senderEmail);
  await page.getByPlaceholder("jane@example.com").fill(opts.signerEmail);
  if (opts.photoRequired) {
    await page
      .getByRole("checkbox", { name: /Require a witness photo/ })
      .check();
  }
  await page
    .locator('input[type="file"]')
    .setInputFiles(opts.file ?? samplePdf());
  await page.getByRole("button", { name: "Continue to place fields" }).click();
  await expect(page.getByText(/Step 2 of 3/)).toBeVisible();
  await page
    .getByRole("button", { name: "Skip - no fields needed, continue to review" })
    .click();
  await expect(page.getByText(/Step 3 of 3/)).toBeVisible();
  await confirmSenderEmail(page, opts.senderEmail);
  await page.getByRole("button", { name: "Send document" }).click();
  await expect(page.getByText("Ready to sign")).toBeVisible();
  // The confirmation no longer shows a counterparty's link (#250):
  // the signing link reaches the signer by email only, so read it
  // from the invite in Mailpit like a real signer would.
  return signingLinkFromMail(opts.signerEmail);
}


// Sender representation (#429): check the 18+ representation box on
// step 3 when it is present and not already checked.
export async function acceptSenderAgeRepresentation(
  page: Page,
): Promise<void> {
  const box = page.getByRole("checkbox", {
    name: /I represent that each signer is 18 years of age or older/,
  });
  if ((await box.count()) > 0 && !(await box.isChecked())) {
    await box.check();
  }
}

// Pre-signing affirmations (#429): Terms/Privacy assent,
// electronic-signing consent, and 18+ confirmation gate Start.
export async function acceptSignerAssent(page: Page): Promise<void> {
  for (const name of [
    /I agree to the Terms of Service and Privacy Policy/,
    /I consent to sign this document electronically/,
    /I confirm that I am 18 years of age or older/,
  ]) {
    await page.getByRole("checkbox", { name }).check();
  }
}

// Sender identity confirmation (#370): on step 3, an unverified
// sender confirms the sender address with the code emailed to it
// (read from Mailpit). Verified accounts sending as themselves see
// no panel and this is a no-op.
export async function confirmSenderEmail(
  page: Page,
  senderEmail: string,
): Promise<void> {
  await acceptSenderAgeRepresentation(page);
  const requestButton = page.getByRole("button", { name: "Email me a code" });
  // A verified account's panel can flash before the account loads;
  // if Send is already enabled, no confirmation is needed.
  const sendButton = page.getByRole("button", { name: "Send document" });
  if ((await requestButton.count()) === 0) return;
  if (await sendButton.isEnabled().catch(() => false)) return;
  // A reused sender address may already hold older codes; only a
  // message that arrives after this click carries the live code.
  const api = await request.newContext();
  const search = async () => {
    const res = await api.get(
      `${MAILPIT_URL}/api/v1/search?query=${encodeURIComponent(`to:${senderEmail}`)}`,
    );
    const data = await res.json();
    return (data.messages ?? []).filter((m: { Subject: string }) =>
      m.Subject.startsWith("Confirm your email to send:"),
    );
  };
  const before = new Set((await search()).map((m: { ID: string }) => m.ID));
  await requestButton.click();
  let fresh: { ID: string } | undefined;
  await expect
    .poll(
      async () => {
        fresh = (await search()).find(
          (m: { ID: string }) => !before.has(m.ID),
        );
        return fresh?.ID ?? null;
      },
      { timeout: 15_000 },
    )
    .not.toBeNull();
  const body = await mailBody(fresh!.ID);
  const match = body.match(/code is: (\d{6})/);
  expect(match).not.toBeNull();
  await page.getByPlaceholder("6-digit code").fill(match![1]);
  await page.getByRole("button", { name: "Confirm code" }).click();
  await expect(requestButton).toHaveCount(0);
}

// Read a signer's invite link from Mailpit: the signing link is a
// bearer token (#250), so the product no longer exposes a
// counterparty's link on the confirmation page - the inbox is the
// only channel. Skips the caller when Mailpit is not configured
// (the happy-path spec uses the same convention).
export async function signingLinkFromMail(
  signerEmail: string,
): Promise<{ signingUrl: string; token: string }> {
  test.skip(!MAILPIT_URL, "needs the compose test stack's Mailpit");
  const msg = await waitForMail(`to:${signerEmail}`, (m) =>
    m.Subject.startsWith("Please sign:"),
  );
  const body = await mailBody(msg.ID);
  // Tokens are token_urlsafe(32): A-Za-z0-9 plus - and _ - the class
  // must include the underscore or a link truncates at the first one
  // and the ceremony reports no such session.
  const match = body.match(/(https?:\/\/[^\s"'<>]*\/s\/[A-Za-z0-9_-]+)/);
  expect(match).not.toBeNull();
  const signingUrl = match![1];
  expect(signingUrl).toContain("/s/");
  const token = signingUrl.split("/s/")[1].split(/[?#]/)[0];
  return { signingUrl, token };
}

// Drive the mobile ceremony to the done screen. withPhoto uses the
// test-only hidden file input (the live-camera path has its own spec;
// no UI in the product triggers the input); without it the signer
// taps "Skip photo & submit".
export async function sealCeremony(
  browser: Browser,
  signingUrl: string,
  opts: { withPhoto?: boolean } = {},
): Promise<void> {
  const signerContext = await browser.newContext({ ...devices["Pixel 7"] });
  const signer = await signerContext.newPage();
  try {
    await signer.goto(signingUrl);
    await acceptSignerAssent(signer);
    await signer.getByRole("button", { name: "Start signing" }).click();
    await expect(signer.locator("canvas")).toBeVisible();
    await drawSignature(signer);
    await signer.getByRole("button", { name: /Looks good/ }).click();
    await expect(signer.getByText("2. Seen")).toBeVisible();
    if (opts.withPhoto) {
      await signer.getByLabel(/I consent to having my photo captured/).check();
      await signer.locator('input[type="file"]').setInputFiles(samplePhoto());
      await expect(signer.getByAltText("Witness photo preview")).toBeVisible();
      await signer.getByRole("button", { name: "Seal it - submit" }).click();
    } else {
      await signer.getByRole("button", { name: "Skip photo & submit" }).click();
    }
    await expect(signer.getByText("Signed. Seen. Sealed.")).toBeVisible();
  } finally {
    await signerContext.close();
  }
}

export async function documentIdForToken(token: string): Promise<string> {
  const api = await apiContext();
  const res = await api.get(`/api/sessions/${token}/`);
  expect(res.ok()).toBeTruthy();
  return (await res.json()).document;
}

// Poll Mailpit until a message matches, then return its summary.
// Skips the caller when Mailpit is not configured (the happy-path spec
// uses the same convention).
export async function waitForMail(
  query: string,
  match: (m: { ID: string; Subject: string }) => boolean,
): Promise<{ ID: string; Subject: string }> {
  const api = await request.newContext();
  let found: { ID: string; Subject: string } | null = null;
  await expect
    .poll(
      async () => {
        const res = await api.get(
          `${MAILPIT_URL}/api/v1/search?query=${encodeURIComponent(query)}`,
        );
        const data = await res.json();
        found = (data.messages ?? []).find(match) ?? null;
        return found !== null;
      },
      { timeout: 20_000 },
    )
    .toBe(true);
  return found!;
}

export async function mailBody(id: string): Promise<string> {
  const api = await request.newContext();
  const res = await api.get(`${MAILPIT_URL}/api/v1/message/${id}`);
  expect(res.ok()).toBeTruthy();
  const data = await res.json();
  return `${data.Text ?? ""}\n${data.HTML ?? ""}`;
}

// Append a sealed document to the visual-review manifest consumed by
// scripts/build-gallery.mjs (step 3). Each entry names what a human
// should check on that document's rendered pages.
export function recordGalleryDoc(entry: {
  label: string;
  docId: string;
  checks: string[];
}): void {
  const line = JSON.stringify(entry) + "\n";
  fs.appendFileSync(
    path.join(__dirname, "..", "gallery-manifest.jsonl"),
    line,
  );
}
