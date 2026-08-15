from __future__ import annotations

import math
import hashlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

from .models import (
    BlockStatus,
    CapacityIncident,
    FixedEvent,
    PlanningProblem,
    PlanningSettings,
    ScheduleBlock,
    SchedulePlan,
    TaskSpec,
    TaskStatus,
)

try:
    from ortools.sat.python import cp_model
except ImportError:  # pragma: no cover - exercised only in dependency-light environments
    cp_model = None


@dataclass(frozen=True)
class Chunk:
    task: TaskSpec
    index: int
    duration_minutes: int


@dataclass
class ChunkVariables:
    chunk: Chunk
    start: object
    end: object
    interval: object
    day_flags: dict[date, object]


class ScheduleOptimizer:
    def optimize(self, problem: PlanningProblem) -> SchedulePlan:
        normalized = self._normalize_problem(problem)
        if cp_model is None:
            return self._greedy(normalized)
        return self._cp_sat(normalized)

    def _cp_sat(self, problem: PlanningProblem) -> SchedulePlan:
        settings = problem.settings
        granularity = settings.granularity_minutes
        horizon_start = self._ceil_time(problem.now, granularity)
        horizon_end = horizon_start + timedelta(days=settings.horizon_days)
        revision = self._revision(problem.now)
        freeze_before = problem.now + timedelta(minutes=settings.freeze_horizon_minutes)

        kept_blocks = [
            block
            for block in problem.existing_blocks
            if block.status in {BlockStatus.STARTED, BlockStatus.COMPLETED}
            or (
                block.status in {BlockStatus.PROPOSED, BlockStatus.COMMITTED}
                and (block.locked or block.start < freeze_before)
            )
        ]
        kept_ids = {block.block_id for block in kept_blocks}
        kept_minutes: dict[str, int] = defaultdict(int)
        kept_latest_end: dict[str, datetime] = {}
        for block in kept_blocks:
            if block.status == BlockStatus.COMPLETED:
                continue
            kept_minutes[block.task_id] += max(0, int((block.end - block.start).total_seconds() / 60))
            kept_latest_end[block.task_id] = max(kept_latest_end.get(block.task_id, block.end), block.end)
        tasks: list[TaskSpec] = []
        for task in problem.tasks:
            remaining = max(0, task.remaining_duration_minutes - kept_minutes[task.task_id])
            if (
                task.status not in {TaskStatus.COMPLETED, TaskStatus.DECOMPOSED, TaskStatus.DROPPED}
                and task.auto_schedule_enabled
                and not task.manual_lock
                and remaining > 0
            ):
                tasks.append(task.model_copy(update={"remaining_duration_minutes": remaining}))

        working = self._working_intervals(horizon_start, horizon_end, settings)
        fixed = self._buffer_events(
            [event for event in problem.fixed_events if event.busy],
            settings.event_buffer_minutes,
        )
        fixed.extend(self._blocks_as_fixed_events(kept_blocks, settings.task_buffer_minutes))
        fixed = self._merge_fixed_events(fixed)
        model = cp_model.CpModel()
        all_intervals: list[object] = []

        for event in fixed:
            clipped_start = max(event.start, horizon_start)
            clipped_end = min(event.end, horizon_end)
            if clipped_start >= clipped_end:
                continue
            start_tick = self._floor_ticks(clipped_start, horizon_start, granularity)
            end_tick = self._ceil_ticks(clipped_end, horizon_start, granularity)
            duration = max(1, end_tick - start_tick)
            all_intervals.append(
                model.NewIntervalVar(start_tick, duration, start_tick + duration, f"fixed_{event.event_id}")
            )

        incidents: list[CapacityIncident] = []
        task_presence: dict[str, object] = {}
        chunk_vars: dict[str, list[ChunkVariables]] = defaultdict(list)
        daily_load_terms: dict[date, list[object]] = defaultdict(list)
        objective_terms: list[object] = []

        for task in tasks:
            reusable_indices = [
                block.chunk_index
                for block in sorted(problem.existing_blocks, key=lambda item: item.start)
                if block.task_id == task.task_id
                and block.block_id not in kept_ids
                and block.status in {BlockStatus.PROPOSED, BlockStatus.COMMITTED, BlockStatus.DEFERRED, BlockStatus.MISSED}
            ]
            used_indices = {block.chunk_index for block in kept_blocks if block.task_id == task.task_id}
            next_index = 0
            chunk_indices: list[int] = []
            for _ in self._split(task):
                if reusable_indices:
                    chunk_indices.append(reusable_indices.pop(0))
                    continue
                while next_index in used_indices or next_index in chunk_indices:
                    next_index += 1
                chunk_indices.append(next_index)
            chunks = [
                Chunk(task=task, index=index, duration_minutes=minutes)
                for index, minutes in zip(chunk_indices, self._split(task))
            ]
            present = model.NewBoolVar(f"task_{task.task_id}_scheduled")
            task_presence[task.task_id] = present
            possible = True

            for chunk in chunks:
                duration_ticks = math.ceil(chunk.duration_minutes / granularity)
                buffer_ticks = math.ceil(settings.task_buffer_minutes / granularity)
                occupied_ticks = duration_ticks + buffer_ticks
                domains = self._start_domains(task, occupied_ticks, working, horizon_start, horizon_end, granularity)
                if not domains:
                    possible = False
                    break
                start = model.NewIntVarFromDomain(
                    cp_model.Domain.FromIntervals(domains),
                    f"task_{task.task_id}_chunk_{chunk.index}_start",
                )
                end = model.NewIntVar(0, self._ceil_ticks(horizon_end, horizon_start, granularity), f"task_{task.task_id}_chunk_{chunk.index}_end")
                model.Add(end == start + duration_ticks)
                occupied_end = model.NewIntVar(
                    0,
                    self._ceil_ticks(horizon_end, horizon_start, granularity) + buffer_ticks,
                    f"task_{task.task_id}_chunk_{chunk.index}_occupied_end",
                )
                model.Add(occupied_end == start + occupied_ticks)
                interval = model.NewOptionalIntervalVar(
                    start,
                    occupied_ticks,
                    occupied_end,
                    present,
                    f"task_{task.task_id}_chunk_{chunk.index}",
                )
                all_intervals.append(interval)

                day_flags: dict[date, object] = {}
                by_day = self._domains_by_day(domains, horizon_start, granularity)
                for day, day_domains in by_day.items():
                    flag = model.NewBoolVar(f"task_{task.task_id}_chunk_{chunk.index}_day_{day.isoformat()}")
                    day_flags[day] = flag
                    lower = min(item[0] for item in day_domains)
                    upper = max(item[1] for item in day_domains)
                    model.Add(start >= lower).OnlyEnforceIf(flag)
                    model.Add(start <= upper).OnlyEnforceIf(flag)
                    daily_load_terms[day].append(occupied_ticks * flag)
                model.Add(sum(day_flags.values()) == present)

                effective_end = model.NewIntVar(0, self._ceil_ticks(horizon_end, horizon_start, granularity), f"task_{task.task_id}_chunk_{chunk.index}_effective_end")
                model.Add(effective_end == end).OnlyEnforceIf(present)
                model.Add(effective_end == 0).OnlyEnforceIf(present.Not())
                objective_terms.append(-effective_end)

                chunk_vars[task.task_id].append(
                    ChunkVariables(
                        chunk=chunk,
                        start=start,
                        end=end,
                        interval=interval,
                        day_flags=day_flags,
                    )
                )

            if not possible:
                model.Add(present == 0)
                incidents.append(self._incident(task, "No valid working window before the deadline"))
                chunk_vars.pop(task.task_id, None)
                continue

            variables = chunk_vars[task.task_id]
            if task.task_id in kept_latest_end:
                kept_end_tick = self._ceil_ticks(kept_latest_end[task.task_id], horizon_start, granularity)
                model.Add(variables[0].start >= kept_end_tick).OnlyEnforceIf(present)
            for previous, following in zip(variables, variables[1:]):
                model.Add(following.start >= previous.end).OnlyEnforceIf(present)

            urgency = self._urgency_reward(task, problem.now)
            reward = 1_000_000 * task.priority.weight + 250_000 + urgency
            objective_terms.append(reward * present)

            prior = self._first_existing_block(problem.existing_blocks, task.task_id, kept_ids)
            if prior is not None and variables:
                prior_tick = max(0, self._floor_ticks(prior.start, horizon_start, granularity))
                movement = model.NewIntVar(0, self._ceil_ticks(horizon_end, horizon_start, granularity), f"task_{task.task_id}_movement")
                model.AddAbsEquality(movement, variables[0].start - prior_tick)
                effective_movement = model.NewIntVar(0, self._ceil_ticks(horizon_end, horizon_start, granularity), f"task_{task.task_id}_effective_movement")
                model.Add(effective_movement == movement).OnlyEnforceIf(present)
                model.Add(effective_movement == 0).OnlyEnforceIf(present.Not())
                objective_terms.append(-200 * effective_movement)

        for task in tasks:
            present = task_presence.get(task.task_id)
            variables = chunk_vars.get(task.task_id)
            if present is None or not variables:
                continue
            for dependency_id in task.dependency_ids:
                dependency_present = task_presence.get(dependency_id)
                dependency_variables = chunk_vars.get(dependency_id)
                if dependency_present is None or not dependency_variables:
                    if dependency_id in kept_latest_end:
                        dependency_end_tick = self._ceil_ticks(kept_latest_end[dependency_id], horizon_start, granularity)
                        model.Add(variables[0].start >= dependency_end_tick).OnlyEnforceIf(present)
                    continue
                model.Add(present <= dependency_present)
                model.Add(variables[0].start >= dependency_variables[-1].end).OnlyEnforceIf(present)

        for day, terms in daily_load_terms.items():
            available_ticks = self._free_ticks_for_day(day, working, fixed, horizon_start, granularity)
            capacity = max(0, math.floor(available_ticks * settings.daily_capacity_ratio))
            model.Add(sum(terms) <= capacity)

        if all_intervals:
            model.AddNoOverlap(all_intervals)
        model.Maximize(sum(objective_terms))

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = settings.solver_timeout_seconds
        solver.parameters.num_search_workers = 8
        status = solver.Solve(model)
        if status not in {cp_model.OPTIMAL, cp_model.FEASIBLE}:
            return self._greedy(problem, additional_reason="Constraint solver found no feasible plan")

        generated: list[ScheduleBlock] = []
        incident_task_ids = {incident.task_id for incident in incidents}
        for task in tasks:
            present = task_presence.get(task.task_id)
            variables = chunk_vars.get(task.task_id, [])
            if present is None or not variables or solver.Value(present) == 0:
                if task.task_id not in incident_task_ids:
                    incidents.append(self._incident(task, "Not enough capacity in the planning horizon"))
                continue
            previous = self._first_existing_block(problem.existing_blocks, task.task_id, kept_ids)
            for variables_for_chunk in variables:
                start = horizon_start + timedelta(minutes=solver.Value(variables_for_chunk.start) * granularity)
                end = horizon_start + timedelta(minutes=solver.Value(variables_for_chunk.end) * granularity)
                committed = start <= problem.now + timedelta(hours=settings.committed_horizon_hours)
                reason = "newly scheduled"
                if previous is not None:
                    reason = "kept stable" if previous.start == start else "repaired around constraints"
                previous_chunk = next(
                    (
                        block
                        for block in problem.existing_blocks
                        if block.task_id == task.task_id and block.chunk_index == variables_for_chunk.chunk.index
                    ),
                    None,
                )
                identity = {"block_id": previous_chunk.block_id} if previous_chunk else {}
                generated.append(
                    ScheduleBlock(
                        **identity,
                        owner_id=problem.owner_id,
                        workspace_id=problem.workspace_id,
                        task_id=task.task_id,
                        chunk_index=variables_for_chunk.chunk.index,
                        title=task.title,
                        start=start,
                        end=end,
                        status=BlockStatus.COMMITTED if committed else BlockStatus.PROPOSED,
                        locked=False,
                        google_event_id=previous_chunk.google_event_id if previous_chunk else None,
                        schedule_revision=revision,
                        movement_reason=reason,
                    )
                )

        return SchedulePlan(
            revision=revision,
            generated_at=problem.now,
            blocks=sorted([*kept_blocks, *generated], key=lambda block: block.start),
            incidents=incidents,
            score=round(solver.ObjectiveValue()),
            solver="or-tools-cp-sat",
        )

    def _greedy(self, problem: PlanningProblem, additional_reason: str | None = None) -> SchedulePlan:
        settings = problem.settings
        start = self._ceil_time(problem.now, settings.granularity_minutes)
        end = start + timedelta(days=settings.horizon_days)
        fixed = self._buffer_events(
            [event for event in problem.fixed_events if event.busy],
            settings.event_buffer_minutes,
        )
        blocks = [
            block
            for block in problem.existing_blocks
            if block.locked or block.status in {BlockStatus.STARTED, BlockStatus.COMPLETED}
        ]
        fixed.extend(self._blocks_as_fixed_events(blocks, settings.task_buffer_minutes))
        fixed = self._merge_fixed_events(fixed)
        free = self._subtract_events(self._working_intervals(start, end, settings), fixed)
        tasks = sorted(
            [
                task
                for task in problem.tasks
                if task.status not in {TaskStatus.COMPLETED, TaskStatus.DECOMPOSED, TaskStatus.DROPPED}
                and task.auto_schedule_enabled
                and not task.manual_lock
                and task.remaining_duration_minutes > 0
                and task.task_id not in {block.task_id for block in blocks}
            ],
            key=lambda task: (
                task.hard_deadline or end,
                -task.priority.weight,
                task.created_at,
            ),
        )
        incidents: list[CapacityIncident] = []
        revision = self._revision(problem.now)
        for task in tasks:
            placed: list[ScheduleBlock] = []
            for index, duration in enumerate(self._split(task)):
                occupied_duration = duration + settings.task_buffer_minutes
                match = self._first_fit(free, occupied_duration, task.earliest_start, task.hard_deadline)
                if match is None:
                    placed = []
                    break
                interval_index, block_start, occupied_end = match
                block_end = block_start + timedelta(minutes=duration)
                free = self._consume_interval(free, interval_index, block_start, occupied_end)
                placed.append(
                    ScheduleBlock(
                        owner_id=problem.owner_id,
                        workspace_id=problem.workspace_id,
                        task_id=task.task_id,
                        chunk_index=index,
                        title=task.title,
                        start=block_start,
                        end=block_end,
                        status=BlockStatus.COMMITTED
                        if block_start <= problem.now + timedelta(hours=settings.committed_horizon_hours)
                        else BlockStatus.PROPOSED,
                        schedule_revision=revision,
                        movement_reason="fallback schedule",
                    )
                )
            if placed:
                blocks.extend(placed)
            else:
                reason = additional_reason or "Not enough contiguous capacity in the planning horizon"
                incidents.append(self._incident(task, reason))
        return SchedulePlan(
            revision=revision,
            generated_at=problem.now,
            blocks=sorted(blocks, key=lambda block: block.start),
            incidents=incidents,
            score=None,
            solver="stable-greedy-fallback",
        )

    def _normalize_problem(self, problem: PlanningProblem) -> PlanningProblem:
        timezone = ZoneInfo(problem.settings.timezone)

        def aware(value: datetime) -> datetime:
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone)
            return value.astimezone(timezone)

        tasks = [
            task.model_copy(
                update={
                    "earliest_start": aware(task.earliest_start) if task.earliest_start else None,
                    "hard_deadline": aware(task.hard_deadline) if task.hard_deadline else None,
                }
            )
            for task in problem.tasks
        ]
        events = [event.model_copy(update={"start": aware(event.start), "end": aware(event.end)}) for event in problem.fixed_events]
        blocks = [block.model_copy(update={"start": aware(block.start), "end": aware(block.end)}) for block in problem.existing_blocks]
        return problem.model_copy(update={"now": aware(problem.now), "tasks": tasks, "fixed_events": events, "existing_blocks": blocks})

    @staticmethod
    def _split(task: TaskSpec) -> list[int]:
        total = task.remaining_duration_minutes
        if not task.splittable or total <= task.maximum_chunk_minutes:
            return [total]
        count = math.ceil(total / task.maximum_chunk_minutes)
        if total // count < task.minimum_chunk_minutes:
            return [total]
        base, remainder = divmod(total, count)
        return [base + (1 if index < remainder else 0) for index in range(count)]

    @staticmethod
    def _working_intervals(start: datetime, end: datetime, settings: PlanningSettings) -> list[tuple[datetime, datetime]]:
        timezone = start.tzinfo
        cursor = start.date()
        result: list[tuple[datetime, datetime]] = []
        while cursor <= end.date():
            for window in settings.working_windows:
                if cursor.weekday() not in window.weekdays:
                    continue
                window_start = datetime.combine(cursor, window.start, tzinfo=timezone)
                window_end = datetime.combine(cursor, window.end, tzinfo=timezone)
                clipped_start = max(window_start, start)
                clipped_end = min(window_end, end)
                if clipped_start < clipped_end:
                    result.append((clipped_start, clipped_end))
            cursor += timedelta(days=1)
        return sorted(result)

    def _start_domains(
        self,
        task: TaskSpec,
        duration_ticks: int,
        working: list[tuple[datetime, datetime]],
        horizon_start: datetime,
        horizon_end: datetime,
        granularity: int,
    ) -> list[list[int]]:
        earliest = max(task.earliest_start or horizon_start, horizon_start)
        deadline = min(task.hard_deadline or horizon_end, horizon_end)
        result: list[list[int]] = []
        for window_start, window_end in working:
            allowed_start = max(window_start, earliest)
            allowed_end = min(window_end, deadline) - timedelta(minutes=duration_ticks * granularity)
            if allowed_start > allowed_end:
                continue
            lower = self._ceil_ticks(allowed_start, horizon_start, granularity)
            upper = self._floor_ticks(allowed_end, horizon_start, granularity)
            if lower <= upper:
                result.append([lower, upper])
        return result

    @staticmethod
    def _domains_by_day(
        domains: list[list[int]],
        horizon_start: datetime,
        granularity: int,
    ) -> dict[date, list[list[int]]]:
        by_day: dict[date, list[list[int]]] = defaultdict(list)
        for lower, upper in domains:
            day = (horizon_start + timedelta(minutes=lower * granularity)).date()
            by_day[day].append([lower, upper])
        return by_day

    def _free_ticks_for_day(
        self,
        day: date,
        working: list[tuple[datetime, datetime]],
        fixed: list[FixedEvent],
        horizon_start: datetime,
        granularity: int,
    ) -> int:
        intervals = [interval for interval in working if interval[0].date() == day]
        free = self._subtract_events(intervals, fixed)
        minutes = sum((end - start).total_seconds() / 60 for start, end in free)
        return max(0, math.floor(minutes / granularity))

    @staticmethod
    def _subtract_events(
        intervals: list[tuple[datetime, datetime]],
        fixed: Iterable[FixedEvent],
    ) -> list[tuple[datetime, datetime]]:
        result = list(intervals)
        for event in fixed:
            next_result: list[tuple[datetime, datetime]] = []
            for start, end in result:
                if event.end <= start or event.start >= end:
                    next_result.append((start, end))
                    continue
                if start < event.start:
                    next_result.append((start, event.start))
                if event.end < end:
                    next_result.append((event.end, end))
            result = next_result
        return sorted(result)

    @staticmethod
    def _first_fit(
        free: list[tuple[datetime, datetime]],
        duration_minutes: int,
        earliest_start: datetime | None,
        deadline: datetime | None,
    ) -> tuple[int, datetime, datetime] | None:
        duration = timedelta(minutes=duration_minutes)
        for index, (start, end) in enumerate(free):
            block_start = max(start, earliest_start) if earliest_start else start
            block_end = block_start + duration
            if block_end <= end and (deadline is None or block_end <= deadline):
                return index, block_start, block_end
        return None

    @staticmethod
    def _consume_interval(
        free: list[tuple[datetime, datetime]],
        index: int,
        used_start: datetime,
        used_end: datetime,
    ) -> list[tuple[datetime, datetime]]:
        original_start, original_end = free[index]
        replacement: list[tuple[datetime, datetime]] = []
        if original_start < used_start:
            replacement.append((original_start, used_start))
        if used_end < original_end:
            replacement.append((used_end, original_end))
        return [*free[:index], *replacement, *free[index + 1 :]]

    @staticmethod
    def _blocks_as_fixed_events(blocks: Iterable[ScheduleBlock], buffer_minutes: int = 0) -> list[FixedEvent]:
        return [
            FixedEvent(
                event_id=f"block-{block.block_id}",
                title=block.title,
                start=block.start,
                end=block.end + timedelta(minutes=buffer_minutes),
                busy=True,
                locked=True,
                source="autopilot",
            )
            for block in blocks
        ]

    @staticmethod
    def _buffer_events(events: Iterable[FixedEvent], buffer_minutes: int) -> list[FixedEvent]:
        if buffer_minutes <= 0:
            return list(events)
        return [
            event.model_copy(
                update={
                    "start": event.start - timedelta(minutes=buffer_minutes),
                    "end": event.end + timedelta(minutes=buffer_minutes),
                }
            )
            for event in events
        ]

    @staticmethod
    def _merge_fixed_events(events: Iterable[FixedEvent]) -> list[FixedEvent]:
        ordered = sorted(events, key=lambda event: (event.start, event.end))
        merged: list[FixedEvent] = []
        for event in ordered:
            if not merged or event.start > merged[-1].end:
                merged.append(event)
                continue
            previous = merged[-1]
            merged_id = hashlib.sha256(f"{previous.event_id}|{event.event_id}".encode("utf-8")).hexdigest()[:20]
            merged[-1] = previous.model_copy(
                update={
                    "event_id": f"merged:{merged_id}",
                    "title": "Busy",
                    "end": max(previous.end, event.end),
                    "source": "merged-calendar-constraints",
                }
            )
        return merged

    @staticmethod
    def _incident(task: TaskSpec, reason: str) -> CapacityIncident:
        return CapacityIncident(
            task_id=task.task_id,
            title=task.title,
            reason=reason,
            hard_deadline=task.hard_deadline,
            required_minutes=task.remaining_duration_minutes,
        )

    @staticmethod
    def _first_existing_block(
        blocks: list[ScheduleBlock],
        task_id: str,
        excluded_ids: set[str] | None = None,
    ) -> ScheduleBlock | None:
        excluded_ids = excluded_ids or set()
        matches = sorted(
            (block for block in blocks if block.task_id == task_id and block.block_id not in excluded_ids),
            key=lambda block: block.start,
        )
        return matches[0] if matches else None

    @staticmethod
    def _urgency_reward(task: TaskSpec, now: datetime) -> int:
        if not task.hard_deadline:
            return 0
        hours = max(1, int((task.hard_deadline - now).total_seconds() // 3600))
        return min(500_000, 2_000_000 // hours)

    @staticmethod
    def _revision(now: datetime) -> str:
        return f"schedule_{now.strftime('%Y%m%d%H%M%S%f')}"

    @staticmethod
    def _ceil_time(value: datetime, granularity: int) -> datetime:
        value = value.replace(second=0, microsecond=0)
        remainder = value.minute % granularity
        return value if remainder == 0 else value + timedelta(minutes=granularity - remainder)

    @staticmethod
    def _floor_ticks(value: datetime, origin: datetime, granularity: int) -> int:
        return math.floor((value - origin).total_seconds() / 60 / granularity)

    @staticmethod
    def _ceil_ticks(value: datetime, origin: datetime, granularity: int) -> int:
        return math.ceil((value - origin).total_seconds() / 60 / granularity)
