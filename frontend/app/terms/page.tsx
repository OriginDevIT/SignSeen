import LegalDoc from "../../components/LegalDoc";
import SupportEmail from "../../components/SupportEmail";

export const metadata = { title: "Terms of Service - SignSeen" };

/**
 * DRAFT - prepared in-house for attorney review before public launch.
 * Drafting direction: liability capped at the amounts paid for the
 * service in the last 12 months, with exceptions for fraud, willful
 * misconduct, and liability that cannot be limited by law, and
 * honest commitments on data protection as implemented in the code.
 */
export default function TermsPage() {
  return (
    <LegalDoc title="Terms of Service" updated="December 11, 2026">
      <p>
        These Terms of Service (the “Terms”) govern your use of SignSeen,
        an electronic signature service operated by Origin Development
        &amp; IT (“ODIT”, “we”, “us”). SignSeen is available as a hosted
        service at getsignseen.com and as open-source software under the
        GNU General Public License v3.0. These Terms apply to the
        hosted service. By using the hosted service, creating an account,
        sending a document, or signing a document through it, you agree
        to these Terms.
      </p>

      <h2>In short</h2>
      <p>
        SignSeen is an electronic signature service: you send a document,
        your signer signs it on their device (with an optional
        photographic witness), and we assemble a signed PDF with a
        tamper-evident audit record. Anyone can check a sealed document
        on the public verify page, including a check that runs on their
        own device without uploading the file. The free tier covers one
        document pending signature at a time with up to two signers,
        counting you as the sender; Premium ($5/month or $50/year)
        adds storage, up to 20 signers, and the other features listed
        in Section 4. Account holders also get a public API with API
        keys, signed webhooks, embedded signing, and an MCP server for
        AI assistants, all subject to the limits of their plan. These
        Terms are governed by the laws of the State of Illinois.
      </p>

      <nav aria-label="Contents">
        <ul>
          <li><a href="#section-1">1. What SignSeen is - and is not</a></li>
          <li><a href="#section-2">2. Accounts and eligibility</a></li>
          <li><a href="#section-3">3. Acceptable use</a></li>
          <li><a href="#section-4">4. Plans, billing, and the account lifecycle</a></li>
          <li><a href="#section-5">5. Your documents and content</a></li>
          <li><a href="#section-6">6. Disclaimers</a></li>
          <li><a href="#section-7">7. Limitation of liability and release</a></li>
          <li><a href="#section-8">8. Indemnification</a></li>
          <li><a href="#section-9">9. Termination</a></li>
          <li><a href="#section-10">10. General</a></li>
          <li><a href="#section-11">11. Contact</a></li>
        </ul>
      </nav>

      <h2 id="section-1">1. What SignSeen is - and is not</h2>
      <p>
        SignSeen provides “simple” electronic signatures: a signer draws
        their signature on a device, optionally provides a photographic
        witness image, and the service assembles a signed PDF with a
        tamper-evident audit record (timestamps, device information, and
        a hash-chained event log). A signer may also decline to sign,
        which is recorded in the audit record. SignSeen is designed to
        support signatures under laws such as the U.S. ESIGN Act and
        UETA. It does not provide qualified or advanced electronic
        signatures under eIDAS, and it does not embed a PAdES signature.
      </p>
      <p>
        A sealed document can be checked on the public verify page in
        two ways: an on-device check, where the file is read and hashed
        on the checker’s own device and only identifiers and hashes are
        sent to us, and an upload check, where the file is uploaded,
        checked, and not stored. Verification reports whether the file
        matches the audit record; it does not decide whether a signature
        is legally valid.
      </p>
      <p>
        Signing can also be embedded: a sender can place one signer’s
        signing ceremony inside another website or application. The
        embedded ceremony covers that signer’s session only. The same
        signing record, audit trail, and these Terms apply whether a
        document is sent from the website, through the public API, or
        through the MCP server.
      </p>
      <p>
        SignSeen is not a law firm and provides no legal advice. Whether
        an electronic signature is valid or enforceable for your
        document, transaction, or jurisdiction is your responsibility to
        determine, with your own counsel if needed. Some categories of
        documents are excluded from ESIGN/UETA or require specific formalities
        (for example wills and certain family-law, court, and real-estate
        documents). Do not use SignSeen for a document unless you have
        confirmed an electronic signature is appropriate for it.
      </p>

      <h2 id="section-2">2. Accounts and eligibility</h2>
      <ul>
        <li>You must be at least 18 years old and able to form a binding contract.</li>
        <li>Senders may use the free tier with an email address; stored-document features require an account. You are responsible for activity under your account and for keeping your credentials secure.</li>
        <li>You may create an account with an email address and password, with Google sign-in, or - where your organization’s identity provider has been configured by the operator - with single sign-on via OpenID Connect. Where single sign-on is enforced for an email domain, password and Google sign-in for that domain are refused and those accounts must sign in through the configured provider.</li>
        <li>Two-step authentication (an authenticator app plus recovery codes) is available on accounts. If you enable it, you are responsible for keeping your authenticator and recovery codes safe; losing both can lock you out of the account.</li>
        <li>Account holders may create API keys (up to 10 active keys per account) for the public API and the MCP server. An API key acts with your account’s authority, subject to your plan’s limits. You are responsible for keeping keys secret, for all activity under your keys, and for revoking a key promptly if it is exposed. The raw key is shown once, at creation; we store only a hash of it.</li>
        <li>Signers do not need an account. If you send a document, you represent that you have the right to share the document and the signer’s contact details with us for the purpose of the signing, and that the signer has consented to sign electronically and, where the document requests it, to provide a witness photo.</li>
      </ul>

      <h2 id="section-3">3. Acceptable use</h2>
      <p>You agree not to use SignSeen to:</p>
      <ul>
        <li>forge, impersonate, or obtain a signature without the signer’s knowledge and consent;</li>
        <li>send documents you have no right to send, or content that is unlawful, fraudulent, or infringing;</li>
        <li>probe, disrupt, or circumvent the service’s security, rate limits, or tier limits, whether through the website, the public API, the MCP server, or an embedded ceremony;</li>
        <li>share account credentials or API keys, use another account’s keys, or embed a signing session that is not yours to present;</li>
        <li>configure webhook endpoints you do not control, or use webhooks, the API, or the MCP server to harvest data about other users or documents;</li>
        <li>upload malware or attempt to gain unauthorized access to other accounts or documents;</li>
        <li>submit regulated or highly sensitive data in violation of the regulated-data rule below.</li>
      </ul>
      <p>
        We may suspend or terminate accounts and remove documents that
        violate these Terms, without notice where abuse or fraud is
        reasonably suspected.
      </p>
      <p>
        <strong>Regulated and highly sensitive data:</strong> do not
        submit protected health information (PHI) subject to the U.S.
        Health Insurance Portability and Accountability Act (HIPAA)
        through the hosted service unless a business associate
        agreement (BAA) covering that use is in place. Business
        associate agreements are not offered by default, and no BAA
        arises from using the service or from these Terms; unless a
        separate written agreement provides otherwise, the hosted
        service must not be used for PHI. The same care applies to
        other highly sensitive data, such as full payment-card numbers,
        financial account credentials, passwords, and government-issued
        identification numbers, and to any other data subject to
        heightened legal protection: do not submit it unless you have
        confirmed that the service is appropriate for it, that you have
        a lawful basis to share it with us and with your signers, and
        that only the data needed for the signing is included. As the
        sender, you are responsible for deciding what your documents
        contain and whether submitting them is lawful. We may remove
        documents and suspend or terminate accounts that violate this
        rule.
      </p>
      <p>
        <strong>Security incidents and breach notification:</strong> if
        we confirm a security incident involving unauthorized access
        to, or unauthorized disclosure of, personal information or
        documents held by the hosted service, we will investigate and
        take reasonable steps to contain it, and we will notify the
        affected account holders - and, where the affected sender has
        no account, that sender where we hold a contact address for
        them - without undue delay after confirmation. Notice will be
        sent to the email address on the account, or posted on the
        service where email notice is not available, and will describe,
        as known at the time, the nature of the incident, the categories
        of information affected, the measures taken or planned, and how
        to contact us. We will also make any notifications to regulators
        that the law requires of us as operator of the hosted service.
        As the sender, you must keep your contact email address current,
        tell us promptly if you suspect your account, API keys, or
        documents have been compromised, and assess and meet any
        notification duties you owe to your signers, to affected
        individuals, or to regulators for your documents; we will
        provide reasonable cooperation for that assessment. Nothing in
        this section delays a notification that the law requires sooner.
      </p>

      <h2 id="section-4">4. Plans, billing, and the account lifecycle</h2>
      <ul>
        <li>
          <strong>Free tier:</strong> one document pending signature at a
          time, one signer plus the sender (two signers in total,
          parallel only), a 100 MB total storage limit, a 30-day window
          for pending documents (pending documents are marked expired
          and no longer signable when the window lapses - they are not
          deleted), and an attribution mark on signed PDFs.
        </li>
        <li>
          <strong>Deadlines and reminders:</strong> a sender may set a
          signing deadline for a document, up to the end of its pending
          window; when the deadline passes, the document is no longer
          signable. Unless the sender turns them off for that document,
          signers who have not signed receive automatic reminder emails
          7 days, 3 days, and 1 day before the deadline.
        </li>
        <li>
          <strong>Drafts:</strong> a document you start but do not send
          is a draft. Drafts are limited to 3 on the free tier and 10
          on Premium, and a draft is deleted 30 days after it is
          created. A pending document counts against your account
          limits - the one-pending-document limit on the free tier
          and the storage limit of your plan.
        </li>
        <li>
          <strong>Premium:</strong> $5/month or $50/year, billed through
          Stripe. Premium adds document storage (5 GB), up to 20 signers
          per document with sequential signing (signers sign in order,
          with the sender last) or parallel signing, the option to require a
          witness photo, status tracking and expiry alerts, a higher
          draft limit (10 drafts instead of 3 on the free tier), custom
          branding, and removes the attribution mark. Prices may change
          with at least 30 days’ notice to account holders.
        </li>
        <li>
          <strong>Developer features:</strong> the public API, signed
          webhooks, embedded signing, and the MCP server are available
          to account holders. Documents created or sent through them
          count against the limits of your plan, and the signer, storage,
          and draft limits of your plan apply however a document is
          created. Webhook deliveries go to endpoints you configure;
          you are responsible for those endpoints and for verifying
          delivery signatures before acting on an event.
        </li>
        <li>
          <strong>Renewal and management:</strong> subscriptions renew
          automatically until cancelled. You can manage or cancel your
          subscription at any time through the Stripe billing portal,
          and pause it from your account page. Pausing turns premium
          features off while keeping your documents.
        </li>
        <li>
          <strong>Failed payments:</strong> if a payment fails, premium
          features are suspended while your documents are kept. If the
          account remains suspended for 180 days, the premium account
          expires and the subscription is cancelled. 180 days after
          expiry, any documents still stored are permanently removed.
        </li>
        <li>
          Except where required by law, payments are non-refundable;
          cancelling stops future renewals and premium continues to the
          end of the paid period.
        </li>
      </ul>

      <h2 id="section-5">5. Your documents and content</h2>
      <p>
        You keep all rights to the documents, signatures, photos, and
        other content you or your signers submit (“Your Content”). You
        grant us a limited license to host, process, copy, and transmit
        Your Content solely to operate the service - for example, to
        assemble signed PDFs, deliver copies to you and your signers,
        maintain the audit record, present an embedded signing ceremony
        where you direct, and send webhook event notifications to
        endpoints you configure. We claim no ownership of Your
        Content and do not use it for advertising or for training models.
      </p>
      <p>
        The signed PDF includes a certificate record of the signing,
        which may include each signer’s name, email address, signature,
        witness photo where one was provided, and signing timestamps.
        Anyone a signed PDF is shared with can see that record.
        Document tracking details are available only to the sender
        account holder or a sender holding the document’s draft
        token; a bare tracking link does not show the document title,
        status, dates, or signer details, as described in the
        Privacy Policy. You are responsible for who you share
        documents and signed PDFs with, and for keeping account and
        draft-token access secure.
      </p>

      <h2 id="section-6">6. Disclaimers</h2>
      <p>
        THE SERVICE IS PROVIDED “AS IS” AND “AS AVAILABLE”, WITHOUT
        WARRANTIES OF ANY KIND, EXPRESS, IMPLIED, OR STATUTORY, INCLUDING
        ANY IMPLIED WARRANTIES OF MERCHANTABILITY, FITNESS FOR A
        PARTICULAR PURPOSE, TITLE, AND NON-INFRINGEMENT, TO THE MAXIMUM
        EXTENT PERMITTED BY LAW. We do not warrant that any signature
        obtained through the service will be held valid or enforceable,
        that the service will be uninterrupted or error-free, that
        webhook deliveries will arrive, that an embedded ceremony will
        work inside any particular host page, that a third-party
        identity provider will be available, or that stored documents
        will be available for any particular period beyond the retention
        described in these Terms and the Privacy Policy. You are
        responsible for keeping your own copies of your documents.
      </p>

      <h2 id="section-7">7. Limitation of liability and release</h2>
      <p>
        SignSeen is free, open-source software, and the hosted service
        is provided on the following liability terms.
      </p>
      <p>
        SUBJECT TO THE EXCEPTIONS IN THIS SECTION, TO THE MAXIMUM
        EXTENT PERMITTED BY APPLICABLE LAW, IN NO EVENT WILL ODIT, ITS
        OWNERS, OFFICERS, EMPLOYEES, CONTRACTORS, OR
        AFFILIATES BE LIABLE FOR ANY INDIRECT, INCIDENTAL, SPECIAL,
        CONSEQUENTIAL, EXEMPLARY, OR PUNITIVE DAMAGES, OR FOR ANY LOSS OF
        PROFITS, REVENUE, DATA, DOCUMENTS, GOODWILL, OR BUSINESS
        OPPORTUNITY, ARISING OUT OF OR RELATING TO THE SERVICE OR ANY
        SIGNATURE OR DOCUMENT PROCESSED THROUGH IT, WHETHER BASED IN
        CONTRACT, TORT (INCLUDING NEGLIGENCE), STRICT LIABILITY, OR ANY
        OTHER THEORY, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.
      </p>
      <p>
        TO THE MAXIMUM EXTENT PERMITTED BY APPLICABLE LAW, OUR TOTAL
        AGGREGATE LIABILITY FOR ALL CLAIMS ARISING OUT OF OR RELATING TO
        THE SERVICE WILL NOT EXCEED THE TOTAL AMOUNTS YOU PAID US FOR
        THE SERVICE DURING THE 12 MONTHS IMMEDIATELY BEFORE THE EVENT
        GIVING RISE TO THE CLAIM. IF YOU PAID NOTHING FOR THE SERVICE
        DURING THAT 12-MONTH PERIOD, OUR TOTAL AGGREGATE LIABILITY IS
        ZERO. THE LIMITS AND EXCLUSIONS IN THIS SECTION DO NOT APPLY
        TO LIABILITY FOR FRAUD OR WILLFUL MISCONDUCT, OR TO ANY
        LIABILITY THAT CANNOT BE LIMITED OR EXCLUDED BY LAW.
      </p>
      <p>
        TO THE MAXIMUM EXTENT PERMITTED BY APPLICABLE LAW, BY USING
        THE SERVICE YOU RELEASE ODIT AND THE PERSONS LISTED ABOVE FROM
        LIABILITY, CLAIMS, AND DEMANDS ARISING FROM OR RELATING TO:
        (A) ANY DISPUTE BETWEEN A SENDER AND A SIGNER, OR BETWEEN YOU
        AND A SENDER, A SIGNER, OR ANOTHER THIRD PARTY, ABOUT A
        DOCUMENT OR TRANSACTION PROCESSED THROUGH THE SERVICE; (B) THE
        VALIDITY OR ENFORCEABILITY OF ANY SIGNATURE OBTAINED THROUGH
        THE SERVICE; (C) THE LOSS OR UNAVAILABILITY OF ANY DOCUMENT OR
        OTHER CONTENT; (D) ANY INTERRUPTION, SUSPENSION, OR FAILURE OF
        THE SERVICE; AND (E) RELIANCE ON THE AUDIT RECORD, CERTIFICATE
        RECORD, OR VERIFICATION RESULT FOR A DOCUMENT. THIS RELEASE
        DOES NOT APPLY TO LIABILITY FOR FRAUD OR WILLFUL MISCONDUCT,
        OR TO ANY LIABILITY THAT CANNOT BE RELEASED OR LIMITED BY LAW.
        If a court holds any part of this
        section unenforceable, it will be enforced to the maximum extent
        the court permits, and the remaining parts stay in effect.
      </p>

      <h2 id="section-8">8. Indemnification</h2>
      <p>
        You agree to indemnify and hold harmless ODIT and the persons
        listed in Section 7 from claims, damages, and expenses (including
        reasonable attorneys’ fees) arising from Your Content, your use
        of the service, your documents or transactions, your webhook
        endpoints and embedded ceremonies, or your violation of these
        Terms or of any law or third-party right.
      </p>

      <h2 id="section-9">9. Termination</h2>
      <p>
        You may stop using the service and close your account at any
        time. Closing an account cancels any recorded subscription
        first, then deletes the account together with the documents and
        files it owns, its API keys, webhook endpoints, and sign-in
        links, as described in the Privacy Policy. Documents owned by
        other accounts - including documents you only signed - are not
        deleted when your account closes. We may suspend or terminate
        access as described in Section 3. Sections 5-8 and 10 survive
        termination.
      </p>

      <h2 id="section-10">10. General</h2>
      <ul>
        <li>
          <strong>Governing law:</strong> these Terms are governed by the
          laws of the State of Illinois, USA, without regard to conflict
          of laws rules. Disputes will be resolved in the state or
          federal courts located in Cook County, Illinois, and you consent
          to personal jurisdiction there.
        </li>
        <li>
          <strong>Changes:</strong> we may update these Terms; material
          changes will be posted here with a new “last updated” date and,
          for account holders, announced by email at least 14 days before
          they take effect. Continued use after the effective date means
          acceptance.
        </li>
        <li>
          <strong>Severability and entire agreement:</strong> if any
          provision is unenforceable, the rest remain in effect. These
          Terms and the Privacy Policy are the entire agreement between
          you and ODIT for the hosted service.
        </li>
        <li>
          <strong>Open source:</strong> the SignSeen software is licensed
          under GPL-3.0. If you self-host it, your use of the software is
          governed by that license, not by these Terms.
        </li>
      </ul>

      <h2 id="section-11">11. Contact</h2>
      <p>
        Origin Development &amp; IT - <SupportEmail />.
      </p>
    </LegalDoc>
  );
}
