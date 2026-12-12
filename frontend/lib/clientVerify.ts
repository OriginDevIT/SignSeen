/** Client-side document verification (#267).
 *
 * The browser checks a sealed PDF without uploading its bytes: it
 * parses the PDF, extracts the certificate claims, and hashes the
 * file locally. Only identifiers and hashes are then sent to the
 * server (see verifyDocumentHash in ./api), which runs the same
 * audit-trail checks as the upload endpoint - the two paths agree
 * by construction.
 *
 * The parser here is deliberately minimal: it reads the page tree
 * and the content streams of the pages it needs, and nothing else.
 * Image and font streams are never inflated, so a 15 MB file with
 * large photos stays cheap to read. Anything the parser cannot
 * handle (encrypted files, object streams, an unknown content
 * filter, a missing page tree) throws UnsupportedPdfError: the
 * caller must then offer the server upload path instead of calling
 * the file invalid. A file the parser CAN read but which carries
 * no certificate is genuinely not a sealed document, and parses
 * to null sections.
 */

import { MAX_VERIFY_FILE_BYTES, verifyDocumentHash, type VerifyVerdict } from "./api";

/** The most certificate pages a sealed file can carry: one page
 * per four signers, plus one when the footer spills. Mirrors
 * MAX_CERTIFICATE_PAGES in backend/apps/signing/verify.py. */
export const MAX_CERTIFICATE_PAGES = 6;

export interface CertificateSection {
  document_id: string;
  session_id: string;
  audit_seal: string;
  /** 0-based page the section was found on. */
  page: number;
}

/** The PDF cannot be parsed on this device (unsupported structure,
 * encryption, or a missing decompressor). Not a verdict: the file
 * may be perfectly genuine, this reader just cannot check it. */
export class UnsupportedPdfError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UnsupportedPdfError";
  }
}

const UUID_RE =
  /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
const SEAL_RE = /^[0-9a-fA-F]{64}$/;

/** SHA-256 of bytes, lowercase hex. Needs a secure context
 * (localhost or https); throws when WebCrypto is unavailable. */
