import { type Locator, type Page } from "@playwright/test";
import path from "node:path";
import { deflateSync } from "node:zlib";

// Small deterministic fixtures shared by the specs. The PDF is a one-page
// agreement; the JPEG stands in for the signer's witness photo (the fake
// media device covers the live-camera path separately).
const SAMPLE_PDF_B64 =
  "JVBERi0xLjcKJcK1wrYKJSBXcml0dGVuIGJ5IE11UERGIDEuMjguNQoKMSAwIG9iago8PC9UeXBlL0NhdGFsb2cvUGFnZXMgMiAwIFIvSW5mbzw8L1Byb2R1Y2VyKE11UERGIDEuMjguNSk+Pj4+CmVuZG9iagoKMiAwIG9iago8PC9UeXBlL1BhZ2VzL0NvdW50IDEvS2lkc1s0IDAgUl0+PgplbmRvYmoKCjMgMCBvYmoKPDwvRm9udDw8L2hlbHYgNSAwIFI+Pj4+CmVuZG9iagoKNCAwIG9iago8PC9UeXBlL1BhZ2UvTWVkaWFCb3hbMCAwIDU5NSA4NDJdL1JvdGF0ZSAwL1Jlc291cmNlcyAzIDAgUi9QYXJlbnQgMiAwIFIvQ29udGVudHNbNiAwIFIgNyAwIFJdPj4KZW5kb2JqCgo1IDAgb2JqCjw8L1R5cGUvRm9udC9TdWJ0eXBlL1R5cGUxL0Jhc2VGb250L0hlbHZldGljYS9FbmNvZGluZy9XaW5BbnNpRW5jb2Rpbmc+PgplbmRvYmoKCjYgMCBvYmoKPDwvTGVuZ3RoIDg4Pj4Kc3RyZWFtCgpxCkJUCjEgMCAwIDEgNzIgNzcwIFRtCi9oZWx2IDExIFRmIFs8NDUzMjQ1MjA1MzYxNmQ3MDZjNjUyMDQxNjc3MjY1NjU2ZDY1NmU3ND5dVEoKRVQKUQoKZW5kc3RyZWFtCmVuZG9iagoKNyAwIG9iago8PC9MZW5ndGggMTI2L0ZpbHRlci9GbGF0ZURlY29kZT4+CnN0cmVhbQp42i2LMQ4CMQwEe7/CPyBx4vVFQhRINHQnpTtRkUQUUNDwfnwBufLsDL3pXCly8ItswpaF64sOj/78cIxcB29HzVhQLElAxkAyRYOiuxx+3BIKDN3pZOjO9kolaMAd0YqZybSW2XnvbnNrSPt/e6OWfO+nW73SpdJKX7iZJOQKZW5kc3RyZWFtCmVuZG9iagoKeHJlZgowIDgKMDAwMDAwMDAwMCA2NTUzNSBmIAowMDAwMDAwMDQyIDAwMDAwIG4gCjAwMDAwMDAxMjAgMDAwMDAgbiAKMDAwMDAwMDE3MiAwMDAwMCBuIAowMDAwMDAwMjEzIDAwMDAwIG4gCjAwMDAwMDAzMjYgMDAwMDAgbiAKMDAwMDAwMDQxNSAwMDAwMCBuIAowMDAwMDAwNTUyIDAwMDAwIG4gCgp0cmFpbGVyCjw8L1NpemUgOC9Sb290IDEgMCBSL0lEWzwyMjcwQzI5QzMyNjc2M0MyOEQyMkMzQjJDM0FGQzM4Qj48ODc4REU1RUFGNzgwRTU0MTJCRDZBQjM3NjdENTc2NTc+XT4+CnN0YXJ0eHJlZgo3NDcKJSVFT0YK";

const SAMPLE_JPEG_B64 =
  "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAUDBAQEAwUEBAQFBQUGBwwIBwcHBw8LCwkMEQ8SEhEPERETFhwXExQaFRERGCEYGh0dHx8fExciJCIeJBweHx7/2wBDAQUFBQcGBw4ICA4eFBEUHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh7/wAARCADwAUADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDmaKKK+zPmQooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKAP/9k=";

