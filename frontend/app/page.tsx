import { ceremonyTagline } from "../lib/ceremony";
import HomeHeader from "../components/HomeHeader";

/**
 * Marketing landing page for getsignseen.com (issue #40).
 * Explainer content condenses scope-doc §8 (simple e-signature vs PKI)
 * and §9 (device identity) - the same sources the support bot trains on.
 */

const wrap: React.CSSProperties = {
  maxWidth: "62rem",
  margin: "0 auto",
  padding: "0 1.25rem",
};
const section: React.CSSProperties = { padding: "3rem 0 0.5rem" };
const h2: React.CSSProperties = { fontSize: "1.6rem", margin: "0 0 0.75rem" };
const lead: React.CSSProperties = {
  fontSize: "1.05rem",
  lineHeight: 1.65,
  opacity: 0.85,
  margin: "0 0 1rem",
};
const cta: React.CSSProperties = {
  display: "inline-block",
  padding: "0.8rem 1.6rem",
  fontSize: "1.05rem",
  fontWeight: 600,
  color: "#fff",
  background: "#111827",
  borderRadius: 10,
  textDecoration: "none",
};
const ctaGhost: React.CSSProperties = {
  ...cta,
  color: "#111827",
  background: "#fff",
  border: "1px solid #d1d5db",
};
const card: React.CSSProperties = {
  border: "1px solid #e5e7eb",
  borderRadius: 12,
  padding: "1.25rem",
  flex: "1 1 16rem",
};
const cardTitle: React.CSSProperties = {
  fontWeight: 700,
  fontSize: "1.05rem",
  margin: "0 0 0.4rem",
};
const cardText: React.CSSProperties = {
  margin: 0,
  lineHeight: 1.6,
  opacity: 0.8,
  fontSize: "0.97rem",
};
const row: React.CSSProperties = {
  display: "flex",
  gap: "1rem",
  flexWrap: "wrap",
  marginTop: "1rem",
};

function Faq({ q, children }: { q: string; children: React.ReactNode }) {
  return (
    <div style={{ marginTop: "1.25rem" }}>
      <p style={{ fontWeight: 650, margin: "0 0 0.25rem" }}>{q}</p>
      <p style={{ margin: 0, lineHeight: 1.65, opacity: 0.85 }}>{children}</p>
    </div>
  );
}

