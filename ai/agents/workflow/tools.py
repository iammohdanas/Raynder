
# ai/agents/workflow/tools.py

import json
import logging

from datetime import date, datetime

from django.contrib.auth import get_user_model
from django.utils import timezone

from langchain_core.tools import tool

from api_gateway.models import (
    TenderExecution,
    ExecutionActivity,
)
from django.db import models
from django.contrib.auth import get_user_model


logger = logging.getLogger(__name__)

User = get_user_model()


# ============================================================
# COMMON HELPERS
# ============================================================

def _json_response(data):
    """Convert tool output into JSON string."""
    return json.dumps(data, default=str, ensure_ascii=False)


def _get_execution(tender_id):
    """
    Retrieve TenderExecution using the business tender_id.

    Relationship:
    Tender -> MyTender -> TenderExecution
    """

    try:
        return (
            TenderExecution.objects
            .select_related(
                "my_tender",
                "my_tender__tender",
            )
            .get(
                my_tender__tender__tender_id=tender_id
            )
        )

    except TenderExecution.DoesNotExist:
        return None

    except TenderExecution.MultipleObjectsReturned:
        logger.error(
            "Multiple executions found for tender_id=%s",
            tender_id,
        )
        return None


def _get_phases(execution):
    """Return workflow phases safely."""

    if not execution or not isinstance(
        execution.workflow_data, dict
    ):
        return []

    phases = execution.workflow_data.get("phases", [])

    return phases if isinstance(phases, list) else []


def _get_all_tasks(execution):
    """
    Flatten nested workflow tasks.

    Returns task dictionaries along with phase metadata.
    """

    tasks = []

    for phase in _get_phases(execution):

        if not isinstance(phase, dict):
            continue

        for task in phase.get("tasks", []):

            if not isinstance(task, dict):
                continue

            tasks.append({
                **task,
                "_phase_code": phase.get("code"),
                "_phase_name": phase.get("name"),
            })

    return tasks


def _is_applicable(task):
    """Exclude tasks explicitly marked as non-applicable."""

    return task.get("is_applicable", True) is not False


def _get_task_status(task):
    return str(
        task.get("status", "")
    ).upper()


def _parse_due_date(value):
    """Parse YYYY-MM-DD or ISO datetime safely."""

    if not value:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    try:
        return date.fromisoformat(str(value)[:10])

    except (ValueError, TypeError):
        return None


def _get_user_names(user_ids):
    """Resolve stored Django User IDs to readable names."""

    if not user_ids:
        return []

    valid_ids = list({
        str(user_id)
        for user_id in user_ids
        if user_id is not None
    })

    users = User.objects.filter(
        pk__in=valid_ids
    )

    user_map = {
        str(user.pk): (
            user.get_full_name()
            or user.get_username()
        )
        for user in users
    }

    return [
        {
            "user_id": user_id,
            "name": user_map.get(
                user_id,
                "Unknown User"
            ),
        }
        for user_id in valid_ids
    ]


def _serialize_task(task, include_assignee_names=True):
    """Prepare a workflow task for AI consumption."""

    result = {
        key: value
        for key, value in task.items()
        if not key.startswith("_")
    }

    result["phase_code"] = task.get("_phase_code")
    result["phase_name"] = task.get("_phase_name")

    if include_assignee_names:
        result["assignee_details"] = _get_user_names(
            task.get("assignees", [])
        )

    return result


def _filter_tasks(tasks, department=None):
    """Filter applicable tasks by department."""

    result = [
        task for task in tasks
        if _is_applicable(task)
    ]

    if department:
        result = [
            task for task in result
            if str(task.get("department", "")).casefold()
            == department.casefold()
        ]

    return result


# ============================================================
# TOOL 1: COMPLETE WORKFLOW DETAILS
# ============================================================

