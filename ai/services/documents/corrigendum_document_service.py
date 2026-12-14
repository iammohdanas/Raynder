from django.core.exceptions import ValidationError

from api_gateway.models import TenderDocument


class CorrigendumDocumentService:

    PHASE_CODE = "PRE_BID"
    TASK_CODE = "UPLOAD_CORRIGENDUM"

    @classmethod
    def get_registered_documents(cls, execution, attachment_ids):

        if not attachment_ids:
            raise ValidationError(
                "Select at least one corrigendum attachment."
            )

        selected_ids = {
            str(attachment_id).strip()
            for attachment_id in attachment_ids
            if str(attachment_id).strip()
        }

        if not selected_ids:
            raise ValidationError(
                "No valid corrigendum attachment IDs provided."
            )

        # Find the UPLOAD_CORRIGENDUM task.
        corrigendum_task = None

        for phase in execution.workflow_data.get("phases", []):
            if phase.get("code") != cls.PHASE_CODE:
                continue

            for task in phase.get("tasks", []):
                if task.get("code") == cls.TASK_CODE:
                    corrigendum_task = task
                    break

            if corrigendum_task:
                break

        if not corrigendum_task:
            raise ValidationError(
                "Corrigendum upload task not found."
            )

        # Verify that every selected attachment belongs to this task.
        workflow_attachments = corrigendum_task.get("attachments", [])

        available_ids = {
            str(attachment.get("id"))
            for attachment in workflow_attachments
            if attachment.get("id")
        }

        invalid_ids = selected_ids - available_ids

        if invalid_ids:
            raise ValidationError(
                "These attachments do not belong to the "
                "corrigendum upload task: "
                + ", ".join(sorted(invalid_ids))
            )

        tender = execution.my_tender.tender

        # Fetch documents already registered during upload.
        documents = list(
            TenderDocument.objects.filter(
                tender=tender,
                document_type=(
                    TenderDocument.DocumentType.CORRIGENDUM
                ),
                attachment_id__in=selected_ids,
            )
        )

        documents_by_attachment = {
            str(document.attachment_id): document
            for document in documents
        }

        missing_ids = selected_ids - set(documents_by_attachment)

        if missing_ids:
            raise ValidationError(
                "These corrigendum attachments are not registered "
                "in TenderDocument: "
                + ", ".join(sorted(missing_ids))
            )

        if len(documents) != len(documents_by_attachment):
            raise ValidationError(
                "Duplicate TenderDocument registrations found "
                "for a corrigendum attachment."
            )

        # Preserve the order in which attachment IDs were submitted.
        return [
            documents_by_attachment[attachment_id]
            for attachment_id in map(str, attachment_ids)
            if str(attachment_id) in documents_by_attachment
        ]