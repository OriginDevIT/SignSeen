# Signing deadlines and automatic reminders

Senders can set a signing deadline on a document, and pending signers
are reminded automatically as it approaches. This page covers how the
deadline behaves, when reminders go out, and how to turn reminders
off for one document.

## The deadline

- **Setting it.** The deadline is a date, set when the document is
  created or while it is still a draft (the send flow's first step,
  or `signing_deadline` on the document create / draft PATCH
  endpoints, and on the public API's document create). A date is
  stored as the end of that day, UTC; a full ISO datetime is also
  accepted.
- **Default.** Without a deadline the document's deadline is the
  signing links' own expiry: 30 days from sending. The sender sees
  that date on the document once it is sent.
- **Validation.** A deadline must be in the future and within 30
  days - the signing links live at most 30 days, so a deadline past
  that window is rejected. A draft whose deadline has passed by the
  time the sender presses Send is not sent; the sender picks a later
  date instead.
- **Enforcement.** The deadline is the hard cutoff, not just a nudge
  date: at send, every signing link expires at the deadline, so
  signing after it is refused the same way as any expired link, and
  the nightly expiry job marks the document expired. A signer added
  to a pending document later never outlives the deadline either.

## Reminder timing

Pending signers are reminded by email on this schedule, relative to
the document's deadline:

| Reminder | Sent |
|---|---|
| 7 days before | When the deadline is 7 days away |
| 3 days before | When the deadline is 3 days away |
| 1 day before | When the deadline is 1 day away |

Each reminder carries the signer's own signing link and the deadline
date. The reminders run from the `send_signing_reminders` management
command - see the cron entry in `docs/self-hosting.md` (hourly is the
suggested schedule).

Two rules keep the schedule honest:

- **No backfill.** A milestone whose due date is at or before the
  send is skipped, never sent late. A document sent with a 2-day
  deadline sends only the 1-day reminder; the 7-day and 3-day
  reminders never fire for it.
- **One per milestone.** Each reminder is recorded once it is sent,
  so re-running the command never resends a milestone.

Only signers who can sign now are reminded: in sequential mode a
later signer is reminded only once their turn arrives. A reminder
never goes to a signer who already signed.

## When reminders stop

Reminders stop by themselves when the document is signed, declined,
cancelled, or expired - the command only considers pending sessions
of pending documents, so there is nothing to switch off after the
fact. A reminder is not a signature event: it writes no audit event
and emits no webhook event, so the audit trail and the webhook
delivery log are untouched by reminders.

## Turning reminders off for one document

Reminders are on by default. To turn them off for one document:

- **Before sending:** uncheck "Send automatic reminders" in the
  send flow's first step (or send `reminders_enabled: false` on
  document create / draft PATCH, or on the public API's document
  create).
- **After sending:** on the document's tracking page, turn off
  reminders in the reminder-history section - or `POST
  /api/documents/<id>/reminders/` with `{"reminders_enabled":
  false}` as the sender. The switch can be turned back on the same
  way while the document is still pending; it is rejected once the
  document is signed, expired, or cancelled.

Turning reminders off stops future milestones; reminders already
sent stay in the history.

## Reminder history

The sender sees every reminder sent for a document - who was
reminded, for which milestone, and when - on the document's tracking
page, or from `GET /api/documents/<id>/reminders/` as the sender
(the account owner, or the holder of the document's draft token).
