import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const REPO_DIR = join(__dirname, "..");

/**
 * Published ports in the compose stacks (#364).
 *
 * The base file is the development stack and publishes db 5432,
 * api 8000, and web 3000 on all interfaces. Compose merges `ports`
 * lists by appending, so the production and staging overlays must
 * drop those mappings with the `!reset` tag (Compose v2.24+) -
 * adding a loopback mapping in an overlay would leave the public
 * base mapping in the merged configuration. Direct access to the
 * API port would bypass Caddy/TLS and, with
 * TRUST_PROXY_FORWARDED_FOR=1 in the overlays, let a client forge
 * X-Forwarded-For and choose its own rate-limit bucket; Postgres
 * would be network-reachable behind only its password.
 *
 * No Docker runs in this suite, so the test simulates the Compose
 * merge semantics for `ports` (append, `!reset` clears,
 * `!override` replaces) over the shipped files and asserts the
 * merged result per stack. The development stack and the e2e test
 * overlay keep their published ports: CI drives the app and
 * Mailpit over localhost.
 */

type Ports = string[] | "reset" | { override: string[] };

/** Extract each service's `ports` value from a compose file. */
function servicePorts(file: string): Map<string, Ports> {
  const text = readFileSync(join(REPO_DIR, file), "utf8");
  const result = new Map<string, Ports>();
  let service: string | null = null;
  let collecting: string[] | null = null;
  for (const line of text.split("\n")) {
    const serviceMatch = line.match(/^ {2}([a-z][a-z0-9_-]*):\s*$/);
    if (serviceMatch) {
      service = serviceMatch[1];
      collecting = null;
      continue;
    }
    if (!service) continue;
    const portsMatch = line.match(/^ {4}ports:(.*)$/);
    if (portsMatch) {
      const rest = portsMatch[1].trim();
      if (rest.startsWith("!reset")) {
        result.set(service, "reset");
        collecting = null;
      } else if (rest.startsWith("!override")) {
        const entries: string[] = [];
        result.set(service, { override: entries });
        collecting = entries;
      } else if (rest === "") {
        const entries: string[] = [];
        result.set(service, entries);
        collecting = entries;
      } else {
        throw new Error(`unparsed ports form in ${file}: ${line}`);
      }
      continue;
    }
    if (collecting) {
      const entry = line.match(/^ {6}- "([^"]+)"\s*$/);
      if (entry) {
        collecting.push(entry[1]);
        continue;
      }
      if (/^ {4}\S/.test(line) || /^ {2}\S/.test(line)) collecting = null;
    }
  }
  return result;
}

/** Merge compose files left to right, Compose `ports` semantics. */
function mergedPorts(files: string[]): Map<string, string[]> {
  const merged = new Map<string, string[]>();
  for (const file of files) {
    for (const [service, ports] of servicePorts(file)) {
      if (ports === "reset") {
        merged.set(service, []);
      } else if (Array.isArray(ports)) {
        const existing = merged.get(service) ?? [];
        merged.set(service, [...new Set([...existing, ...ports])]);
      } else {
        merged.set(service, [...ports.override]);
      }
    }
  }
  return merged;
}

describe("compose published ports (#364)", () => {
  it("production publishes only Caddy 80/443", () => {
    const merged = mergedPorts([
      "docker-compose.yml",
      "docker-compose.prod.yml",
    ]);
    expect(merged.get("api")).toEqual([]);
    expect(merged.get("web")).toEqual([]);
    expect(merged.get("db")).toEqual([]);
    expect(merged.get("caddy")).toEqual(["80:80", "443:443"]);
    expect(merged.get("redis") ?? []).toEqual([]);
  });

  it("staging publishes only Caddy 80/443, Mailpit on loopback", () => {
    const merged = mergedPorts([
      "docker-compose.yml",
      "docker-compose.staging.yml",
    ]);
    expect(merged.get("api")).toEqual([]);
    expect(merged.get("web")).toEqual([]);
    expect(merged.get("db")).toEqual([]);
    expect(merged.get("caddy")).toEqual(["80:80", "443:443"]);
    expect(merged.get("mailpit")).toEqual([
      "127.0.0.1:8025:8025",
      "127.0.0.1:1025:1025",
    ]);
  });

  it("development stack keeps its published ports", () => {
    const merged = mergedPorts(["docker-compose.yml"]);
    expect(merged.get("api")).toEqual(["8000:8000"]);
    expect(merged.get("web")).toEqual(["3000:3000"]);
    expect(merged.get("db")).toEqual(["5432:5432"]);
  });

  it("e2e test stack keeps the ports CI drives over localhost", () => {
    const merged = mergedPorts([
      "docker-compose.yml",
      "docker-compose.test.yml",
    ]);
    expect(merged.get("api")).toEqual(["8000:8000"]);
    expect(merged.get("web")).toEqual(["3000:3000"]);
    expect(merged.get("mailpit")).toEqual(["8025:8025", "1025:1025"]);
  });

  it("docs state the minimum Compose version and tunnel access", () => {
    const selfHosting = readFileSync(
      join(REPO_DIR, "docs", "self-hosting.md"),
      "utf8",
    );
    expect(selfHosting).toContain("v2.24 or newer");
    expect(selfHosting).not.toContain(
      "keep the API port unreachable from",
    );
    const staging = readFileSync(
      join(REPO_DIR, "docs", "staging-deploy.md"),
      "utf8",
    );
    expect(staging).toContain("ssh -L 8025:127.0.0.1:8025");
    expect(staging).not.toContain("<staging-server-ip>:8025");
  });
});
