import { readFileSync } from "node:fs";
import { deflateSync } from "node:zlib";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  extractContentText,
  extractPdfPages,
  parseCertificateSections,
  sha256Hex,
  UnsupportedPdfError,
  verifyDocumentLocally,
} from "./clientVerify";

const SEALED = new URL(
  "./__fixtures__/sealed-sample.pdf",
  import.meta.url,
);
const UNSIGNED = new URL(
  "./__fixtures__/unsigned-sample.pdf",
  import.meta.url,
);

const DOC_ID = "11111111-1111-1111-1111-111111111111";
const SEAL = "a".repeat(64);

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn());
});

/** Assemble a minimal PDF from object bodies, with a correct
 * classic xref table. `bodies` are numbered from 1 in order; a
 * body may be a string (a plain object) or bytes (a stream object
 * built by streamObj, so binary data is never re-encoded). */
function buildPdf(bodies: (string | Uint8Array)[]): Uint8Array {
  const enc = new TextEncoder();
  const parts: Uint8Array[] = [];
  let offset = 0;
  const offsets: number[] = [];
  const push = (s: string | Uint8Array) => {
    const bytes = typeof s === "string" ? enc.encode(s) : s;
    parts.push(bytes);
    offset += bytes.length;
  };
  push("%PDF-1.7\n");
  bodies.forEach((body, i) => {
    offsets.push(offset);
    push(`${i + 1} 0 obj\n`);
    push(body);
    push("\nendobj\n");
  });
  const xrefAt = offset;
  let xref = `xref\n0 ${bodies.length + 1}\n0000000000 65535 f \n`;
  offsets.forEach((o) => {
    xref += `${String(o).padStart(10, "0")} 00000 n \n`;
  });
  push(xref);
  push(
    `trailer\n<< /Size ${bodies.length + 1} /Root 1 0 R >>\nstartxref\n${xrefAt}\n%%EOF\n`,
  );
  const out = new Uint8Array(offset);
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

/** A stream object as raw bytes: dict + `stream` + binary data +
 * `endstream`. Kept as bytes so compressed data survives the
 * builder untouched (encoding it as text would corrupt it). */
function streamObj(dict: string, data: Uint8Array): Uint8Array {
  const enc = new TextEncoder();
  const head = enc.encode(
    `<< ${dict} /Length ${data.length} >>\nstream\n`,
  );
  const tail = enc.encode("\nendstream");
  const out = new Uint8Array(head.length + data.length + tail.length);
  out.set(head, 0);
  out.set(data, head.length);
  out.set(tail, head.length + data.length);
  return out;
}

describe("extractPdfPages on a real sealed PDF", () => {
  it("reads the pages in order, including the certificate page", async () => {
    const bytes = new Uint8Array(readFileSync(SEALED));
    const { pages, totalPages } = await extractPdfPages(bytes);
    expect(totalPages).toBe(2);
    expect(pages).toHaveLength(2);
    expect(pages[0]).toContain("Test document for client-side verification.");
    expect(pages[1]).toContain("SIGNATURE CERTIFICATE");
    expect(pages[1]).toContain(`Document ID: ${DOC_ID}`);
    expect(pages[1]).toContain(`Audit seal: ${SEAL}`);
  });

  it("parses both signer sections with page numbers, and no emails", async () => {
    const bytes = new Uint8Array(readFileSync(SEALED));
    const { pages } = await extractPdfPages(bytes);
    const sections = parseCertificateSections(pages);
    expect(sections).toEqual([
      {
        document_id: DOC_ID,
        session_id: "22222222-2222-2222-2222-222222222222",
        audit_seal: SEAL,
        page: 1,
      },
      {
        document_id: DOC_ID,
        session_id: "33333333-3333-3333-3333-333333333333",
        audit_seal: SEAL,
        page: 1,
      },
    ]);
    // The claim carries IDs, seals, and pages only: signer emails
    // are never extracted, let alone sent.
    expect(JSON.stringify(sections)).not.toContain("jane@example.com");
    expect(JSON.stringify(sections)).not.toContain("bob@example.com");
  });

  it("returns null sections for an unsigned PDF", async () => {
    const bytes = new Uint8Array(readFileSync(UNSIGNED));
    const { pages, totalPages } = await extractPdfPages(bytes);
    expect(totalPages).toBe(1);
    expect(parseCertificateSections(pages)).toBeNull();
  });
});

describe("extractContentText", () => {
  it("reads literal-string Tj with escapes", () => {
    const data = new TextEncoder().encode(
      "BT /F1 12 Tf 72 72 Td (Hello \\(World\\)) Tj ET",
    );
    expect(extractContentText(data)).toBe("Hello (World)");
  });

  it("reads hex-string TJ and joins kerning-split strings", () => {
    const data = new TextEncoder().encode(
      "BT [<48656c6c6f> 120 <20576f726c64>] TJ ET",
    );
    expect(extractContentText(data)).toBe("Hello World");
  });

  it("keeps one line per text operation", () => {
    const data = new TextEncoder().encode(
      "BT (First line) Tj T* (Second line) Tj ET",
    );
    expect(extractContentText(data)).toBe("First line\nSecond line");
  });
});

describe("extractPdfPages on hand-built PDFs", () => {
  it("reads uncompressed streams and a /Contents array", async () => {
    const content1 = new TextEncoder().encode(
      "BT (Page one) Tj ET",
    );
    const content2 = new TextEncoder().encode(
      "BT (SIGNATURE CERTIFICATE) Tj (Signer: Jane) Tj " +
        `(Document ID: ${DOC_ID}) Tj ` +
        "(Session ID: 22222222-2222-2222-2222-222222222222) Tj " +
        `(Audit seal: ${SEAL}) Tj ET`,
    );
    const pdf = buildPdf([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
        "/Contents [4 0 R 5 0 R] >>",
      streamObj("", content1),
      streamObj("", content2),
    ]);
    const { pages, totalPages } = await extractPdfPages(pdf);
    expect(totalPages).toBe(1);
    expect(pages[0]).toContain("Page one");
    const sections = parseCertificateSections(pages);
    expect(sections).toHaveLength(1);
    expect(sections?.[0].page).toBe(0);
    expect(sections?.[0].document_id).toBe(DOC_ID);
  });

  it("reads FlateDecode streams", async () => {
    const content = deflateSync(
      `BT (SIGNATURE CERTIFICATE) Tj (Signer: Jane) Tj ` +
        `(Document ID: ${DOC_ID}) Tj ` +
        "(Session ID: 22222222-2222-2222-2222-222222222222) Tj " +
        `(Audit seal: ${SEAL}) Tj ET`,
    );
    const pdf = buildPdf([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
        "/Contents 4 0 R >>",
      streamObj("/Filter /FlateDecode", content),
    ]);
    const { pages } = await extractPdfPages(pdf);
    expect(parseCertificateSections(pages)).toHaveLength(1);
  });

  it("reads ASCII85Decode+FlateDecode streams with packed filter names", async () => {
    // Original-document pages from common producers carry content
    // streams filtered [/ASCII85Decode/FlateDecode] - names packed
    // with no whitespace. One such page must not block the check.
    const plain = deflateSync(
      `BT (SIGNATURE CERTIFICATE) Tj (Signer: Jane) Tj ` +
        `(Document ID: ${DOC_ID}) Tj ` +
        "(Session ID: 22222222-2222-2222-2222-222222222222) Tj " +
        `(Audit seal: ${SEAL}) Tj ET`,
    );
    const ascii85 = (data: Uint8Array): Uint8Array => {
      let out = "";
      for (let i = 0; i < data.length; i += 4) {
        const chunk = data.slice(i, i + 4);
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
      return new TextEncoder().encode(`${out}~>`);
    };
    const pdf = buildPdf([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
        "/Contents 4 0 R >>",
      streamObj("/Filter[/ASCII85Decode/FlateDecode]", ascii85(plain)),
    ]);
    const { pages } = await extractPdfPages(pdf);
    expect(pages[0]).toContain("SIGNATURE CERTIFICATE");
    expect(parseCertificateSections(pages)).toHaveLength(1);
  });

  it("ignores image streams, even when they contain certificate text", async () => {
    // A naive whole-file scan would find this text; the parser only
    // reads streams listed as a page's /Contents.
    const fakeCert = new TextEncoder().encode(
      "SIGNATURE CERTIFICATE\nSigner: Mallory\n" +
        `Document ID: ${DOC_ID}\n` +
        "Session ID: 44444444-4444-4444-4444-444444444444\n" +
        `Audit seal: ${"b".repeat(64)}\n`,
    );
    const content = new TextEncoder().encode("BT (Ordinary page) Tj ET");
    const pdf = buildPdf([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
        "/Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>",
      streamObj("", content),
      streamObj(
        "/Type /XObject /Subtype /Image /Width 2 /Height 2 " +
          "/BitsPerComponent 8 /ColorSpace /DeviceGray",
        fakeCert,
      ),
    ]);
    const { pages } = await extractPdfPages(pdf);
    expect(pages[0]).toContain("Ordinary page");
    expect(pages[0]).not.toContain("SIGNATURE CERTIFICATE");
    expect(parseCertificateSections(pages)).toBeNull();
  });

  it("throws UnsupportedPdfError for an unknown content filter", async () => {
    const pdf = buildPdf([
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
        "/Contents 4 0 R >>",
      streamObj("/Filter /DCTDecode", new TextEncoder().encode("xxxx")),
    ]);
    await expect(extractPdfPages(pdf)).rejects.toBeInstanceOf(
      UnsupportedPdfError,
    );
  });

  it("throws UnsupportedPdfError when the page tree is missing", async () => {
    const pdf = buildPdf([
      "<< /Type /Catalog /Pages 9 0 R >>",
      "<< /Type /Page /Parent 9 0 R /MediaBox [0 0 612 792] >>",
    ]);
    await expect(extractPdfPages(pdf)).rejects.toBeInstanceOf(
      UnsupportedPdfError,
    );
  });

  it("rejects a non-PDF file", async () => {
    await expect(
      extractPdfPages(new TextEncoder().encode("hello, not a pdf")),
    ).rejects.toThrow("doesn't look like a PDF");
  });
});

describe("sha256Hex", () => {
  it("hashes the standard test vector", async () => {
    expect(await sha256Hex(new TextEncoder().encode("abc"))).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    );
  });
});

describe("verifyDocumentLocally", () => {
  it("sends only claims and the file hash, never the bytes", async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({
        valid: true,
        document_title: "Contract",
        signed_at: "2026-11-11T18:02:30Z",
        signer_count: 2,
      }),
    );
    const bytes = new Uint8Array(readFileSync(SEALED));
    const file = new File([bytes as unknown as BlobPart], "signed.pdf", {
      type: "application/pdf",
    });
    const result = await verifyDocumentLocally(file);
    expect(result).toEqual({
      valid: true,
      document_title: "Contract",
      signed_at: "2026-11-11T18:02:30Z",
      signer_count: 2,
    });
    expect(fetch).toHaveBeenCalledTimes(1);
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toContain("/api/verify/hash/");
    expect(init?.method).toBe("POST");
    const body = JSON.parse(init?.body as string);
    expect(body.total_pages).toBe(2);
    expect(body.sections).toHaveLength(2);
    expect(body.file_sha256).toMatch(/^[0-9a-f]{64}$/);
    // No document bytes, no signer names or emails in the claim.
    const raw = init?.body as string;
    expect(raw).not.toContain("jane@example.com");
    expect(raw).not.toContain("bob@example.com");
    expect(raw).not.toContain("Test document for client-side");
    const headers = init?.headers as Headers | undefined;
    expect(headers?.get("Authorization")).toBeNull();
  });

  it("returns not_a_signseen_document locally for an unsigned PDF, with no server call", async () => {
    const bytes = new Uint8Array(readFileSync(UNSIGNED));
    const file = new File([bytes as unknown as BlobPart], "plain.pdf", {
      type: "application/pdf",
    });
    const result = await verifyDocumentLocally(file);
    expect(result).toEqual({
      valid: false,
      reason: "not_a_signseen_document",
    });
    expect(fetch).not.toHaveBeenCalled();
  });

  it("throws for a non-PDF file", async () => {
    const file = new File(["hello"], "notes.txt", { type: "text/plain" });
    await expect(verifyDocumentLocally(file)).rejects.toThrow(
      "doesn't look like a PDF",
    );
  });
});