export async function sha256Hex(data: Uint8Array): Promise<string> {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle) {
    throw new UnsupportedPdfError(
      "This browser cannot hash the file on this device - " +
        "on-device checking needs a secure connection (https or localhost).",
    );
  }
  const digest = await subtle.digest(
    "SHA-256",
    data as unknown as BufferSource,
  );
  return [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

interface PdfObject {
  dict: string;
  stream: Uint8Array | null;
}

/** Parse the indirect objects of a PDF.
 *
 * Each object is `N G obj ... endobj`; a stream object carries
 * `stream` / `endstream` with a `/Length` in its dict. Only the
 * dict is decoded as text - stream bytes stay binary. A /Length
 * that names another object is not resolved (MuPDF, which writes
 * every sealed file, always writes direct lengths); such a stream
 * is read up to `endstream` instead.
 */
function parseObjects(bytes: Uint8Array): Map<number, PdfObject> {
  const text = new TextDecoder("latin1").decode(bytes);
  const objects = new Map<number, PdfObject>();
  // Object headers come from the xref table when the file has a
  // classic one: exact byte offsets, immune to phantom headers
  // inside binary streams (a photo's bytes can contain text that
  // looks like `12 0 obj`). The header scan below is the fallback
  // for files without a usable table.
  const headers = xrefHeaders(text) ?? scanHeaders(text);
  // Xref subsections are not necessarily in file order (incremental
  // updates append sections), so sort by offset before slicing.
  headers.sort((a, b) => a.offset - b.offset);
  for (let h = 0; h < headers.length; h += 1) {
    const { num, bodyStart } = headers[h];
    const bodyEnd =
      h + 1 < headers.length ? headers[h + 1].offset : text.length;
    const body = text.slice(bodyStart, bodyEnd);
    const { dict, end } = readDict(body);
    let stream: Uint8Array | null = null;
    const streamAt = findStream(body, end);
    if (streamAt !== null) {
      const dataStart = bodyStart + streamAt;
      const length = readLength(dict);
      if (length !== null) {
        stream = bytes.slice(dataStart, dataStart + length);
      } else {
        const endStream = text.indexOf("endstream", dataStart);
        if (endStream === -1) {
          throw new UnsupportedPdfError(
            "This file's structure could not be read on this device.",
          );
        }
        stream = bytes.slice(dataStart, endStream);
        // Trim the newline before endstream.
        while (
          stream.length > 0 &&
          (stream[stream.length - 1] === 0x0a ||
            stream[stream.length - 1] === 0x0d)
        ) {
          stream = stream.slice(0, -1);
        }
      }
    }
    objects.set(num, { dict, stream });
  }
  if (objects.size === 0) {
    throw new UnsupportedPdfError(
      "This file's structure could not be read on this device.",
    );
  }
  return objects;
}

/** Object headers from the classic xref table: {num, offset of
 * `N G obj`, bodyStart just past it}. Returns null when the file
 * has no usable table (xref streams, missing startxref). */
function xrefHeaders(
  text: string,
): { num: number; offset: number; bodyStart: number }[] | null {
  const at = text.lastIndexOf("startxref");
  if (at === -1) return null;
  const num = text.slice(at).match(/startxref\s*(\d+)/);
  if (!num) return null;
  const offset = Number(num[1]);
  if (!text.startsWith("xref", offset)) return null;
  const headers: { num: number; offset: number; bodyStart: number }[] = [];
  let pos = offset + 4;
  while (pos < text.length) {
    const line = text.slice(pos).match(/^\s*(\d+)\s+(\d+)\s*\n/);
    if (!line) break;
    const first = Number(line[1]);
    const count = Number(line[2]);
    pos += line[0].length;
    for (let k = 0; k < count; k += 1) {
      const entry = text.slice(pos, pos + 20);
      const m = entry.match(/^(\d{10})\s+(\d{5})\s+([nf])/);
      if (!m) break;
      if (m[3] === "n") {
        const objOffset = Number(m[1]);
        const head = text
          .slice(objOffset, objOffset + 32)
          .match(/^(\d+)\s+(\d+)\s+obj\b/);
        if (head && Number(head[1]) === first + k) {
          headers.push({
            num: first + k,
            offset: objOffset,
            bodyStart: objOffset + head[0].length,
          });
        }
      }
      pos += 20;
    }
  }
  return headers.length > 0 ? headers : null;
}

/** Fallback header scan when no xref table is usable. */
function scanHeaders(
  text: string,
): { num: number; offset: number; bodyStart: number }[] {
  const headers: { num: number; offset: number; bodyStart: number }[] = [];
  const header = /(\d+)\s+(\d+)\s+obj\b/g;
  let match: RegExpExecArray | null;
  while ((match = header.exec(text)) !== null) {
    headers.push({
      num: Number(match[1]),
      offset: match.index,
      bodyStart: match.index + match[0].length,
    });
  }
  return headers;
}
function readDict(body: string): { dict: string; end: number } {
  const start = body.indexOf("<<");
  if (start === -1) return { dict: "", end: 0 };
  let depth = 0;
  let i = start;
  while (i < body.length - 1) {
    if (body[i] === "(") {
      i = skipLiteralString(body, i);
      continue;
    }
    if (body[i] === "<" && body[i + 1] === "<") {
      depth += 1;
      i += 2;
      continue;
    }
    if (body[i] === ">" && body[i + 1] === ">") {
      depth -= 1;
      i += 2;
      if (depth === 0) return { dict: body.slice(start, i), end: i };
      continue;
    }
    i += 1;
  }
  return { dict: "", end: 0 };
}

function skipLiteralString(text: string, at: number): number {
  // at points at "(": skip to its matching ")" (nesting + escapes).
  let depth = 0;
  let i = at;
  while (i < text.length) {
    const c = text[i];
    if (c === "\\") {
      i += 2;
      continue;
    }
    if (c === "(") depth += 1;
    if (c === ")") {
      depth -= 1;
      if (depth === 0) return i + 1;
    }
    i += 1;
  }
  return text.length;
}

/** Offset (into body) just past `stream` and its line ending, or
 * null when this object has no stream. Searched after the dict,
 * so a dict value can never be mistaken for the keyword. */
function findStream(body: string, from: number): number | null {
  const rel = body.slice(from).search(/stream(\r\n|\r|\n)/);
  if (rel === -1) return null;
  const after = body.slice(from + rel).match(/stream(\r\n|\r|\n)/);
  if (!after) return null;
  return from + rel + after[0].length;
}

/** Direct integer /Length from a dict, or null. */
function readLength(dict: string): number | null {
  const match = dict.match(/\/Length\s+(\d+)/);
  return match ? Number(match[1]) : null;
}

/** Indirect references (`N G R`) inside a value, in order. */
function readRefs(value: string): number[] {
  const refs: number[] = [];
  const re = /(\d+)\s+\d+\s+R/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(value)) !== null) refs.push(Number(m[1]));
  return refs;
}

