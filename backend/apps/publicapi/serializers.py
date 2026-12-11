"""Serializers for the versioned public API (#260).

These are deliberately separate from the web serializers: no response
here ever carries a session token or a signing URL, whatever the
caller's relationship to the document. A signing link is a bearer
credential for the signer, not the sender - the sender signs through
the web dashboard, and signers use the links emailed to them.
"""

from rest_framework import serializers

from apps.signing.models import Document, SigningSession


class ApiSignerSerializer(serializers.ModelSerializer):
    usable = serializers.SerializerMethodField()
    waiting = serializers.SerializerMethodField()

    class Meta:
        model = SigningSession
        fields = [
            "id",
            "signer_name",
            "signer_email",
            "status",
            "order",
            "signed_at",
            "usable",
            "waiting",
        ]
        read_only_fields = fields

    def get_usable(self, obj) -> bool:
        return obj.is_usable()

    def get_waiting(self, obj) -> bool:
        return obj.is_waiting()


class ApiDocumentSerializer(serializers.ModelSerializer):
    signers = ApiSignerSerializer(many=True, read_only=True, source="sessions")
    sealed_available = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            "id",
            "title",
            "status",
            "source",
            "original_filename",
            "sender_email",
            "signing_mode",
            "photo_required",
            "signing_deadline",
            "reminders_enabled",
            "signer_list",
            "signers",
            "sealed_available",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_sealed_available(self, obj) -> bool:
        return obj.status == Document.Status.SIGNED and bool(obj.signed_file)