@tool
def get_workflow_details(tender_id: str) -> str:
    """
    Retrieve the complete execution workflow of a tender.

    Use this when the user asks about workflow structure,
    phases, tasks, departments, assignments or execution details.

    tender_id must be the actual business tender ID.
    """

    execution = _get_execution(tender_id)

    if not execution:
        return _json_response({
            "success": False,
            "message": "No execution workflow found for this tender."
        })

    phases = _get_phases(execution)

    phase_results = []

    for phase in phases:

        phase_tasks = [
            task for task in phase.get("tasks", [])
            if isinstance(task, dict)
        ]

        applicable_tasks = [
            task for task in phase_tasks
            if _is_applicable(task)
        ]

        phase_results.append({
            "code": phase.get("code"),
            "name": phase.get("name"),
            "sequence": phase.get("sequence"),
            "total_tasks": len(phase_tasks),
            "applicable_tasks": len(applicable_tasks),
            "completed": sum(
                _get_task_status(task) == "COMPLETED"
                for task in applicable_tasks
            ),
            "in_progress": sum(
                _get_task_status(task) == "IN_PROGRESS"
                for task in applicable_tasks
            ),
            "pending": sum(
                _get_task_status(task) == "PENDING"
                for task in applicable_tasks
            ),
            "tasks": [
                _serialize_task(task)
                for task in phase_tasks
            ],
        })

    return _json_response({
        "success": True,
        "tender_id": execution.my_tender.tender.tender_id,
        "business_status": execution.my_tender.status,
        "overall_progress_stored": execution.overall_progress,
        "total_phases": len(phase_results),
        "phases": phase_results,
    })


# ============================================================
# TOOL 2: SPECIFIC TASK DETAILS
# ============================================================

@tool
def get_task_details(
    tender_id: str,
    task_id: str = "",
    task_code: str = "",
) -> str:
    """
    Retrieve details of a specific workflow task.

    Search using task UUID or task code.

    Use this when the user asks about a particular task.
    """

    if not task_id and not task_code:
        return _json_response({
            "success": False,
            "message": "Provide task_id or task_code."
        })

    execution = _get_execution(tender_id)

    if not execution:
        return _json_response({
            "success": False,
            "message": "Execution workflow not found."
        })

    tasks = _get_all_tasks(execution)

    matches = [
        task for task in tasks
        if (
            task_id and str(task.get("id")) == task_id
        ) or (
            task_code and str(task.get("code", "")).casefold()
            == task_code.casefold()
        )
    ]

    if not matches:
        return _json_response({
            "success": False,
            "message": "Task not found."
        })

    return _json_response({
        "success": True,
        "tasks": [
            _serialize_task(task)
            for task in matches
        ],
    })


# ============================================================
# TOOL 3: PENDING TASKS
# ============================================================

@tool
def get_pending_tasks(
    tender_id: str,
    department: str = "",
) -> str:
    """
    Retrieve pending workflow tasks for a tender.

    Optionally filter by department.
    """

    execution = _get_execution(tender_id)

    if not execution:
        return _json_response({
            "success": False,
            "message": "Execution workflow not found."
        })

    tasks = _filter_tasks(
        _get_all_tasks(execution),
        department,
    )

    pending = [
        task for task in tasks
        if _get_task_status(task) == "PENDING"
    ]

    return _json_response({
        "success": True,
        "tender_id": tender_id,
        "department": department or None,
        "total_pending": len(pending),
        "tasks": [
            _serialize_task(task)
            for task in pending
        ],
    })


# ============================================================
# TOOL 4: OVERDUE TASKS
# ============================================================

@tool
def get_overdue_tasks(
    tender_id: str,
    department: str = "",
) -> str:
    """
    Retrieve overdue workflow tasks.

    A task is overdue when:
    - It is applicable.
    - It is not completed.
    - It has a valid due date before today's local date.
    """

    execution = _get_execution(tender_id)

    if not execution:
        return _json_response({
            "success": False,
            "message": "Execution workflow not found."
        })

    today = timezone.localdate()

    tasks = _filter_tasks(
        _get_all_tasks(execution),
        department,
    )

    overdue = []

    for task in tasks:

        if _get_task_status(task) == "COMPLETED":
            continue

        due_date = _parse_due_date(
            task.get("due_date")
        )

        if due_date and due_date < today:
            overdue.append(task)

    return _json_response({
        "success": True,
        "tender_id": tender_id,
        "as_of": today.isoformat(),
        "department": department or None,
        "total_overdue": len(overdue),
        "tasks": [
            _serialize_task(task)
            for task in overdue
        ],
    })


# ============================================================
# TOOL 5: EMPLOYEE ASSIGNED TASKS
# ============================================================