export default function Home() {
  return (
    <main style={{ color: "#111827", paddingBottom: "3rem" }}>
      <div style={wrap}>
        <HomeHeader />
      </div>
      {/* Hero */}
      <div
        style={{
          ...wrap,
          textAlign: "center",
          paddingTop: "4rem",
          paddingBottom: "1rem",
        }}
      >
        <h1 style={{ fontSize: "3.2rem", margin: "0 0 0.5rem" }}>SignSeen</h1>
        <p style={{ fontSize: "1.35rem", opacity: 0.8, margin: "0 0 1rem" }}>
          {ceremonyTagline()}
        </p>
        <p
          style={{
            maxWidth: "38rem",
            margin: "0 auto",
            lineHeight: 1.65,
            opacity: 0.7,
            fontSize: "1.05rem",
          }}
        >
          Open-source electronic signature with a photographic witness.
          Send a document, your signer scans a QR code and signs on their
          phone in moments - and every signature carries a
          tamper-evident audit trail. Anyone can check a sealed document
          afterwards on our public verify page, free, with no account.
          No accounts for signers, no per-envelope fees, no certificates
          to install.
        </p>
        <p
          style={{
            maxWidth: "38rem",
            margin: "1rem auto 0",
            lineHeight: 1.65,
            fontSize: "1.05rem",
            fontWeight: 600,
          }}
        >
          Free to send your first document. Premium is $5/month or
          $50/year.
        </p>
        <p
          style={{
            maxWidth: "38rem",
            margin: "0.5rem auto 0",
            lineHeight: 1.65,
            opacity: 0.7,
            fontSize: "0.95rem",
          }}
        >
          Signatures can be legally binding under the ESIGN Act and
          UETA when both parties consent to sign electronically and
          the document is in a category the law permits for
          electronic signing.
        </p>
        <div
          style={{
            display: "flex",
            gap: "0.75rem",
            justifyContent: "center",
            flexWrap: "wrap",
            marginTop: "1.75rem",
          }}
        >
          <a href="/send" style={cta}>
            Send a document for signature
          </a>
          <a href="/verify" style={ctaGhost}>
            Validate a signed document
          </a>
          <a href="/signup" style={ctaGhost}>
            Create a free account
          </a>
        </div>
      </div>

      {/* How it works */}
      <div style={{ ...wrap, ...section }}>
        <h2 style={h2}>How it works</h2>
        <div style={row}>
          <div style={card}>
            <p style={cardTitle}>1 · Signed</p>
            <p style={cardText}>
              The signer opens your link or QR code and draws their
              signature right on their phone - no app, no account, no
              setup. Signature, initials, checkbox, text, and date fields
              are placed where you put them.
            </p>
          </div>
          <div style={card}>
            <p style={cardTitle}>2 · Seen</p>
            <p style={cardText}>
              When you ask for it, and the signer gives separate
              explicit consent, the signer snaps a quick photo with the
              front camera at the moment of signing. A picture of a real
              person, present at signing, kept with the signing record.
            </p>
          </div>
          <div style={card}>
            <p style={cardTitle}>3 · Sealed</p>
            <p style={cardText}>
              The signed PDF is sealed with a completion certificate and
              a hash-chained audit record: document hash, server
              timestamp, device session evidence, and the photo check.
              Change one byte afterwards and the record shows it.
            </p>
          </div>
        </div>
      </div>

      {/* Simple vs PKI (§8) */}
      <div style={{ ...wrap, ...section }}>
        <h2 style={h2}>Simple signatures, serious evidence</h2>
        <p style={lead}>
          SignSeen uses <strong>simple electronic signatures</strong>.
          Under the U.S. ESIGN Act and state UETA laws, a simple
          electronic signature can be legally effective for many
          documents (contracts, NDAs, HR forms, waivers, consent
          forms), when both sides consent to sign electronically, the
          document category is one the law permits for electronic
          signing, and the record is kept. Some categories are
          excluded by law; see the Questions section below.
        </p>
        <p style={lead}>
          PKI “digital signatures” take a different route: certificates
          and private keys that mathematically seal a file. The math is
          strong, but it proves a <em>key</em> was present, not a{" "}
          <em>person</em> - a stolen, unlocked phone signs just fine -
          and asking a casual signer to obtain and manage a certificate
          is a non-starter.
        </p>
        <p style={lead}>
          The ceremony adds evidence on attribution - “was it really
          them?” - through document hashing, server-side timestamps,
          device session evidence, explicit consent recorded in the
          audit trail, and an optional photo of the signer taken with
          separate explicit consent. That evidence can help answer a
          dispute; it does not decide one.
        </p>
      </div>

      {/* Device evidence (§9) */}
      <div style={{ ...wrap, ...section }}>
        <h2 style={h2}>Honest about device evidence</h2>
        <p style={lead}>
          For each signing we record the session evidence a browser can
          honestly provide: device type, browser and user agent
          information, IP address, and the server timestamp, as
          described in the Privacy Policy. It corroborates that a
          signature came through a specific session at a specific time
          - it is not a hardware ID, and we don’t pretend otherwise. A
          hardware-backed WebAuthn mode is designed into the audit
          schema for the future. We do not use advertising or
          cross-site tracking cookies. Document status tracking is
          for the sender or account owner of that document, not a
          public tracking page.
        </p>
      </div>

      {/* Pricing */}
      <div style={{ ...wrap, ...section }}>
        <h2 style={h2}>Pricing</h2>
        <div style={row}>
          <div style={card}>
            <p style={cardTitle}>Free - $0</p>
            <p style={cardText}>
              No monthly limit - 1 document pending at a time · one
              signer plus the sender per document (parallel only; the
              sender may sign as the second signer, and there is no
              second outside signer on the free tier) · 100 MB storage ·
              documents pending up to 30 days · attribution mark on
              signed PDFs. No account needed to send a document.
            </p>
          </div>
          <div style={card}>
            <p style={cardTitle}>Premium - $5/mo or $50/yr</p>
            <p style={cardText}>
              Document library with 5 GB storage · multi-signer
              workflows · sender-only status tracking for your own
              documents and signing alerts · custom
              branding · no attribution mark. Pause or cancel any time;
              if a payment fails your documents are kept through a long
              grace window, never deleted on the spot.
            </p>
          </div>
          <div style={card}>
            <p style={cardTitle}>Self-hosted - free forever</p>
            <p style={cardText}>
              SignSeen is GPL-3.0 open source. Run the whole stack
              yourself with Docker - same code as the hosted service, your
              infrastructure, your data. See the self-hosting guide in the
              repository.
            </p>
          </div>
        </div>
      </div>

      {/* FAQ */}
      <div style={{ ...wrap, ...section }}>
        <h2 style={h2}>Questions</h2>
        <Faq q="Is a SignSeen signature legally binding?">
          A simple electronic signature can be legally effective for
          many documents under the ESIGN Act and UETA, when both
          parties consent to sign electronically and the document
          category is one the law permits for electronic signing.
          SignSeen requires explicit consent to sign electronically
          before signing, records that consent in the audit trail,
          and keeps the audit record. Some documents are excluded by
          law (wills and certain family-law, court, and real-estate
          documents, for example) - when in doubt, ask your own
          counsel. SignSeen isn’t a law firm and can’t advise you on a
          specific document.
        </Faq>
        <Faq q="Do signers need an account or an app?">
          No. The signer opens a link or scans a QR code, signs in the
          browser, and is done. Accounts exist for senders who want a
          document library.
        </Faq>
        <Faq q="What happens to the witness photo?">
          A photo is taken only with the signer’s separate explicit
          consent, which is recorded in the audit trail. It becomes
          part of that document’s signing record - nothing else.
          Photos are never used for advertising, profiling, or
          training models, and they are deleted on the same schedule
          as the document itself. The sender chooses whether a
          document asks for a photo at all.
        </Faq>
        <Faq q="How long do you keep my documents?">
          On the free tier, pending documents are marked expired and no
          longer signable after 30 days - they are not deleted, and a
          pending document counts against your one-document limit and
          your storage until you delete it or send it. Drafts are
          deleted after 30 days (3 drafts on the free tier, 10 on
          Premium). Premium documents are kept while the account is in
          good standing; if an account’s payment fails, documents
          survive a 180-day suspension window and a further 180 days
          after expiry before they are removed. You can download or
          delete your documents at any time.
        </Faq>
        <Faq q="Can I verify a signed document later?">
          Yes. Every sealed PDF carries its completion certificate, and
          the audit record is hash-chained against the document’s hash,
          so alterations after sealing are detectable.
        </Faq>
        <Faq q="Who runs the hosted service?">
          SignSeen is built and operated by Origin Development &amp; IT.
          The hosted service runs with no human handling your documents -
          support is an AI assistant backed by email follow-up.
        </Faq>
      </div>

      {/* Footer */}
      <div
        style={{
          ...wrap,
          marginTop: "4rem",
          paddingTop: "1.5rem",
          borderTop: "1px solid #e5e7eb",
          fontSize: "0.9rem",
          opacity: 0.75,
          display: "flex",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: "0.75rem",
        }}
      >
        <span>
          SignSeen - open source under GPL-3.0 · Operated by Origin
          Development &amp; IT
        </span>
        <span>
          <a href="/support">Support</a> · <a href="/terms">Terms</a> ·{" "}
          <a href="/privacy">Privacy</a> ·{" "}
          <a href="https://github.com/OriginDevIT/SignSeen">GitHub</a>
        </span>
      </div>
    </main>
  );
}
