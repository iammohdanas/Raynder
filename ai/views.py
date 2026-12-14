
import json
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from ai.agents.router import build_raynder_graph
from ai.models import TenderPQAnalysis
from ai.utils.summary_export_views import build_tender_summary_excel
from api_gateway.models import DocumentChunk, Tender
import uuid
from .models import ChatConversation, ChatMessage
import logging
from ai.services.documents.answer_generation_service import (
    AnswerGenerationService,
)
from rest_framework.response import Response
from rest_framework.decorators import api_view
from ai.services.evaluation.ragas_evaluation_service import (RagasEvaluationService)
import json
from ai.services.chat.answer_memory_service import AnswerMemoryService
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
import logging
import re
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET
from api_gateway.models import Tender
from ai.models import EvaluationRun
from ai.tasks import run_document_pipeline, run_rag_evaluation,evaluate_live_rag_answer, run_pq_analysis, run_tender_summary, run_corrigendum_document_pipeline
from rest_framework import status
from rest_framework.decorators import api_view
logger = logging.getLogger(__name__)

def _conversation_to_dict(conversation, include_messages=False):
    data = {
        "id": str(conversation.id),
        "title": conversation.title,
        "scope": conversation.scope,
        "tender_id": (
            conversation.tender.tender_id
            if conversation.tender_id
            else None
        ),
        "created_at": conversation.created_at.isoformat(),
        "updated_at": conversation.updated_at.isoformat(),
    }

    if include_messages:
        data["messages"] = [
            {
                "id": str(message.id),
                "role": message.role,
                "content": message.content,
                "citations": message.citations,
                "metadata": message.metadata,
                "created_at": message.created_at.isoformat(),
            }
            for message in conversation.messages.all()
        ]

    return data


def _get_json_body(request):
    try:
        body = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None

    return body if isinstance(body, dict) else None


@require_http_methods(["GET", "POST"])
def conversations(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=401)

    if request.method == "GET":
        queryset = ChatConversation.objects.filter(
            user=request.user
        ).select_related("tender")

        return JsonResponse({
            "conversations": [
                _conversation_to_dict(item)
                for item in queryset
            ]
        })

    
    body = _get_json_body(request)
    if body is None:
        return JsonResponse({"error": "Invalid JSON body."}, status=400)

    title = str(body.get("title", "New chat")).strip() or "New chat"
    scope = body.get("scope", ChatConversation.Scope.ALL_TENDERS)
    tender_id = str(body.get("tender_id", "")).strip()

    if scope not in ChatConversation.Scope.values:
        return JsonResponse({"error": "Invalid conversation scope."}, status=400)

    tender = None

    if scope == ChatConversation.Scope.TENDER:
        if not tender_id:
            return JsonResponse(
                {"error": "tender_id is required for tender-specific chat."},
                status=400,
            )

        try:
            tender = Tender.objects.get(tender_id=tender_id)
        except Tender.DoesNotExist:
            return JsonResponse(
                {"error": f"Tender '{tender_id}' was not found."},
                status=404,
            )

    conversation = ChatConversation.objects.create(
        user=request.user,
        title=title[:200],
        scope=scope,
        tender=tender,
    )

    return JsonResponse(
        {"conversation": _conversation_to_dict(conversation)},
        status=201,
    )



@require_http_methods(["GET", "DELETE"])
def conversation_detail(request, conversation_id):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=401)

    conversation = get_object_or_404(
        ChatConversation.objects.select_related("tender"),
        id=conversation_id,
        user=request.user,
    )

    if request.method == "DELETE":
        conversation.delete()
        return JsonResponse({"deleted": True})

    return JsonResponse({
        "conversation": _conversation_to_dict(
            conversation,
            include_messages=True,
        )
    })