@tool
def get_assigned_tasks(
    tender_id: str,
    user_id: str = "",
) -> str:
    """
    Retrieve tasks assigned to employees.

    If user_id is supplied, return only that employee's tasks.
    Otherwise return all assigned tasks for this tender.
    """

    execution = _get_execution(tender_id)

    if not execution:
        return _json_response({
            "success": False,
            "message": "Execution workflow not found."
        })

    tasks = _filter_tasks(
        _get_all_tasks(execution)
    )

    assigned = []

    for task in tasks:

        assignees = [
            str(user_id_value)
            for user_id_value in task.get("assignees", [])
        ]

        if not assignees:
            continue

        if user_id and user_id not in assignees:
            continue

        assigned.append(
            _serialize_task(task)
        )

    return _json_response({
        "success": True,
        "tender_id": tender_id,
        "user_id": user_id or None,
        "total_assigned_tasks": len(assigned),
        "tasks": assigned,
    })


# ============================================================
# TOOL 6: PHASE PROGRESS
# ============================================================

@tool
def get_phase_progress(
    tender_id: str,
    phase_code: str = "",
) -> str:
    """
    Retrieve progress for workflow phases.

    If phase_code is supplied, return only that phase.
    Otherwise return progress for every phase.
    """

    execution = _get_execution(tender_id)

    if not execution:
        return _json_response({
            "success": False,
            "message": "Execution workflow not found."
        })

    results = []

    for phase in _get_phases(execution):

        if phase_code and str(
            phase.get("code", "")
        ).casefold() != phase_code.casefold():
            continue

        tasks = [
            task for task in phase.get("tasks", [])
            if isinstance(task, dict)
            and _is_applicable(task)
        ]

        total = len(tasks)

        completed = sum(
            _get_task_status(task) == "COMPLETED"
            for task in tasks
        )

        results.append({
            "phase_code": phase.get("code"),
            "phase_name": phase.get("name"),
            "total_tasks": total,
            "completed": completed,
            "in_progress": sum(
                _get_task_status(task) == "IN_PROGRESS"
                for task in tasks
            ),
            "pending": sum(
                _get_task_status(task) == "PENDING"
                for task in tasks
            ),
            "progress_percentage": round(
                completed / total * 100, 2
            ) if total else 0,
        })

    return _json_response({
        "success": True,
        "tender_id": tender_id,
        "phases": results,
    })


# ============================================================
# TOOL 7: OVERALL WORKFLOW PROGRESS
# ============================================================

@tool
def get_workflow_progress(tender_id: str) -> str:
    """
    Calculate overall workflow progress.

    Uses applicable tasks from workflow_data.
    Also returns the stored TenderExecution.overall_progress
    for comparison.
    """

    execution = _get_execution(tender_id)

    if not execution:
        return _json_response({
            "success": False,
            "message": "Execution workflow not found."
        })

    tasks = _filter_tasks(
        _get_all_tasks(execution)
    )

    total = len(tasks)

    completed = sum(
        _get_task_status(task) == "COMPLETED"
        for task in tasks
    )

    in_progress = sum(
        _get_task_status(task) == "IN_PROGRESS"
        for task in tasks
    )

    pending = sum(
        _get_task_status(task) == "PENDING"
        for task in tasks
    )

    calculated_progress = (
        round(completed / total * 100, 2)
        if total else 0
    )

    return _json_response({
        "success": True,
        "tender_id": tender_id,
        "business_status": execution.my_tender.status,
        "total_tasks": total,
        "completed": completed,
        "in_progress": in_progress,
        "pending": pending,
        "calculated_progress": calculated_progress,
        "stored_progress": execution.overall_progress,
    })


# ============================================================
# TOOL 8: EXECUTION ACTIVITY HISTORY
# ============================================================

@tool
def get_activity_history(
    tender_id: str,
    task_id: str = "",
    limit: int = 20,
) -> str:
    """
    Retrieve workflow activity history.

    Optionally filter by task UUID.
    Returns the latest activities first.
    """

    execution = _get_execution(tender_id)

    if not execution:
        return _json_response({
            "success": False,
            "message": "Execution workflow not found."
        })

    try:
        limit = max(1, min(int(limit), 100))
    except (ValueError, TypeError):
        limit = 20

    activities = ExecutionActivity.objects.filter(
        execution=execution
    ).select_related(
        "performed_by"
    ).order_by(
        "-created_at"
    )

    if task_id:
        activities = activities.filter(
            task_id=task_id
        )

    results = []

    for activity in activities[:limit]:

        performer = activity.performed_by

        results.append({
            "task_id": activity.task_id,
            "activity_type": activity.activity_type,
            "description": activity.description,
            "metadata": activity.metadata,
            "performed_by": (
                performer.get_full_name()
                or performer.get_username()
                if performer else None
            ),
            "created_at": activity.created_at.isoformat(),
        })

    return _json_response({
        "success": True,
        "tender_id": tender_id,
        "task_id": task_id or None,
        "total_returned": len(results),
        "activities": results,
    })


