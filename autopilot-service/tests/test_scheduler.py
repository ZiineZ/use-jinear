from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from autopilot.models import (
    BlockStatus,
    FixedEvent,
    PlanningProblem,
    PlanningSettings,
    Priority,
    ScheduleBlock,
    TaskSpec,
    TaskStatus,
)
from autopilot.scheduler import ScheduleOptimizer


TZ = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 8, 17, 8, 0, tzinfo=TZ)


def task(title: str, minutes: int, **updates) -> TaskSpec:
    base = TaskSpec(
        owner_id="stan",
        workspace_id="personal",
        title=title,
        status=TaskStatus.READY,
        estimated_duration_minutes=minutes,
        remaining_duration_minutes=minutes,
        created_at=NOW,
        updated_at=NOW,
    )
    return base.model_copy(update=updates)


def assert_no_overlaps(blocks: list[ScheduleBlock], fixed: list[FixedEvent]) -> None:
    intervals = [(block.start, block.end) for block in blocks]
    for index, left in enumerate(intervals):
        for right in intervals[index + 1 :]:
            assert left[1] <= right[0] or right[1] <= left[0]
    for block in blocks:
        for event in fixed:
            assert block.end <= event.start or event.end <= block.start


def test_solver_respects_fixed_events_deadlines_and_dependencies():
    budget = task(
        "Finish master budget",
        120,
        priority=Priority.URGENT,
        hard_deadline=NOW + timedelta(days=1, hours=8),
        deadline_is_explicit=True,
    )
    email = task(
        "Send budget for review",
        25,
        dependency_ids=[budget.task_id],
        hard_deadline=NOW + timedelta(days=2),
        deadline_is_explicit=True,
    )
    classes = [
        FixedEvent(
            event_id="class",
            title="Algorithms lecture",
            start=datetime(2026, 8, 17, 9, 0, tzinfo=TZ),
            end=datetime(2026, 8, 17, 12, 0, tzinfo=TZ),
        )
    ]
    problem = PlanningProblem(
        owner_id="stan",
        workspace_id="personal",
        now=NOW,
        tasks=[budget, email],
        fixed_events=classes,
        settings=PlanningSettings(horizon_days=3, solver_timeout_seconds=5),
    )

    plan = ScheduleOptimizer().optimize(problem)

    assert not plan.incidents
    assert_no_overlaps(plan.blocks, classes)
    budget_end = max(block.end for block in plan.blocks if block.task_id == budget.task_id)
    email_start = min(block.start for block in plan.blocks if block.task_id == email.task_id)
    assert budget_end <= email_start
    assert budget_end <= budget.hard_deadline
    assert all(block.start.hour >= 8 and block.end.hour <= 22 for block in plan.blocks)


def test_freeze_horizon_preserves_started_or_imminent_block():
    focus = task("Write report outline", 45)
    existing = ScheduleBlock(
        owner_id="stan",
        workspace_id="personal",
        task_id=focus.task_id,
        title=focus.title,
        start=NOW + timedelta(minutes=30),
        end=NOW + timedelta(minutes=75),
        status=BlockStatus.COMMITTED,
        schedule_revision="old",
    )
    plan = ScheduleOptimizer().optimize(
        PlanningProblem(
            owner_id="stan",
            workspace_id="personal",
            now=NOW,
            tasks=[focus],
            existing_blocks=[existing],
            settings=PlanningSettings(horizon_days=2, freeze_horizon_minutes=90),
        )
    )

    preserved = next(block for block in plan.blocks if block.task_id == focus.task_id)
    assert preserved.block_id == existing.block_id
    assert preserved.start == existing.start


def test_freeze_horizon_preserves_imminent_chunk_and_schedules_remaining_work():
    report = task("Finish report", 90, maximum_chunk_minutes=45)
    imminent = ScheduleBlock(
        owner_id="stan",
        workspace_id="personal",
        task_id=report.task_id,
        chunk_index=0,
        title=report.title,
        start=NOW + timedelta(minutes=30),
        end=NOW + timedelta(minutes=75),
        status=BlockStatus.COMMITTED,
        schedule_revision="old",
    )
    plan = ScheduleOptimizer().optimize(
        PlanningProblem(
            owner_id="stan",
            workspace_id="personal",
            now=NOW,
            tasks=[report],
            existing_blocks=[imminent],
            settings=PlanningSettings(horizon_days=2, freeze_horizon_minutes=90),
        )
    )

    report_blocks = [block for block in plan.blocks if block.task_id == report.task_id]
    assert sum(int((block.end - block.start).total_seconds() / 60) for block in report_blocks) == 90
    assert report_blocks[0].block_id == imminent.block_id
    assert report_blocks[1].start >= imminent.end


def test_missed_block_is_history_not_a_frozen_calendar_constraint():
    focus = task("Restart lab", 45)
    missed = ScheduleBlock(
        owner_id="stan",
        workspace_id="personal",
        task_id=focus.task_id,
        title=focus.title,
        start=NOW,
        end=NOW + timedelta(minutes=45),
        status=BlockStatus.MISSED,
        locked=True,
        schedule_revision="old",
    )
    plan = ScheduleOptimizer().optimize(
        PlanningProblem(
            owner_id="stan",
            workspace_id="personal",
            now=NOW,
            tasks=[focus],
            existing_blocks=[missed],
            settings=PlanningSettings(horizon_days=2),
        )
    )

    replacement = next(block for block in plan.blocks if block.task_id == focus.task_id)
    assert replacement.status != BlockStatus.MISSED
    assert replacement.start >= NOW


def test_impossible_deadline_becomes_capacity_incident():
    impossible = task(
        "Finish impossible assignment",
        240,
        hard_deadline=NOW + timedelta(minutes=30),
        deadline_is_explicit=True,
    )
    plan = ScheduleOptimizer().optimize(
        PlanningProblem(
            owner_id="stan",
            workspace_id="personal",
            now=NOW,
            tasks=[impossible],
            settings=PlanningSettings(horizon_days=2),
        )
    )

    assert [incident.task_id for incident in plan.incidents] == [impossible.task_id]
    assert not [block for block in plan.blocks if block.task_id == impossible.task_id]


def test_overlapping_calendar_events_are_merged_and_buffers_are_protected():
    first = task("Review lecture notes", 25)
    second = task("Solve practice problem", 25)
    events = [
        FixedEvent(
            event_id="lecture",
            title="Lecture",
            start=NOW + timedelta(hours=1),
            end=NOW + timedelta(hours=2),
        ),
        FixedEvent(
            event_id="meeting",
            title="Overlapping meeting",
            start=NOW + timedelta(hours=1, minutes=30),
            end=NOW + timedelta(hours=3),
        ),
    ]
    plan = ScheduleOptimizer().optimize(
        PlanningProblem(
            owner_id="stan",
            workspace_id="personal",
            now=NOW,
            tasks=[first, second],
            fixed_events=events,
            settings=PlanningSettings(horizon_days=2, task_buffer_minutes=10, event_buffer_minutes=10),
        )
    )

    assert not plan.incidents
    work = sorted(plan.blocks, key=lambda block: block.start)
    assert len(work) == 2
    assert work[1].start >= work[0].end + timedelta(minutes=10)
    for block in work:
        assert block.end <= events[0].start - timedelta(minutes=10) or block.start >= events[1].end + timedelta(minutes=10)