#this is the main view for sending messages to the AI and receiving answers. It handles user authentication, message validation, conversation retrieval, and interaction with the AnswerGenerationService. It also manages saving messages to the database and scheduling background tasks for RAG evaluation.
#In this api the langGraph is not used, instead the AnswerGenerationService is used to generate answers based on the user's query and the conversation history. The service retrieves relevant information from the tender documents and generates a response, which is then saved as an assistant message in the conversation. The view also handles error cases and returns appropriate JSON responses to the client.
# @require_http_methods(["POST"])
# def send_message(request, conversation_id):
#     if not request.user.is_authenticated:
#         return JsonResponse(
#             {"error": "Authentication required."},
#             status=401,
#         )

#     body = _get_json_body(request)
#     if body is None:
#         return JsonResponse(
#             {"error": "Invalid JSON body."},
#             status=400,
#         )

#     content = body.get("content")
#     if not isinstance(content, str) or not content.strip():
#         return JsonResponse(
#             {"error": "Message content is required."},
#             status=400,
#         )

#     content = content.strip()
#     if len(content) > 20000:
#         return JsonResponse(
#             {"error": "Message is too long (maximum 20,000 characters)."},
#             status=400,
#         )

#     conversation = get_object_or_404(
#         ChatConversation.objects.select_related("tender"),
#         id=conversation_id,
#         user=request.user,
#     )

#     if conversation.tender is None:
#         return JsonResponse(
#             {
#                 "error": (
#                     "This conversation is not linked to a specific tender. "
#                     "Tender-specific RAG is available, but all-tenders chat "
#                     "is not implemented yet."
#                 )
#             },
#             status=400,
#         )

#     tender_id = conversation.tender.tender_id

#     previous_messages = list(
#         ChatMessage.objects.filter(
#             conversation=conversation,
#         ).order_by("-created_at")[:10]
#     )
#     previous_messages.reverse()

#     conversation_history = [
#         {"role": message.role, "content": message.content}
#         for message in previous_messages
#         if message.role in (
#             ChatMessage.Role.USER,
#             ChatMessage.Role.ASSISTANT,
#         )
#     ]

#     # Save the user's message before calling the AI.
#     with transaction.atomic():
#         user_message = ChatMessage.objects.create(
#             conversation=conversation,
#             role=ChatMessage.Role.USER,
#             content=content,
#         )

#         if conversation.title == "New chat":
#             conversation.title = (
#                 content[:197] + "..." if len(content) > 200 else content
#             )[:200]

#         conversation.updated_at = timezone.now()
#         conversation.save(update_fields=["title", "updated_at"])

#     try:
#         result = AnswerGenerationService().answer(
#             tender_id=tender_id,
#             question=content,
#             limit=5,
#             conversation_history=conversation_history,
#         )

#         assistant_content = result["answer"]
#         citations = result.get("citations", [])
#         print("\n\n\n\n\n\n\n\n citations: ", citations,"\n\n\n\n\n\n\n\n")
#         insufficient_evidence = result.get("insufficient_evidence", False)

#         # Save the answer before scheduling background evaluation.
#         with transaction.atomic():
#             assistant_message = ChatMessage.objects.create(
#                 conversation=conversation,
#                 role=ChatMessage.Role.ASSISTANT,
#                 content=assistant_content,
#                 citations=citations,
#                 metadata={
#                     "insufficient_evidence": insufficient_evidence,
#                     "tender_id": tender_id,
#                     "ragas_evaluation": {"status": "queued"},
#                 },
#             )

#             conversation.updated_at = timezone.now()
#             conversation.save(update_fields=["updated_at"])

#             # The callback runs after the outermost transaction commits.
#             def enqueue_ragas():
#                 try:
#                     evaluate_live_rag_answer.delay(
#                         assistant_message_id=str(assistant_message.id),
#                         question=content,
#                         answer=assistant_content,
#                         retrieved_contexts=result.get(
#                             "retrieved_contexts", []
#                         ),
#                     )
#                 except Exception as exc:
#                     logger.exception(
#                         "Could not queue Ragas evaluation for message %s",
#                         assistant_message.id,
#                     )