/** Page object numbers in document order, from the /Pages tree. */
function pageOrder(objects: Map<number, PdfObject>): number[] {
  const pagesNode = [...objects.values()].find((obj) =>
    /\/Type\s*\/Pages(?![A-Za-z])/.test(obj.dict),
  );
  if (!pagesNode) {
    throw new UnsupportedPdfError(
      "This file's page list could not be read on this device.",
    );
  }
  const dictByNum = new Map<number, string>();
  for (const [num, obj] of objects) dictByNum.set(num, obj.dict);
  const order: number[] = [];
  const expand = (ref: number, depth: number) => {
    if (depth > 32) {
      throw new UnsupportedPdfError(
        "This file's page list could not be read on this device.",
      );
    }
    const dict = dictByNum.get(ref);
    if (!dict) return;
    if (/\/Type\s*\/Page(?![A-Za-z])/.test(dict)) {
      order.push(ref);
      return;
    }
    const kids = dict.match(/\/Kids\s*\[([^\]]*)\]/);
    if (kids) {
      for (const kid of readRefs(kids[1])) expand(kid, depth + 1);
    }
  };
  const kids = pagesNode.dict.match(/\/Kids\s*\[([^\]]*)\]/);
  if (!kids) {
    throw new UnsupportedPdfError(
      "This file's page list could not be read on this device.",
    );
  }
  for (const kid of readRefs(kids[1])) expand(kid, 0);
  if (order.length === 0) {
    throw new UnsupportedPdfError(
      "This file's page list could not be read on this device.",
    );
  }
  return order;
}

/** Decode an ASCII85Decode stream: groups of five printable
 * characters (! to u) carry four bytes, `z` is four zero bytes,
 * whitespace is ignored, and a short final group is padded with
 * `u`. The Adobe `<~` / `~>` framing is optional in PDF. */
function decodeAscii85(stream: Uint8Array): Uint8Array {
  const text = new TextDecoder("latin1").decode(stream);
  const out: number[] = [];
  let group: number[] = [];
  const flush = (count: number) => {
    let value = 0;
    for (let i = 0; i < 5; i += 1) {
      value = value * 85 + (group[i] ?? 84);
    }
    const bytes = [
      (value >>> 24) & 0xff,
      (value >>> 16) & 0xff,
      (value >>> 8) & 0xff,
      value & 0xff,
    ];
    out.push(...bytes.slice(0, count));
    group = [];
  };
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (c === "~") break;
    if (c === "<" && text[i + 1] === "~") {
      i += 1;
      continue;
    }
    if (/\s/.test(c)) continue;
    if (c === "z" && group.length === 0) {
      out.push(0, 0, 0, 0);
      continue;
    }
    const code = text.charCodeAt(i) - 33;
    if (code < 0 || code > 84) {
      throw new UnsupportedPdfError(
        "This file's structure could not be read on this device.",
      );
    }
    group.push(code);
    if (group.length === 5) flush(4);
  }
  if (group.length === 1) {
    throw new UnsupportedPdfError(
      "This file's structure could not be read on this device.",
    );
  }
  if (group.length > 1) flush(group.length - 1);
  return new Uint8Array(out);
}

/** Decode an ASCIIHexDecode stream: hex pairs, whitespace
 * ignored, `>` ends the data, an odd final digit pads with 0. */