def _get_all_executions():
    """
    Retrieve all tender executions with related tender information.
    """

    return (
        TenderExecution.objects
        .select_related(
            "my_tender",
            "my_tender__tender",
        )
        .order_by("-updated_at")
    )



@tool
def get_all_pending_tasks(
    department: str = "",
    limit: int = 100,
) -> str:
    """
    Retrieve pending workflow tasks across all tenders.

    Optionally filter by department.
    """

    results = []

    try:
        limit = max(1, min(int(limit), 100))
    except (ValueError, TypeError):
        limit = 100

    for execution in _get_all_executions():

        tender = execution.my_tender.tender

        tasks = _filter_tasks(
            _get_all_tasks(execution),
            department,
        )

        for task in tasks:

            if _get_task_status(task) != "PENDING":
                continue

            results.append({
                "tender_id": tender.tender_id,
                "tender_title": tender.title,
                "company_name": tender.company_name,
                "business_status": execution.my_tender.status,
                "task": _serialize_task(task),
            })

            if len(results) >= limit:
                break

        if len(results) >= limit:
            break

    return _json_response({
        "success": True,
        "department": department or None,
        "total_pending_tasks": len(results),
        "limit": limit,
        "tasks": results,
    })



@tool
def get_all_overdue_tasks(
    department: str = "",
    limit: int = 100,
) -> str:
    """
    Retrieve overdue workflow tasks across all tenders.

    Completed tasks and tasks without valid due dates
    are excluded.
    """

    today = timezone.localdate()
    results = []

    try:
        limit = max(1, min(int(limit), 100))
    except (ValueError, TypeError):
        limit = 100

    for execution in _get_all_executions():

        tender = execution.my_tender.tender

        tasks = _filter_tasks(
            _get_all_tasks(execution),
            department,
        )

        for task in tasks:

            if _get_task_status(task) == "COMPLETED":
                continue

            due_date = _parse_due_date(
                task.get("due_date")
            )

            if not due_date or due_date >= today:
                continue

            results.append({
                "tender_id": tender.tender_id,
                "tender_title": tender.title,
                "company_name": tender.company_name,
                "business_status": execution.my_tender.status,
                "task": _serialize_task(task),
                "overdue_days": (today - due_date).days,
            })

            if len(results) >= limit:
                break

        if len(results) >= limit:
            break

    return _json_response({
        "success": True,
        "as_of": today.isoformat(),
        "department": department or None,
        "total_overdue_tasks": len(results),
        "limit": limit,
        "tasks": results,
    })



@tool
def get_all_assigned_tasks(
    employee_name: str = "",
    user_id: str = "",
    department: str = "",
    status: str = "",
    limit: int = 100,
) -> str:
    """
    Retrieve assigned workflow tasks across all tenders.

    Filter optionally by employee name, user ID, department,
    and task status.
    """

    User = get_user_model()
    results = []

    try:
        limit = max(1, min(int(limit), 100))
    except (ValueError, TypeError):
        limit = 100

    user_ids = set()

    if user_id:
        user_ids.add(str(user_id))

    elif employee_name:
        users = User.objects.filter(
            models.Q(username__icontains=employee_name)
            | models.Q(first_name__icontains=employee_name)
            | models.Q(last_name__icontains=employee_name)
        )

        if not users.exists():
            return _json_response({
                "success": True,
                "message": "No matching employee found.",
                "tasks": [],
            })

        if users.count() > 1:
            return _json_response({
                "success": True,
                "message": "Multiple employees matched. Please specify.",
                "matching_employees": [
                    {
                        "user_id": str(user.pk),
                        "name": user.get_full_name() or user.username,
                    }
                    for user in users[:20]
                ],
                "tasks": [],
            })

        user_ids.add(str(users.first().pk))

    for execution in _get_all_executions():

        tender = execution.my_tender.tender

        tasks = _filter_tasks(
            _get_all_tasks(execution),
            department,
        )

        for task in tasks:

            assignees = [
                str(uid)
                for uid in task.get("assignees", [])
            ]

            if not assignees:
                continue

            if user_ids and not user_ids.intersection(assignees):
                continue

            task_status = _get_task_status(task)

            if status and task_status != status.upper():
                continue

            results.append({
                "tender_id": tender.tender_id,
                "tender_title": tender.title,
                "company_name": tender.company_name,
                "task": _serialize_task(task),
            })

            if len(results) >= limit:
                break

        if len(results) >= limit:
            break

    return _json_response({
        "success": True,
        "employee_name": employee_name or None,
        "user_id": user_id or None,
        "department": department or None,
        "status": status.upper() or None,
        "total_tasks": len(results),
        "tasks": results,
    })