#                     # Update only the Ragas field while preserving other
#                     # metadata keys. This uses a fresh database value.
#                     try:
#                         with transaction.atomic():
#                             message = ChatMessage.objects.select_for_update().get(
#                                 id=assistant_message.id
#                             )
#                             metadata = message.metadata or {}
#                             metadata["ragas_evaluation"] = {
#                                 "status": "failed",
#                                 "error": type(exc).__name__,
#                             }
#                             message.metadata = metadata
#                             message.save(update_fields=["metadata"])
#                     except Exception:
#                         logger.exception(
#                             "Could not save Ragas enqueue failure for %s",
#                             assistant_message.id,
#                         )

#             transaction.on_commit(enqueue_ragas)

#         return JsonResponse(
#             {
#                 "message": {
#                     "id": str(user_message.id),
#                     "role": user_message.role,
#                     "content": user_message.content,
#                     "citations": user_message.citations,
#                     "created_at": user_message.created_at.isoformat(),
#                 },
#                 "reply": {
#                     "id": str(assistant_message.id),
#                     "role": assistant_message.role,
#                     "content": assistant_message.content,
#                     "citations": assistant_message.citations,
#                     "metadata": assistant_message.metadata,
#                     "created_at": assistant_message.created_at.isoformat(),
#                 },
#                 "status": "answered",
#             },
#             status=201,
#         )

#     except Exception:
#         logger.exception(
#             "RAG answer generation failed for conversation %s",
#             conversation_id,
#         )

#         return JsonResponse(
#             {
#                 "error": (
#                     "Your message was saved, but the AI could not generate "
#                     "an answer right now. Please try again."
#                 ),
#                 "status": "answer_generation_failed",
#                 "message": {
#                     "id": str(user_message.id),
#                     "role": user_message.role,
#                     "content": user_message.content,
#                     "citations": user_message.citations,
#                     "created_at": user_message.created_at.isoformat(),
#                 },
#             },
#             status=502,
#         )