function decodeAsciiHex(stream: Uint8Array): Uint8Array {
  const text = new TextDecoder("latin1").decode(stream);
  const hex = text.split(">")[0].replace(/\s+/g, "");
  const padded = hex.length % 2 ? `${hex}0` : hex;
  const out = new Uint8Array(padded.length / 2);
  for (let i = 0; i < out.length; i += 1) {
    out[i] = parseInt(padded.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

/** Apply a stream's filter chain in order, or return raw bytes
 * when the stream has no filter. FlateDecode, ASCII85Decode, and
 * ASCIIHexDecode are supported - original-document pages commonly
 * arrive as ASCII85+Flate, and one such page must not block the
 * whole check. Any other filter is unsupported. */
async function inflate(stream: Uint8Array, dict: string): Promise<Uint8Array> {
  const filter = dict.match(/\/Filter\s*(\[[^\]]*\]|\/[A-Za-z0-9]+)/);
  const name = filter ? filter[1] : "";
  if (!name) return stream;
  // Filter names may be packed with no whitespace between them
  // ([/ASCII85Decode/FlateDecode]), so match each name directly.
  const filters = name.match(/\/[A-Za-z0-9]+/g) ?? [];
  const supported =
    filters.length > 0 &&
    filters.every((f) =>
      ["/FlateDecode", "/ASCII85Decode", "/ASCIIHexDecode"].includes(f),
    );
  if (!supported) {
    throw new UnsupportedPdfError(
      "This file uses a compression this device cannot read - " +
        "try the upload check instead.",
    );
  }
  let data = stream;
  for (const f of filters) {
    if (f === "/ASCII85Decode") {
      data = decodeAscii85(data);
    } else if (f === "/ASCIIHexDecode") {
      data = decodeAsciiHex(data);
    } else {
      if (typeof DecompressionStream === "undefined") {
        throw new UnsupportedPdfError(
          "This browser cannot decompress this file on this device.",
        );
      }
      const ds = new DecompressionStream("deflate");
      const out = await new Response(
        new Blob([data as unknown as BlobPart]).stream().pipeThrough(ds),
      ).arrayBuffer();
      data = new Uint8Array(out);
    }
  }
  return data;
}

/** Pull the printable text out of a content stream: each
 * text-showing operation (`Tj`, `TJ`, `'`, `"`) contributes one
 * line; strings inside one operation are joined with nothing (a
 * TJ array splits a line for kerning, not for line breaks).
 * Literal strings honour escapes and octal codes; hex strings are
 * decoded byte by byte. */
export function extractContentText(data: Uint8Array): string {
  const text = new TextDecoder("latin1").decode(data);
  const lines: string[] = [];
  let current: string[] = [];
  const flush = () => {
    if (current.length > 0) {
      lines.push(current.join(""));
      current = [];
    }
  };
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (c === "%") {
      // Comment: to end of line.
      const end = text.indexOf("\n", i);
      i = end === -1 ? text.length : end + 1;
      continue;
    }
    if (c === "(") {
      const end = skipLiteralString(text, i);
      current.push(decodeLiteral(text.slice(i + 1, end - 1)));
      i = end;
      continue;
    }
    if (c === "<" && text[i + 1] !== "<") {
      const end = text.indexOf(">", i);
      if (end === -1) break;
      current.push(decodeHex(text.slice(i + 1, end)));
      i = end + 1;
      continue;
    }
    if (c === "T" && (text.startsWith("TJ", i) || text.startsWith("Tj", i))) {
      flush();
      i += 2;
      continue;
    }
    if ((c === "'" || c === '"') && /[\s]/.test(text[i - 1] ?? " ")) {
      flush();
      i += 1;
      continue;
    }
    if (c === "T" && text.startsWith("T*", i)) {
      flush();
      i += 2;
      continue;
    }
    i += 1;
  }
  flush();
  return lines.join("\n");
}

function decodeLiteral(raw: string): string {
  let out = "";
  let i = 0;
  while (i < raw.length) {
    const c = raw[i];
    if (c !== "\\") {
      out += c;
      i += 1;
      continue;
    }
    const next = raw[i + 1];
    if (next === undefined) break;
    if (next >= "0" && next <= "7") {
      let octal = "";
      let j = i + 1;
      while (j < raw.length && j < i + 4 && raw[j] >= "0" && raw[j] <= "7") {
        octal += raw[j];
        j += 1;
      }
      out += String.fromCharCode(parseInt(octal, 8));
      i = j;
      continue;
    }
    const simple: Record<string, string> = {
      n: "\n",
      r: "\r",
      t: "\t",
      "(": "(",
      ")": ")",
      "\\": "\\",
    };
    // A backslash before a line break is a continuation (nothing
    // emitted); any other escaped character stands for itself.
    if (next === "\n" || next === "\r") {
      i += next === "\r" && raw[i + 2] === "\n" ? 3 : 2;
      continue;
    }
    out += simple[next] ?? next;
    i += 2;
  }
  return out;
}

function decodeHex(raw: string): string {
  const hex = raw.replace(/\s+/g, "");
  let out = "";
  for (let i = 0; i + 1 < hex.length; i += 2) {
    out += String.fromCharCode(parseInt(hex.slice(i, i + 2), 16));
  }
  return out;
}

/** Extract the text of every page, in document order. Only the
 * streams a page lists as its /Contents are read - image and font
 * streams are never touched. Throws UnsupportedPdfError when the
 * structure cannot be parsed on this device. */
export async function extractPdfPages(
  bytes: Uint8Array,
): Promise<{ pages: string[]; totalPages: number }> {
  if (bytes.length < 5 || new TextDecoder("latin1").decode(bytes.slice(0, 5)) !== "%PDF-") {
    throw new Error("That doesn't look like a PDF - choose a .pdf file.");
  }
  const objects = parseObjects(bytes);
  const order = pageOrder(objects);
  const pages: string[] = [];
  for (const ref of order) {
    const page = objects.get(ref);
    if (!page) {
      pages.push("");
      continue;
    }
    const contents = page.dict.match(/\/Contents\s*(\[[^\]]*\]|\d+\s+\d+\s+R)/);
    if (!contents) {
      pages.push("");
      continue;
    }
    const refs = readRefs(contents[1]);
    const texts: string[] = [];
    for (const contentRef of refs) {
      const obj = objects.get(contentRef);
      if (!obj || obj.stream === null) continue;
      const data = await inflate(obj.stream, obj.dict);
      texts.push(extractContentText(data));
    }
    pages.push(texts.join("\n"));
  }
  return { pages, totalPages: order.length };
}

