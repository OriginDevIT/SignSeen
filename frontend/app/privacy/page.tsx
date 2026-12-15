import LegalDoc from "../../components/LegalDoc";
import SupportEmail from "../../components/SupportEmail";

export const metadata = { title: "Privacy Policy - SignSeen" };

/**
 * DRAFT - prepared in-house for attorney review before public launch.
 * Every statement here is written to match what the code actually
 * does; if the implementation changes, this page must change with it.
 */
export default function PrivacyPage() {
  return (
    <LegalDoc title="Privacy Policy" updated="December 11, 2026">
      <p>
        This policy describes what Origin Development &amp; IT (“ODIT”,
        “we”) collects when you use the hosted SignSeen service at
        getsignseen.com, how it is used, and the choices you have. It
        applies to senders and to signers. If you self-host the
        open-source software, you are your own operator and this policy
        does not apply to your instance.
      </p>

      <h2>1. What we collect</h2>
      <ul>
        <li>
          <strong>Account information:</strong> your email address and a
          hashed password, and an optional name you can add or change
          on your profile page. You can also create an account with
          Google sign-in, in which case Google provides your verified
          email address and, for a new account, your name. Free-tier
          senders who never create an account give us only an email
          address per document. Premium accounts may also store custom
          branding: a brand name, a brand color, and a logo image.
        </li>
        <li>
          <strong>Single sign-on:</strong> where an organization’s
          identity provider is configured for single sign-on via OpenID
          Connect, the provider confirms your identity to us and provides
          your email address and a subject identifier for your account
          at that provider. We store the link between your account, the
          provider, and that subject identifier so later sign-ins resolve
          to the same account. Provider client secrets are stored
          encrypted.
        </li>
        <li>
          <strong>Two-step authentication:</strong> if you enable it, we
          store an encrypted authenticator (TOTP) secret and hashed
          recovery codes. The plaintext secret and recovery codes are
          shown once, at setup.
        </li>
        <li>
          <strong>Documents:</strong> the files you upload (or that we
          fetch from a web address you provide), the original filename
          and source address where applicable, the fields you place on
          them, the signer list on a draft, and the signed PDFs and
          audit records the service generates.
        </li>
        <li>
          <strong>Signer information:</strong> the signer’s name and
          email address (provided by the sender or by the signer),
          the drawn signature image, and - only when a document requests
          it and the signer consents - a witness photo taken at signing.
          The signed PDF’s certificate record includes each signer’s
          name, email address, signature, witness photo where one was
          provided, and signing timestamps, and is delivered with the
          signed PDF to the parties.
        </li>
        <li>
          <strong>Signing evidence:</strong> for each signing session the
          service records timestamps, the document’s identifier, the
          signer’s IP address and browser/device information, and a
          hash-chained log of events (session created, document viewed,
          fields completed, signature submitted, signer declined,
          document sealed). The witness photo’s embedded timestamp is
          compared against the server clock as an anti-spoofing signal
          and the result is recorded. Signing deadlines and automatic
          reminder sends are also recorded, including which signer was
          reminded, for which milestone, and when.
        </li>
        <li>
          <strong>API keys, webhooks, and MCP:</strong> account holders
          may create API keys for the public API and the MCP server. We
          store each key’s name, a short prefix, a hash of the key (the
          raw key is shown once and never stored), and when it was last
          used. If you configure webhook endpoints, we store the
          endpoint address, the events it subscribes to, an encrypted
          signing secret, and delivery records including the event
          payload, delivery status, attempt count, and errors. The MCP
          server uses the same API key and creates no separate store of
          your data.
        </li>
        <li>
          <strong>Verification checks:</strong> on the public verify
          page, the on-device check reads and hashes the file on the
          checker’s own device; only document identifiers and hashes
          are sent to us, and the file itself never leaves the device.
          The upload check sends the file to us to be checked; uploaded
          files are checked and not stored.
        </li>
        <li>
          <strong>Payment information:</strong> subscriptions are
          processed by Stripe. Your card details go directly to Stripe;
          we never see or store full card numbers. We keep your Stripe
          customer/subscription identifiers and billing status.
        </li>
        <li>
          <strong>Support conversations:</strong> if you use the support
          chat, the conversation is handled in our support system
          (GoHighLevel) so we can respond and keep a record of the
          exchange.
        </li>
      </ul>

      <h2>2. How we use it</h2>
      <ul>
        <li>To operate the service: deliver signing links, run the signing ceremony (including an embedded ceremony a sender places in another site), assemble signed PDFs, and deliver copies to senders and signers.</li>
        <li>To maintain the audit record that makes a signed document verifiable.</li>
        <li>To send transactional email: signing invitations, deadline reminders, completion copies, signing alerts (premium, opt-out available), password resets, terms-change notices, and billing notices.</li>
        <li>To operate the public API, webhooks, and MCP server at an account holder’s direction, including delivering signed event notifications to the endpoints the account holder configured.</li>
        <li>To authenticate you, including through Google sign-in, a configured single sign-on provider, and two-step authentication where enabled.</li>
        <li>To bill premium subscriptions and apply the account lifecycle described in the Terms.</li>
        <li>To secure the service: detect fraud, forged signatures, and abuse, and to enforce rate and tier limits.</li>
        <li>To answer support requests.</li>
      </ul>
      <p>
        <strong>Witness photos are used for one purpose only:</strong>
        they are part of the signing record for that document. We never
        use signer photos or documents for advertising, profiling, or
        training artificial-intelligence models, and we do not sell
        personal information.
      </p>
      <p>
        <strong>Witness photo processing:</strong> no facial
        recognition, face detection, liveness check, face matching, or
        biometric extraction is performed on a witness photo, and no
        biometric template or identifier is created from it. The only
        checks are on the image file itself: if the photo carries an
        embedded (EXIF) capture timestamp, that timestamp is compared
        with the server signing time and the result is recorded in the
        audit record as an anti-spoofing signal; a missing or
        mismatched timestamp lowers the recorded assurance and never
        blocks signing. Photos taken with the in-app camera may carry
        no embedded timestamp at all. Before storage, a readable
        photo is re-encoded with any embedded orientation flag
        applied, so it is not stored sideways, and embedded metadata
        - including any GPS location - is stripped from the stored
        copy; the timestamp comparison result is kept in the audit
        record instead.
      </p>

      <h2>3. Who we share it with</h2>
      <ul>
        <li>
          <strong>The parties to a signing:</strong> the signed PDF and
          its audit record are delivered to the sender and (where an
          email was provided) the signer. Document tracking details -
          the title, status, dates, sender email address, and signer
          names, email addresses, and signing times - are shown only
          to the sender account holder or a sender holding the
          document’s draft token. A bare tracking link shows none of
          those details, and signer sealed-copy emails do not carry a
          tracking link. A signer presenting their own signing-session
          credential, or a verified account that signed, can retrieve
          the document files without tracking details. A signing link
          itself is only ever shown to the signer it belongs to; a
          sender does not see a counterparty’s signing link.
        </li>
        <li>
          <strong>Embedded signing:</strong> where a sender embeds a
          signing ceremony in another website or application, that host
          presents the one signer’s ceremony. The embedded session
          exposes that signer’s session only, not other signers or their
          links.
        </li>
        <li>
          <strong>Webhook endpoints:</strong> event notifications are
          delivered to the endpoints an account holder configured. The
          payload describes the document and its signers (names, email
          addresses, and signing status). Account holders are
          responsible for the endpoints they configure.
        </li>
        <li>
          <strong>Service providers:</strong> cloud hosting (Google Cloud
          Platform), email delivery, payment processing (Stripe),
          Google sign-in, a configured single sign-on identity provider,
          and support tooling (GoHighLevel) process data on our behalf
          under their own security and privacy terms.
        </li>
        <li>
          <strong>Legal obligations:</strong> we may disclose information
          if required by law, court order, or to protect the rights,
          property, or safety of ODIT, our users, or the public.
        </li>
      </ul>

      <h2>4. How we protect it</h2>
      <p>
        Data is encrypted in transit (TLS). Stored data sits on hosting
        infrastructure with encryption at rest provided by that
        infrastructure; this is not application-level encryption, and
        SignSeen is not end-to-end encrypted. That means the operator
        of the hosted service is technically able to access stored
        documents and witness photos. Access to production systems is
        restricted to the operator, and that access is used only to
        operate, secure, and support the service. Documents are never
        sold or reviewed for any other purpose. If you need sole
        control over stored documents and witness photos, self-hosting
        the open-source software makes you your own operator, as noted
        above. Audit events are hash-chained so tampering with the
        record is detectable. Passwords are stored only as salted
        hashes, API keys only as hashes, and signing links use
        unguessable tokens. Two-step authenticator secrets, single
        sign-on client secrets, and webhook signing secrets are stored
        encrypted, and recovery codes are stored hashed. No system is
        perfectly secure, and we do not promise absolute security -
        but the protections above are implemented in the service
        itself, not just promised here.
      </p>
      <p>
        <strong>Regulated and highly sensitive data:</strong> the hosted
        service must not be used for protected health information (PHI)
        subject to the U.S. Health Insurance Portability and
        Accountability Act (HIPAA) unless a business associate
        agreement (BAA) covering that use is in place. Business
        associate agreements are not offered by default, and no BAA
        arises from using the service; unless a separate written
        agreement provides otherwise, do not submit PHI through the
        hosted service. Senders must also take the same care with other
        highly sensitive data, such as full payment-card numbers,
        financial account credentials, passwords, and government-issued
        identification numbers, and with any other data subject to
        heightened legal protection: submit it only where the sender has
        confirmed that the service is appropriate for it, has a lawful
        basis to share it, and includes only the data needed for the
        signing. The sender is responsible for deciding what a document
        contains and whether submitting it is lawful; as operator, we
        protect the data we hold as described in this section and may
        remove documents submitted in violation of the Terms.
      </p>
      <p>
        <strong>Breach notification:</strong> if we confirm a security
        incident involving unauthorized access to, or unauthorized
        disclosure of, personal information or documents held by the
        hosted service, we will investigate and take reasonable steps
        to contain it, and we will notify the affected account holders -
        and, where the affected sender has no account, that sender
        where we hold a contact address for them - without undue delay
        after confirmation. Notice will be sent to the email address on
        the account, or posted on the service where email notice is not
        available, and will describe, as known at the time, the nature
        of the incident, the categories of information affected, the
        measures taken or planned, and how to contact us at
        {" "}
        <SupportEmail />. We will also make any notifications to
        regulators that the law requires of us as operator. Senders
        must keep their contact email address current, tell us promptly
        if they suspect their account, API keys, or documents have been
        compromised, and assess and meet any notification duties they
        owe to their signers, to affected individuals, or to regulators
        for their documents; we will provide reasonable cooperation for
        that assessment. Nothing in this policy delays a notification
        that the law requires sooner.
      </p>

      <h2>5. How long we keep it</h2>
      <ul>
        <li>
          <strong>Free tier:</strong> pending documents are marked
          expired and no longer signable when their 30-day window
          lapses. They are not deleted - they stay in your account
          until you delete them or the billing-lifecycle removal
          applies. A pending document counts against your
          one-document limit and your storage limit.
        </li>
        <li>
          <strong>Drafts:</strong> drafts are limited to 3 on the free
          tier and 10 on Premium, and a draft is deleted 30 days
          after it is created.
        </li>
        <li>
          <strong>Accounts in good standing:</strong> documents and audit
          records are kept while the account is active, subject to the
          storage limits of the plan.
        </li>
        <li>
          <strong>Billing lifecycle:</strong> if an account’s premium is
          suspended (failed payment), documents are kept during the
          180-day suspension window; after the account expires, stored
          documents are permanently removed 180 days later.
        </li>
        <li>
          <strong>Witness photos:</strong> a witness photo is retained
          as part of the signing record for its document, for as long
          as that document and its audit record are kept - while the
          sender account is active, and through the billing-lifecycle
          windows above. When the document is deleted, purged under
          the billing lifecycle, or removed with the sender account,
          the stored photo is deleted with it. The photo is also
          stamped into the signed PDF, and copies of that PDF already
          delivered to the sender, the signer, or anyone they shared
          it with are outside our control: deleting the record here
          cannot recall or erase those counterparty copies. Backups
          may retain a copy briefly after deletion, as described
          below.
        </li>
        <li>
          <strong>Verification uploads:</strong> files sent to the
          upload check are checked and not stored. The on-device check
          sends only identifiers and hashes, never the file.
        </li>
        <li>
          <strong>Account deletion:</strong> closing an account cancels
          any recorded subscription first, then deletes the account and
          the documents and files it owns, together with its API keys,
          webhook endpoints and delivery records, recovery codes, and
          single sign-on links. Documents owned by other accounts -
          including documents the closing account only signed - are not
          deleted, so a counterparty’s signing record survives.
        </li>
        <li>
          <strong>Backups and logs:</strong> routine backups and security
          logs rotate on a short cycle and may retain copies briefly
          after deletion from the live service.
        </li>
      </ul>

      <h2>6. Your choices and rights</h2>
      <ul>
        <li>You can view, download, and delete your documents from your dashboard at any time.</li>
        <li>You can opt out of signing alerts (premium) in your account settings, and a sender can turn deadline reminders off for a document. Transactional emails about your own documents cannot be opted out of while you use the service.</li>
        <li>You can revoke or rotate API keys, disable webhook endpoints, and turn two-step authentication off from your account settings.</li>
        <li>
          You may request access to, correction of, or deletion of your
          personal information by contacting us. Signers who never made
          an account can make the same requests through the sender or by
          contacting us directly; we may need enough information to
          locate the signing record.
        </li>
        <li>
          You can close and delete your account at any time, with the
          effect described in Section 5. Some audit information may be
          retained where the law requires it or where a counterparty to
          a completed signing has a legitimate need for the record -
          in particular, a document owned by another account is not
          deleted when your account closes.
        </li>
      </ul>
      <p>
        <strong>Our role.</strong> For documents and signer information
        a sender submits, the sender decides why the information is
        processed and we act as their processor (service provider),
        handling it only to operate the service as described in this
        policy. For account, billing, and service-operation data, we
        act as the controller (business) deciding how that data is
        used. Business customers who need a data processing agreement
        can request one by contacting us at the address in Section 9.
      </p>
      <p>
        <strong>Where data is stored.</strong> The hosted service
        stores its data in the United States. If you use the service
        from outside the United States, your information is transferred
        to and processed in the United States, where privacy laws may
        differ from those where you live. Service providers listed in
        Section 3 may also process data in the United States.
      </p>
      <p>
        <strong>Jurisdiction-specific rights.</strong> Depending on
        where you live - for example California and other U.S. states
        with comprehensive privacy laws, the European Economic Area,
        or the United Kingdom - you may have rights to know what
        personal information we hold about you, access or receive a
        copy of it, correct it, delete it, restrict or object to its
        processing, and not be discriminated against for exercising
        these rights. We do not sell personal information and do not
        share it for cross-context behavioral advertising, so there is
        no sale or sharing to opt out of. To exercise a right, contact
        us at the address in Section 9; we may need to verify your
        identity or locate your signing record first, and we will
        respond within the time the applicable law requires. Where the
        law allows an authorized agent to act for you, we may require
        proof of that authorization. If we decline a request, you may
        appeal by replying to our decision, and you may also complain
        to your local data protection or consumer protection authority.
        Some records - in particular a completed signing record held
        for a counterparty - may be retained where the law or the
        counterparty's legitimate need for the record requires it, as
        described above.
      </p>

      <h2>7. Cookies</h2>
      <p>
        The service uses only the storage needed to keep you signed in
        and to run the signing ceremony (a session/token stored in your
        browser). We do not use advertising or cross-site tracking
        cookies. The support chat, if you open it, is provided by
        GoHighLevel and may set its own cookies as described in their
        policies.
      </p>

      <h2>8. Children</h2>
      <p>
        SignSeen is not intended for anyone under 18, and we do not
        knowingly collect information from children. Contact us if you
        believe a minor’s information was submitted, and we will remove
        it.
      </p>

      <h2>9. Changes and contact</h2>
      <p>
        We will post changes to this policy here with a new “last
        updated” date and, for material changes, notify account holders
        by email. Questions or requests: Origin Development &amp; IT -
        {" "}
        <SupportEmail />.
      </p>
    </LegalDoc>
  );
}