#this api function is built using LanGraph
@require_http_methods(["POST"])
def send_message(request, conversation_id):
    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401,
        )

    body = _get_json_body(request)
    if body is None:
        return JsonResponse(
            {"error": "Invalid JSON body."},
            status=400,
        )

    content = body.get("content")
    if not isinstance(content, str) or not content.strip():
        return JsonResponse(
            {"error": "Message content is required."},
            status=400,
        )

    content = content.strip()

    if len(content) > 20000:
        return JsonResponse(
            {"error": "Message is too long (maximum 20,000 characters)."},
            status=400,
        )

    conversation = get_object_or_404(
        ChatConversation.objects.select_related("tender"),
        id=conversation_id,
        user=request.user,
    )

    # Both Specific Tender and General conversations are supported.
    scope = conversation.scope

    tender_id = (
        conversation.tender.tender_id
        if conversation.tender_id
        else None
    )

    # Load previous conversation history.
    previous_messages = list(
        ChatMessage.objects.filter(
            conversation=conversation,
        ).order_by("-created_at")[:10]
    )
    previous_messages.reverse()

    conversation_history = [
        {
            "role": message.role,
            "content": message.content,
        }
        for message in previous_messages
        if message.role in (
            ChatMessage.Role.USER,
            ChatMessage.Role.ASSISTANT,
        )
    ]

    # Save user message before invoking the graph.
    with transaction.atomic():
        user_message = ChatMessage.objects.create(
            conversation=conversation,
            role=ChatMessage.Role.USER,
            content=content,
        )

        if conversation.title == "New chat":
            conversation.title = (
                content[:197] + "..." if len(content) > 200 else content
            )[:200]

        conversation.updated_at = timezone.now()
        conversation.save(update_fields=["title", "updated_at"])

    try:
        # Build and invoke the Raynder LangGraph.
        graph = build_raynder_graph(scope=scope)

        graph_state = {
            "conversation_id": str(conversation.id),
            "scope": scope,
            "tender_id": tender_id,
            "user_query": content,
            "conversation_history": conversation_history,
        }

        graph_result = graph.invoke(graph_state)

        # Extract specialist execution result.
        if scope == "tender":
            intent = "tender_rag"
            confidence = 1.0
        else:
            intent = graph_result.get("intent", "unknown")
            confidence = graph_result.get("intent_confidence", 0)

        execution_result = graph_result.get("result") or {}
        graph_error = graph_result.get("error")

        citations = []
        retrieved_contexts = []
        insufficient_evidence = False

        # RAG specialist returns the existing AnswerGenerationService result.
        if intent == "tender_rag" and isinstance(execution_result, dict):
            assistant_content = execution_result.get("answer")

            citations = execution_result.get("citations", [])
            retrieved_contexts = execution_result.get(
                "retrieved_contexts", []
            )
            insufficient_evidence = execution_result.get(
                "insufficient_evidence", False
            )

            if not assistant_content:
                raise ValueError(
                    "Tender RAG did not return an answer."
                )

        elif graph_error:
            assistant_content = (
                "I couldn't complete this request right now. "
                "Please try again."
            )

        elif isinstance(execution_result, dict) and (
            execution_result.get("status") == "routing_test"
        ):
            assistant_content = (
                f"Your request was identified as '{intent}' and routed "
                "successfully. The corresponding functionality is still "
                "being connected."
            )

        elif isinstance(execution_result, dict) and execution_result.get(
            "answer"
        ):
            assistant_content = execution_result["answer"]
            citations = execution_result.get("citations", [])

        elif isinstance(execution_result, str):
            assistant_content = execution_result

        else:
            assistant_content = (
                "Your request was processed, but the selected agent "
                "did not return a response."
            )

        # Prepare assistant metadata.
        assistant_metadata = {
            "scope": scope,
            "intent": intent,
            "intent_confidence": confidence,
            "insufficient_evidence": insufficient_evidence,
        }

        if tender_id is not None:
            assistant_metadata["tender_id"] = tender_id

        if graph_error:
            assistant_metadata["execution_error"] = True

        is_rag_response = (
            intent == "tender_rag"
            and isinstance(execution_result, dict)
            and bool(execution_result.get("answer"))
        )

        if is_rag_response:
            assistant_metadata["ragas_evaluation"] = {
                "status": "queued"
            }

        # Save assistant response.
        with transaction.atomic():
            assistant_message = ChatMessage.objects.create(
                conversation=conversation,
                role=ChatMessage.Role.ASSISTANT,
                content=assistant_content,
                citations=citations,
                metadata=assistant_metadata,
            )

            conversation.updated_at = timezone.now()
            conversation.save(update_fields=["updated_at"])

            # Preserve the existing RAG evaluation workflow.
            if is_rag_response:

                def enqueue_ragas():
                    try:
                        evaluate_live_rag_answer.delay(
                            assistant_message_id=str(
                                assistant_message.id
                            ),
                            question=content,
                            answer=assistant_content,
                            retrieved_contexts=retrieved_contexts,
                        )

                    except Exception as exc:
                        logger.exception(
                            "Could not queue Ragas evaluation for message %s",
                            assistant_message.id,
                        )

                        try:
                            with transaction.atomic():
                                message = (
                                    ChatMessage.objects
                                    .select_for_update()
                                    .get(id=assistant_message.id)
                                )

                                metadata = message.metadata or {}
                                metadata["ragas_evaluation"] = {
                                    "status": "failed",
                                    "error": type(exc).__name__,
                                }

                                message.metadata = metadata
                                message.save(update_fields=["metadata"])

                        except Exception:
                            logger.exception(
                                "Could not save Ragas enqueue failure "
                                "for message %s",
                                assistant_message.id,
                            )

                transaction.on_commit(enqueue_ragas)

        return JsonResponse(
            {
                "message": {
                    "id": str(user_message.id),
                    "role": user_message.role,
                    "content": user_message.content,
                    "citations": user_message.citations,
                    "created_at": user_message.created_at.isoformat(),
                },
                "reply": {
                    "id": str(assistant_message.id),
                    "role": assistant_message.role,
                    "content": assistant_message.content,
                    "citations": assistant_message.citations,
                    "metadata": assistant_message.metadata,
                    "created_at": assistant_message.created_at.isoformat(),
                },
                "status": "answered",
            },
            status=201,
        )

    except Exception:
        logger.exception(
            "LangGraph execution failed for conversation %s",
            conversation_id,
        )

        return JsonResponse(
            {
                "error": (
                    "Your message was saved, but the AI could not generate "
                    "an answer right now. Please try again."
                ),
                "status": "answer_generation_failed",
                "message": {
                    "id": str(user_message.id),
                    "role": user_message.role,
                    "content": user_message.content,
                    "citations": user_message.citations,
                    "created_at": user_message.created_at.isoformat(),
                },
            },
            status=502,
        )