/** Parse certificate sections from page texts, mirroring
 * _extract_certificate in backend/apps/signing/verify.py: only
 * the last MAX_CERTIFICATE_PAGES pages are read, the
 * "SIGNATURE CERTIFICATE" header must be present, and a section
 * is complete only when it carries a document ID, a session ID,
 * and an audit seal. Returns null when the pages hold no
 * certificate. Signer names and emails are never extracted: the
 * claim needs only IDs, seals, and page numbers.
 */
export function parseCertificateSections(
  pages: string[],
): CertificateSection[] | null {
  const start = Math.max(0, pages.length - MAX_CERTIFICATE_PAGES);
  const window = pages.slice(start);
  if (!window.some((text) => text.includes("SIGNATURE CERTIFICATE"))) {
    return null;
  }
  const sections: CertificateSection[] = [];
  let current: CertificateSection | null = null;
  const complete = (s: CertificateSection) =>
    UUID_RE.test(s.document_id) &&
    UUID_RE.test(s.session_id) &&
    SEAL_RE.test(s.audit_seal);
  window.forEach((text, offset) => {
    const page = start + offset;
    for (const rawLine of text.split("\n")) {
      const line = rawLine.trim();
      if (line.startsWith("Signer:")) {
        current = { document_id: "", session_id: "", audit_seal: "", page };
        sections.push(current);
        continue;
      }
      if (current === null) continue;
      let match = line.match(
        /^Document ID:\s*([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\s*$/,
      );
      if (match) {
        current.document_id = match[1].toLowerCase();
        continue;
      }
      match = line.match(
        /^Session ID:\s*([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\s*$/,
      );
      if (match) {
        current.session_id = match[1].toLowerCase();
        continue;
      }
      match = line.match(/^Audit seal:\s*([0-9a-fA-F]{64})\s*$/);
      if (match) {
        current.audit_seal = match[1].toLowerCase();
      }
    }
  });
  const found = sections.filter(complete);
  return found.length > 0 ? found : null;
}

/** Verify a PDF on this device, without uploading its bytes.
 *
 * Parses the PDF and hashes it locally, then asks the server only
 * whether the extracted seal and the file hash match the audit
 * trail. The server never receives the document: the claim carries
 * certificate IDs, seals, page numbers, and the file hash, and
 * nothing else. Returns the same verdict shape as the upload
 * check. Throws UnsupportedPdfError when the file cannot be read
 * on this device (the caller should offer the upload check), and
 * Error for a file that is not a PDF or is over the size limit.
 */
export async function verifyDocumentLocally(
  file: File,
): Promise<VerifyVerdict> {
  if (file.size > MAX_VERIFY_FILE_BYTES) {
    throw new Error("That file is larger than 15 MB.");
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  const { pages, totalPages } = await extractPdfPages(bytes);
  const sections = parseCertificateSections(pages);
  if (sections === null) {
    return { valid: false, reason: "not_a_signseen_document" };
  }
  const fileSha256 = await sha256Hex(bytes);
  return verifyDocumentHash({
    sections,
    file_sha256: fileSha256,
    total_pages: totalPages,
  });
}
