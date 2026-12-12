from django.urls import path

from . import e2e_views, verify, views

urlpatterns = [
    path("documents/", views.create_document, name="document-create"),
    path("documents/from-url/", views.create_document_from_url, name="document-from-url"),
    path("documents/mine/", views.my_documents, name="document-mine"),
    path(
        "documents/<uuid:doc_id>/",
        views.document_detail,
        name="document-detail",
    ),
    path(
        "documents/<uuid:doc_id>/files/<str:kind>/",
        views.document_file,
        name="document-file",
    ),
    path(
        "documents/<uuid:doc_id>/sessions/<uuid:session_id>/evidence/<str:kind>/",
        views.session_evidence,
        name="session-evidence",
    ),
    path(
        "documents/<uuid:doc_id>/sender-verification/",
        views.request_sender_verification,
        name="document-sender-verification",
    ),
    path(
        "documents/<uuid:doc_id>/sender-verification/confirm/",
        views.confirm_sender_verification,
        name="document-sender-verification-confirm",
    ),
    path(
        "documents/<uuid:doc_id>/send/",
        views.send_document,
        name="document-send",
    ),
    path(
        "documents/<uuid:doc_id>/reminders/",
        views.document_reminders,
        name="document-reminders",
    ),
    path(
        "documents/<uuid:doc_id>/sessions/",
        views.create_session,
        name="session-create",
    ),
    path(
        "documents/<uuid:doc_id>/fields/",
        views.document_fields,
        name="document-fields",
    ),
    path(
        "documents/<uuid:doc_id>/fields/<uuid:field_id>/",
        views.document_field_detail,
        name="document-field-detail",
    ),
    path(
        "documents/<uuid:doc_id>/page/<int:page>.png",
        views.document_page_png,
        name="document-page-png",
    ),
    path("sessions/<str:token>/", views.get_session, name="session-detail"),
    path(
        "sessions/<str:token>/page/<int:page>.png",
        views.session_page_png,
        name="session-page-png",
    ),
    path(
        "sessions/<str:token>/fields/<uuid:field_id>/image/",
        views.session_field_image,
        name="session-field-image",
    ),
    path(
        "sessions/<str:token>/document/",
        views.session_document,
        name="session-document",
    ),
    path(
        "sessions/<str:token>/sign/",
        views.submit_signature,
        name="session-sign",
    ),
    path(
        "sessions/<str:token>/decline/",
        views.decline_session,
        name="session-decline",
    ),
    path(
        "sessions/<str:token>/signer-email/",
        views.set_signer_email,
        name="session-signer-email",
    ),
    path(
        "sessions/<str:token>/events/",
        views.get_session_events,
        name="session-events",
    ),
    # Public document verification (#74): anyone can upload a PDF and
    # check whether this system sealed it. No auth, no storage.
    path("verify/", verify.verify_document, name="verify-document"),
    # Hash-only verification (#267): the client-side path. The
    # browser parses the PDF and hashes it locally, so no document
    # bytes arrive here - only certificate claims and the file hash.
    # Same verdict, same trail checks as the upload endpoint.
    path(
        "verify/hash/",
        verify.verify_document_hash,
        name="verify-document-hash",
    ),
    # Verify the stored sealed file for a document (#212): the same
    # checks, run against the file on disk, shown on the document
    # page. No auth; the document UUID is already the public
    # tracking key.
    path(
        "documents/<uuid:doc_id>/verify/",
        verify.verify_stored_document,
        name="document-verify-stored",
    ),
    # Test-stack only (e2e_views guards on ENABLE_E2E_FIXTURES): sealed
    # pages for the Playwright review gallery.
    path(
        "e2e/sealed/<uuid:doc_id>/page/<int:page>.png",
        e2e_views.sealed_page,
        name="e2e-sealed-page",
    ),
]