@require_http_methods(["POST"])
def start_rag_evaluation(request):
    """Create an evaluation run and enqueue its Celery task."""

    try:
        body = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {"error": "Invalid JSON request body."},
            status=400,
        )

    tender_id = body.get("tender_id")

    if not tender_id:
        return JsonResponse(
            {"error": "tender_id is required."},
            status=400,
        )

    tender = Tender.objects.filter(tender_id=tender_id).first()

    if tender is None:
        return JsonResponse(
            {"error": "Tender not found."},
            status=404,
        )

    # Create the evaluation run even if validated test cases do not exist.
    # The Celery task will generate and validate test cases when needed.
    run = EvaluationRun.objects.create(tender=tender)

    try:
        task = run_rag_evaluation.delay(str(run.id))

        run.celery_task_id = task.id or ""
        run.save(update_fields=["celery_task_id"])

    except Exception as exc:
        run.status = EvaluationRun.Status.FAILED
        run.error_message = str(exc)
        run.finished_at = __import__(
            "django.utils.timezone", fromlist=["now"]
        ).now()
        run.save(
            update_fields=[
                "status",
                "error_message",
                "finished_at",
            ]
        )

        return JsonResponse(
            {"error": "Could not enqueue evaluation task."},
            status=503,
        )

    return JsonResponse(
        {
            "run_id": str(run.id),
            "status": run.status,
            "message": "Evaluation queued successfully.",
        },
        status=202,
    )


@require_http_methods(["GET"])
def rag_evaluation_status(request, run_id):
    """Return the current evaluation status and progress."""

    run = EvaluationRun.objects.filter(id=run_id).first()

    if run is None:
        return JsonResponse(
            {"error": "Evaluation run not found."},
            status=404,
        )

    return JsonResponse({
        "run_id": str(run.id),
        "tender_id": run.tender.tender_id,
        "status": run.status,
        "total_cases": run.total_cases,
        "completed_cases": run.completed_cases,
        "passed_cases": run.passed_cases,
        "failed_cases": run.failed_cases,
        "pass_rate": run.pass_rate,
        "error": run.error_message,
        "created_at": run.created_at.isoformat(),
        "started_at": (
            run.started_at.isoformat() if run.started_at else None
        ),
        "finished_at": (
            run.finished_at.isoformat() if run.finished_at else None
        ),
    })


@require_http_methods(["GET"])
def rag_evaluation_results(request, run_id):
    """Return individual results for an evaluation run."""

    run = EvaluationRun.objects.filter(id=run_id).first()

    if run is None:
        return JsonResponse(
            {"error": "Evaluation run not found."},
            status=404,
        )

    results = run.results.all()

    return JsonResponse({
        "run_id": str(run.id),
        "status": run.status,
        "results": [
            {
                "id": str(result.id),
                "question": result.question,
                "expected_answer": result.expected_answer,
                "actual_answer": result.actual_answer,
                "answer_pass": result.answer_pass,
                "missing_terms": result.missing_terms,
                "citation_pass": result.citation_pass,
                "citations": result.citations,
                "insufficient_evidence": result.insufficient_evidence,
                "insufficient_evidence_pass": (
                    result.insufficient_evidence_pass
                ),
                "overall_pass": result.overall_pass,
                "error": result.error_message,
            }
            for result in results
        ],
    })


