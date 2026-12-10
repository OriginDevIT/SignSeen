from django.urls import path

from . import views

urlpatterns = [
    path("documents/", views.documents, name="api-v1-documents"),
    path(
        "documents/<uuid:doc_id>/",
        views.document_detail,
        name="api-v1-document-detail",
    ),
    path(
        "documents/<uuid:doc_id>/send/",
        views.send_document,
        name="api-v1-document-send",
    ),
    path(
        "documents/<uuid:doc_id>/signers/",
        views.list_signers,
        name="api-v1-document-signers",
    ),
    path(
        "documents/<uuid:doc_id>/sealed/",
        views.download_sealed,
        name="api-v1-document-sealed",
    ),
    path(
        "documents/<uuid:doc_id>/cancel/",
        views.cancel_document,
        name="api-v1-document-cancel",
    ),
]
