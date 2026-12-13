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
    signers = serializers.SerializerMethodField()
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
            "signers",
            "sealed_available",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_signers(self, obj) -> list:
        sessions = list(obj.sessions.all())
        if sessions:
            return ApiSignerSerializer(sessions, many=True).data
        # Draft: no sessions exist yet, so synthesize entries from
        # the stored signer list rather than shipping it as a
        # second, duplicate field.
        return [
            {
                "id": None,
                "signer_name": entry.get("name", ""),
                "signer_email": entry.get("email", ""),
                "status": "draft",
                "order": index,
                "signed_at": None,
                "usable": False,
                "waiting": False,
            }
            for index, entry in enumerate(obj.signer_list or [])
        ]

    def get_sealed_available(self, obj) -> bool:
        return obj.status == Document.Status.SIGNED and bool(obj.signed_file)