@require_http_methods(["POST"])
def start_document_pipeline(request, tender_id):
    """Queue document processing and vector indexing for a tender."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=401)

    tender = Tender.objects.filter(tender_id=tender_id).first()
    print(tender)
    print(tender_id)
    if tender is None:
        return JsonResponse({"error": "Tender not found."}, status=404)

    try:
        task = run_document_pipeline.delay(tender.tender_id)
    except Exception:
        logger.exception("Could not enqueue document pipeline for tender %s", tender_id)
        return JsonResponse({"error": "Could not queue document pipeline."}, status=503)

    return JsonResponse(
        {
            "success": True,
            "tender_id": tender.tender_id,
            "task_id": task.id,
            "status": "queued",
            "message": "Document pipeline queued successfully.",
        },
        status=202,
    )


from celery import current_app
from ai.tasks import run_document_pipeline


@require_http_methods(["GET"])
def document_pipeline_status(request, task_id):
    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401
        )
    task = run_document_pipeline.AsyncResult(task_id)
    response = {
        "task_id": task_id,
        "status": task.state,
    }
    if task.successful():
        response["result"] = task.result
    elif task.failed():
        response["error"] = str(task.result)
    return JsonResponse(response)




@require_http_methods(["POST"])
def start_pq_analysis(request, tender_id):
    """Create and queue a new PQ analysis."""

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401,
        )

    tender = Tender.objects.filter(pk=tender_id).first()

    if tender is None:
        return JsonResponse(
            {"error": "Tender not found."},
            status=404,
        )

    # Create the database record before queueing Celery.
    analysis = TenderPQAnalysis.objects.create(
        tender=tender,
        status=TenderPQAnalysis.Status.QUEUED,
    )

    try:
        task = run_pq_analysis.delay(
            tender.tender_id,
            str(analysis.id),
        )

        analysis.celery_task_id = task.id
        analysis.save(update_fields=["celery_task_id"])

    except Exception as exc:
        logger.exception(
            "Could not enqueue PQ analysis for tender %s",
            tender.tender_id,
        )

        analysis.status = TenderPQAnalysis.Status.FAILED
        analysis.error_message = str(exc)
        analysis.finished_at = timezone.now()
        analysis.save(
            update_fields=[
                "status",
                "error_message",
                "finished_at",
                "updated_at",
            ]
        )

        return JsonResponse(
            {"error": "Could not queue PQ analysis."},
            status=503,
        )

    return JsonResponse(
        {
            "success": True,
            "tender_id": tender.tender_id,
            "analysis_id": str(analysis.id),
            "task_id": task.id,
            "status": analysis.status,
            "message": "PQ analysis queued successfully.",
        },
        status=202,
    )




@require_http_methods(["GET"])
def pq_analysis_task_status(request, task_id):
    """Return PQ analysis status and result from the database."""

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401,
        )

    analysis = TenderPQAnalysis.objects.filter(
        celery_task_id=task_id
    ).first()

    if analysis is None:
        return JsonResponse(
            {"error": "PQ analysis record not found."},
            status=404,
        )

    response = {
        "analysis_id": str(analysis.id),
        "task_id": task_id,
        "tender_id": analysis.tender.tender_id,
        "status": analysis.status,
        "overall_status": analysis.overall_status,
        "total_criteria": analysis.total_criteria,
        "requirements_met": analysis.requirements_met,
        "critical_gaps": analysis.critical_gaps,
    }

    if analysis.status == TenderPQAnalysis.Status.COMPLETED:
        comparison = analysis.comparison_result or {}
        response["result"] = {
            "tender_id": analysis.tender.tender_id,
            "overall_status": analysis.overall_status,
            "extraction": analysis.extraction_result,
            "comparison": analysis.comparison_result,
            "recommendation": comparison.get("recommendation"),
        }

    elif analysis.status == TenderPQAnalysis.Status.FAILED:
        response["error"] = analysis.error_message

    return JsonResponse(response)



@require_http_methods(["GET"])
def get_latest_pq_analysis(request, tender_id):
    """Fetch the latest saved PQ analysis for a tender."""

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401,
        )

    tender = Tender.objects.filter(pk=tender_id).first()

    if tender is None:
        return JsonResponse(
            {"error": "Tender not found."},
            status=404,
        )

    analysis = TenderPQAnalysis.objects.filter(
        tender=tender
    ).order_by("-created_at").first()

    if analysis is None:
        return JsonResponse({
            "success": True,
            "found": False,
            "message": "No PQ analysis available.",
        })

    response = {
        "success": True,
        "found": True,
        "analysis_id": str(analysis.id),
        "tender_id": tender.tender_id,
        "status": analysis.status,
        "overall_status": analysis.overall_status,
        "total_criteria": analysis.total_criteria,
        "requirements_met": analysis.requirements_met,
        "critical_gaps": analysis.critical_gaps,
        "created_at": analysis.created_at.isoformat(),
        "updated_at": analysis.updated_at.isoformat(),
    }

    if analysis.status == TenderPQAnalysis.Status.COMPLETED:
        comparison = analysis.comparison_result or {}
        response["result"] = {
            "tender_id": tender.tender_id,
            "overall_status": analysis.overall_status,
            "extraction": analysis.extraction_result,
            "comparison": analysis.comparison_result,
            "recommendation": comparison.get("recommendation"),
        }

    elif analysis.status == TenderPQAnalysis.Status.FAILED:
        response["error"] = analysis.error_message
    return JsonResponse(response)

@require_http_methods(["POST"])
def start_tender_summary(request, tender_id):

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401,
        )

    try:
        with transaction.atomic():

            # Lock tender row to prevent concurrent dispatch.
            tender = (
                Tender.objects
                .select_for_update()
                .filter(pk=tender_id)
                .first()
            )

            if tender is None:
                return JsonResponse(
                    {"error": "Tender not found."},
                    status=404,
                )

            summary_meta = tender.summary_meta or {}
            status = summary_meta.get("status")

            # Already generated.
            if status == "completed" and tender.ai_summary:
                return JsonResponse({
                    "status": "completed",
                    "message": "Summary already exists.",
                    "task_id": summary_meta.get("task_id"),
                    "summary": tender.ai_summary,
                    "found": True,
                }, status=200)

            # Already processing.
            if status in ("queued", "running"):
                return JsonResponse({
                    "status": status,
                    "message": "Summary generation is already in progress.",
                    "task_id": summary_meta.get("task_id"),
                    "found": bool(tender.ai_summary),
                }, status=202)

            # Check processed chunks.
            if not DocumentChunk.objects.filter(
                document__tender=tender
            ).exists():
                return JsonResponse({
                    "success": False,
                    "error": "No processed document chunks found.",
                }, status=400)

            # Generate task ID before dispatch.
            task_id = str(uuid.uuid4())

            summary_meta.update({
                "status": "queued",
                "task_id": task_id,
                "error": "",
                "queued_at": timezone.now().isoformat(),
            })

            tender.summary_meta = summary_meta

            tender.save(
                update_fields=["summary_meta", "updated_at"]
            )

            tender_pk = tender.pk
            actual_tender_id = tender.tender_id

            # Dispatch only after database commit.
            def enqueue_summary():

                try:
                    run_tender_summary.apply_async(
                        args=[actual_tender_id],
                        task_id=task_id,
                    )

                    logger.info(
                        "Summary queued | tender_id=%s | task_id=%s",
                        actual_tender_id,
                        task_id,
                    )

                except Exception as exc:

                    logger.exception(
                        "Summary enqueue failed | tender_id=%s",
                        actual_tender_id,
                    )

                    failed_tender = Tender.objects.get(pk=tender_pk)
                    meta = failed_tender.summary_meta or {}

                    # Don't overwrite a newer task's status.
                    if meta.get("task_id") == task_id:
                        meta.update({
                            "status": "failed",
                            "error": "Could not queue summary generation.",
                        })

                        failed_tender.summary_meta = meta
                        failed_tender.save(
                            update_fields=["summary_meta", "updated_at"]
                        )

            transaction.on_commit(enqueue_summary)

        return JsonResponse({
            "success": True,
            "tender_id": actual_tender_id,
            "task_id": task_id,
            "status": "queued",
            "message": "Tender summary queued successfully.",
        }, status=202)

    except Exception:

        logger.exception(
            "Summary request failed | tender_id=%s",
            tender_id,
        )

        return JsonResponse(
            {"error": "Could not queue summary generation."},
            status=503,
        )


@require_http_methods(["GET"])
def get_tender_summary(request, tender_id):
    """Retrieve the latest saved tender summary and its status."""
    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401,
        )
    tender = Tender.objects.filter(pk=tender_id).first()
    if tender is None:
        return JsonResponse(
            {"error": "Tender not found."},
            status=404,
        )
    summary_meta = tender.summary_meta or {}
    return JsonResponse({
        "success": True,
        "tender_id": tender.tender_id,
        "title": tender.title,
        "status": summary_meta.get("status", "not_generated"),
        "error": summary_meta.get("error", ""),
        "generated_at": summary_meta.get("generated_at"),
        "task_id": summary_meta.get("task_id"),
        "summary": tender.ai_summary or {},
        "found": bool(tender.ai_summary),
    })

@require_http_methods(["GET"])
def get_corrigendum_summary(request, tender_id):
    """Retrieve the latest saved corrigendum summary."""

    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401,
        )

    tender = Tender.objects.filter(pk=tender_id).first()

    if tender is None:
        return JsonResponse(
            {"error": "Tender not found."},
            status=404,
        )

    summary = tender.corrigendum_summary or {}

    return JsonResponse({
        "success": True,
        "tender_id": tender.tender_id,
        "title": tender.title,
        "summary": summary,
        "generated_at": summary.get("generated_at"),
        "found": bool(summary.get("items")),
    })


@require_GET
def download_tender_summary_excel(request, tender_id):
    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Authentication required."},
            status=401,
        )
    tender = get_object_or_404(Tender, pk=tender_id)
    summary = tender.ai_summary
    if not summary or not summary.get("sections"):
        return JsonResponse(
            {"error": "Tender summary is not available."},
            status=404,
        )
    try:
        excel_content = build_tender_summary_excel(summary)
        filename_id = re.sub(
            r"[^A-Za-z0-9_-]",
            "_",
            str(tender.tender_id),
        )
        response = HttpResponse(
            excel_content,
            content_type=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
        )
        response["Content-Disposition"] = (
            f'attachment; filename="Tender_Summary_{filename_id}.xlsx"'
        )
        return response
    except Exception:

        logger.exception(
            "Failed to generate tender summary Excel | tender=%s",
            tender.tender_id,
        )

        return JsonResponse(
            {"error": "Unable to generate Excel file."},
            status=500,
        )

@api_view(["POST"])
def process_corrigendum_documents(request, tender_id):

    try:
        tender = Tender.objects.get(tender_id=tender_id)

        celery_task = run_corrigendum_document_pipeline.delay(tender.tender_id)

        return Response({
            "success": True,
            "message": "Corrigendum review started.",
            "data": {
                "tender_id": tender.tender_id,
                "celery_task_id": celery_task.id,
            }
        }, status=status.HTTP_202_ACCEPTED)

    except Tender.DoesNotExist:
        return Response({
            "success": False,
            "error": "Tender not found."
        }, status=status.HTTP_404_NOT_FOUND)

    except Exception as exc:
        return Response({
            "success": False,
            "error": str(exc)
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)