@tool
def get_all_workflow_progress(limit: int = 100) -> str:
    """
    Retrieve workflow progress for all tender executions.
    Includes calculated progress and stored progress.
    """

    results = []

    try:
        limit = max(1, min(int(limit), 100))
    except (ValueError, TypeError):
        limit = 100

    for execution in _get_all_executions():

        my_tender = execution.my_tender
        tender = my_tender.tender

        tasks = [
            task
            for task in _get_all_tasks(execution)
            if _is_applicable(task)
        ]

        total = len(tasks)

        completed = sum(
            1 for task in tasks
            if _get_task_status(task) == "COMPLETED"
        )

        in_progress = sum(
            1 for task in tasks
            if _get_task_status(task) == "IN_PROGRESS"
        )

        pending = sum(
            1 for task in tasks
            if _get_task_status(task) == "PENDING"
        )

        progress = round(
            (completed / total) * 100, 2
        ) if total else 0

        results.append({
            "tender_id": tender.tender_id,
            "tender_title": tender.title,
            "company_name": tender.company_name,
            "business_status": my_tender.status,
            "total_tasks": total,
            "completed": completed,
            "in_progress": in_progress,
            "pending": pending,
            "calculated_progress": progress,
            "stored_progress": execution.overall_progress,
        })

        if len(results) >= limit:
            break

    return _json_response({
        "success": True,
        "total_tenders": len(results),
        "workflows": results,
    })



@tool
def get_pending_approvals(
    department: str = "",
    limit: int = 100,
) -> str:
    """
    Retrieve workflow tasks awaiting approval across all tenders.

    Includes tasks with no approval records and approval
    records explicitly marked as pending/requested/in progress.
    """

    results = []
    pending_statuses = {
        "PENDING",
        "REQUESTED",
        "IN_PROGRESS",
    }

    try:
        limit = max(1, min(int(limit), 100))
    except (ValueError, TypeError):
        limit = 100

    for execution in _get_all_executions():

        tender = execution.my_tender.tender

        tasks = _filter_tasks(
            _get_all_tasks(execution),
            department,
        )

        for task in tasks:

            if not _is_applicable(task):
                continue

            if not task.get("approval_required", False):
                continue

            approvals = task.get("approvals") or []

            # Handle empty or nested-empty approval lists.
            records = [
                item
                for item in approvals
                if item
            ] if isinstance(approvals, list) else []

            if not records:
                approval_status = "NOT_INITIATED"

            else:
                statuses = [
                    str(item.get("status", "")).upper()
                    for item in records
                    if isinstance(item, dict)
                ]

                if not any(
                    value in pending_statuses
                    for value in statuses
                ):
                    continue

                approval_status = "PENDING"

            results.append({
                "tender_id": tender.tender_id,
                "tender_title": tender.title,
                "company_name": tender.company_name,
                "task": _serialize_task(task),
                "approval_status": approval_status,
                "approval_records": records,
            })

            if len(results) >= limit:
                break

        if len(results) >= limit:
            break

    return _json_response({
        "success": True,
        "department": department or None,
        "total_pending_approvals": len(results),
        "approvals": results,
    })




WORKFLOW_TOOLS = [
    # Specific tender tools
    get_workflow_details,
    get_task_details,
    get_pending_tasks,
    get_overdue_tasks,
    get_assigned_tasks,
    get_phase_progress,
    get_workflow_progress,
    get_activity_history,

    # Cross-tender tools
    get_all_pending_tasks,
    get_all_overdue_tasks,
    get_all_assigned_tasks,
    get_all_workflow_progress,
    get_pending_approvals,
]