export function samplePdf() {
  return {
    name: "sample-agreement.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from(SAMPLE_PDF_B64, "base64"),
  };
}

// A one-page PDF whose content stream is filtered
// [/ASCII85Decode/FlateDecode] with the filter names packed together,
// the shape common PDF producers emit. Built in code (not a base64
// blob) so the filter chain stays visible: the on-device verifier
// must decode it to read the page, and a sealed copy of this file
// keeps the stream, which is what the ASCII85 verify spec asserts.
export function ascii85Pdf() {
  const content =
    "BT /F1 18 Tf 72 720 Td (E2E ASCII85 agreement) Tj ET\n" +
    "BT /F1 12 Tf 72 690 Td (The parties agree to the terms in this document.) Tj ET\n";
  const encoded = ascii85Encode(deflateSync(content));
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
      "/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
    `<< /Length ${encoded.length} /Filter[/ASCII85Decode/FlateDecode] >>\n` +
      `stream\n${encoded}\nendstream`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  let pdf = "%PDF-1.7\n";
  const offsets: number[] = [];
  objects.forEach((body, i) => {
    offsets.push(Buffer.byteLength(pdf));
    pdf += `${i + 1} 0 obj\n${body}\nendobj\n`;
  });
  const xrefAt = Buffer.byteLength(pdf);
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets) {
    pdf += `${String(offset).padStart(10, "0")} 00000 n \n`;
  }
  pdf +=
    `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\n` +
    `startxref\n${xrefAt}\n%%EOF\n`;
  return {
    name: "ascii85-agreement.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from(pdf, "latin1"),
  };
}

// PDF ASCII85: five printable characters per four bytes, "z" for a
// zero group, a partial final group shortened to n + 1 characters,
// terminated by "~>" (no "<~" prefix in PDF streams).
function ascii85Encode(data: Buffer): string {
  let out = "";
  for (let i = 0; i < data.length; i += 4) {
    const chunk = data.subarray(i, i + 4);
    if (chunk.length === 4 && chunk.every((b) => b === 0)) {
      out += "z";
      continue;
    }
    let value = 0;
    for (let j = 0; j < 4; j += 1) value = value * 256 + (chunk[j] ?? 0);
    let encoded = "";
    for (let j = 0; j < 5; j += 1) {
      encoded = String.fromCharCode((value % 85) + 33) + encoded;
      value = Math.floor(value / 85);
    }
    out += encoded.slice(0, chunk.length + 1);
  }
  return `${out}~>`;
}

export function samplePhoto() {
  return {
    name: "witness.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.from(SAMPLE_JPEG_B64, "base64"),
  };
}

export function runId(): string {
  return Date.now().toString(36);
}

// Deterministic shots for the visual review queue land in e2e/screenshots/
// (git-ignored, uploaded as a CI artifact). Names are numbered in flow
// order; each captures a state a human may want to eyeball.
export async function shot(page: Page, name: string) {
  await page.screenshot({
    path: path.join(__dirname, "..", "screenshots", name),
    fullPage: true,
  });
}

// Draw a simple continuous stroke on the signature canvas with the mouse -
// enough ink for the pad to accept it and enable its continue button.
// Defaults to the first canvas on the page; pass a locator when the page
// has more than one pad (the ceremony renders the document pad plus one
// pad per signature field, inside its modal).
export async function drawSignature(page: Page, canvas?: Locator) {
  const target = canvas ?? page.locator("canvas");
  const box = await target.boundingBox();
  if (!box) throw new Error("signature canvas not visible");
  const y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width * 0.15, y);
  await page.mouse.down();
  for (let i = 1; i <= 12; i++) {
    await page.mouse.move(
      box.x + box.width * (0.15 + 0.06 * i),
      y + Math.sin(i) * box.height * 0.18,
    );
  }
  await page.mouse.up();
}
