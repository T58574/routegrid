"""ExecutionMixin: run_stream + 4 mode runners + step helpers + synthesis."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

from core.multi_orchestrator._analysis import estimate_complexity
from core.multi_orchestrator._dag import (
    compute_dag_info,
    serialize_agent_specs,
    topological_sort,
)
from core.multi_orchestrator._errors import (
    analyze_errors,
    build_failure_entry,
    build_failure_report,
    classify_error_message,
    is_error_meta,
    save_error,
)
from core.multi_orchestrator._types import (
    HEAVY_BACKENDS,
    VALID_MODES,
    AgentEvent,
    AgentSpec,
)

logger = logging.getLogger(__name__)


class ExecutionMixin:
    async def run_stream(
        self,
        *,
        mode: str,
        goal: str,
        agents: list[dict[str, Any]],
        max_rounds: int = 3,
        apply_changes: bool = False,
        cli_settings: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        run_id = str(run_id or uuid.uuid4())
        started_at = datetime.now(timezone.utc).isoformat()
        agent_specs = self._normalize_agents(agents)
        cli_cfg = dict(cli_settings or {})
        if not goal.strip():
            yield {"type": "error", "run_id": run_id, "message": "Goal is required"}
            return
        if not agent_specs:
            yield {
                "type": "error",
                "run_id": run_id,
                "message": "At least one agent is required",
            }
            return
        mode = (mode or "task_chain").strip()
        if mode not in VALID_MODES:
            yield {
                "type": "error",
                "run_id": run_id,
                "message": f"Unsupported mode: {mode}",
            }
            return

        agent_specs, preflight_warnings = await self._preflight_sanitize_agents(
            agent_specs, cli_cfg
        )
        (
            agent_specs,
            smoke_warnings,
            smoke_failures,
        ) = await self._preflight_smoke_heavy_agents(mode, agent_specs, cli_cfg)
        preflight_warnings.extend(smoke_warnings)
        if smoke_failures:
            for w in preflight_warnings:
                yield {"type": "info", "run_id": run_id, "message": w}
            yield {
                "type": "error",
                "run_id": run_id,
                "message": build_failure_report(goal, smoke_failures),
            }
            return

        cancel_event = asyncio.Event()
        self._cancel_events[run_id] = cancel_event
        self._active_runs[run_id] = {"mode": mode, "started_at": started_at}

        yield {
            "type": "run_started",
            "run_id": run_id,
            "mode": mode,
            "goal": goal,
            "agents": len(agent_specs),
            "agent_specs": serialize_agent_specs(agent_specs),
            "max_rounds": max_rounds,
            "apply_changes": bool(apply_changes),
            "started_at": started_at,
            "dag": compute_dag_info(agent_specs),
            "preflight_warnings": preflight_warnings,
        }
        for w in preflight_warnings:
            yield {"type": "info", "run_id": run_id, "message": w}

        final_text = ""
        steps_count = 0
        total_tokens = {"input": 0, "output": 0}
        all_failures: list[dict[str, str]] = []

        if mode == "task_chain":
            stream = self._run_task_chain_stream(goal, agent_specs, cli_cfg, run_id)
        elif mode == "pipeline":
            stream = self._run_pipeline_stream(goal, agent_specs, cli_cfg, run_id)
        elif mode == "orchestration":
            stream = self._run_orchestration_stream(
                goal,
                agent_specs,
                cli_cfg,
                apply_changes=bool(apply_changes),
                run_id=run_id,
            )
        else:
            settings_max = self._decompose_settings.get("max_rounds", 3)
            max_rounds = min(max_rounds, settings_max)
            if max_rounds > 1:
                score = estimate_complexity(goal)["score"]
                if score <= 3:
                    max_rounds = min(max_rounds, 1)
                elif score <= 5:
                    max_rounds = min(max_rounds, 2)
                elif score <= 7:
                    max_rounds = min(max_rounds, 3)
            stream = self._run_agentic_loop_stream(
                goal,
                agent_specs,
                max_rounds=max_rounds,
                cli_settings=cli_cfg,
                run_id=run_id,
            )

        try:
            async for event in stream:
                etype = event.get("type")
                payload = dict(event)
                payload["run_id"] = run_id
                payload["emitted_at"] = datetime.now(timezone.utc).isoformat()
                if etype == "step_done":
                    steps_count += 1
                    total_tokens["input"] += int(payload.get("input_tokens", 0) or 0)
                    total_tokens["output"] += int(payload.get("output_tokens", 0) or 0)
                elif etype == "mode_done":
                    final_text = str(payload.get("final_output", "") or "")
                    steps_count = int(
                        payload.get("steps_count", steps_count) or steps_count
                    )
                    all_failures.extend(payload.get("failures") or [])
                    continue
                elif etype == "cancelled":
                    yield payload
                    return
                yield payload
        except asyncio.CancelledError:
            yield {
                "type": "cancelled",
                "run_id": run_id,
                "message": "Оркестрация отменена",
            }
            return
        except Exception as e:
            logger.error("MultiOrchestrator run failed: %s", e, exc_info=True)
            yield {"type": "error", "run_id": run_id, "message": str(e)}
            return
        finally:
            self._cancel_events.pop(run_id, None)
            self._active_runs.pop(run_id, None)

        if all_failures:
            for f in all_failures:
                await save_error(run_id, f)
            await analyze_errors(run_id, all_failures, self.router, self._llm_gateway)

        yield {
            "type": "run_done",
            "run_id": run_id,
            "mode": mode,
            "final_output": final_text,
            "steps_count": steps_count,
            "total_input_tokens": total_tokens["input"],
            "total_output_tokens": total_tokens["output"],
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }

    # -- Task Chain --
    async def _run_task_chain_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        prev = ""
        total = len(agents)
        steps_count = 0
        failures: list[dict[str, str]] = []
        ok_count = 0
        for layer in topological_sort(agents):
            for agent_idx in layer:
                if self._check_cancelled(run_id):
                    yield {
                        "type": "cancelled",
                        "run_id": run_id,
                        "message": "Оркестрация отменена пользователем",
                    }
                    return
                agent = agents[agent_idx]
                idx = agent_idx + 1
                prompt = (
                    goal
                    if not prev
                    else f"Original goal:\n{goal}\n\nPrevious agent output:\n{prev}\n\nContinue and improve the result."
                )
                yield _make_step_started(idx, total, agent)
                t0 = time.monotonic()
                output, meta = "", {}
                async for evt in self._run_agent_with_live_events(
                    agent, prompt, cli_settings, run_id=run_id
                ):
                    if evt["type"] == "agent_output":
                        yield evt
                    elif evt["type"] == "agent_result":
                        output, meta = evt["output"], evt["meta"]
                elapsed_s = round(time.monotonic() - t0, 2)
                if is_error_meta(meta):
                    failures.append(build_failure_entry(agent, meta, output))
                else:
                    prev = output.strip() or prev
                    ok_count += 1
                steps_count += 1
                step = _make_step(idx, total, agent, output, meta)
                step["type"] = "step_done"
                step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
                step["elapsed_s"] = elapsed_s
                yield step
        yield {
            "type": "mode_done",
            "final_output": prev
            if ok_count > 0
            else build_failure_report(goal, failures),
            "steps_count": steps_count,
            "failures": failures,
        }

    # -- Pipeline --
    async def _run_pipeline_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        total = len(agents)
        steps_count = 0
        outputs: dict[int, str] = {}
        failed_idx: set[int] = set()
        failures: list[dict[str, str]] = []
        ok_count = 0
        for layer in topological_sort(agents):
            for agent_idx in layer:
                if self._check_cancelled(run_id):
                    yield {
                        "type": "cancelled",
                        "run_id": run_id,
                        "message": "Оркестрация отменена пользователем",
                    }
                    return
                agent = agents[agent_idx]
                idx = agent_idx + 1
                if agent.depends_on:
                    dep_outs = [
                        outputs[d]
                        for d in agent.depends_on
                        if d in outputs and d not in failed_idx and outputs[d].strip()
                    ]
                    stage_in = "\n\n---\n\n".join(dep_outs) if dep_outs else goal
                else:
                    all_prev = [
                        outputs[k]
                        for k in sorted(outputs)
                        if k < agent_idx and k not in failed_idx and outputs[k].strip()
                    ]
                    stage_in = "\n\n---\n\n".join(all_prev) if all_prev else goal
                prompt = f"Pipeline stage {idx}/{total}\nGoal:\n{goal}\n\nInput from previous stages:\n{stage_in}\n\nProduce a high-quality output for the next stage."
                yield _make_step_started(idx, total, agent)
                t0 = time.monotonic()
                output, meta = "", {}
                async for evt in self._run_agent_with_live_events(
                    agent, prompt, cli_settings, run_id=run_id
                ):
                    if evt["type"] == "agent_output":
                        yield evt
                    elif evt["type"] == "agent_result":
                        output, meta = evt["output"], evt["meta"]
                elapsed_s = round(time.monotonic() - t0, 2)
                if is_error_meta(meta):
                    failures.append(build_failure_entry(agent, meta, output))
                    failed_idx.add(agent_idx)
                    outputs[agent_idx] = ""
                else:
                    outputs[agent_idx] = output.strip() or stage_in
                    failed_idx.discard(agent_idx)
                    ok_count += 1
                steps_count += 1
                step = _make_step(idx, total, agent, output, meta)
                step["type"] = "step_done"
                step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
                step["elapsed_s"] = elapsed_s
                yield step
        if ok_count <= 0:
            final = build_failure_report(goal, failures)
        else:
            layers = topological_sort(agents)
            last_idx = layers[-1][-1] if layers and layers[-1] else 0
            if last_idx in failed_idx or not str(outputs.get(last_idx, "")).strip():
                ok_indices = [
                    i
                    for i in sorted(outputs)
                    if i not in failed_idx and str(outputs.get(i, "")).strip()
                ]
                final = outputs.get(ok_indices[-1], goal) if ok_indices else goal
            else:
                final = outputs.get(last_idx, goal)
        yield {
            "type": "mode_done",
            "final_output": final,
            "steps_count": steps_count,
            "failures": failures,
        }

    # -- Orchestration --
    async def _run_orchestration_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
        *,
        apply_changes: bool = False,
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        executor = _pick_execution_agent(agents) if apply_changes else None
        agent_index_map: dict[int, AgentSpec] = {
            i: a for i, a in enumerate(agents) if not executor or a.id != executor.id
        }
        total = len(agent_index_map) + (1 if executor else 0) or len(agents)
        analysis_specs = [agents[i] for i in sorted(agent_index_map)]
        layers = topological_sort(analysis_specs)
        ordered_outputs: dict[int, str] = {}
        ordered_meta: dict[int, dict[str, Any]] = {}
        steps_count = 0
        step_times: list[float] = []
        failures: list[dict[str, str]] = []

        for layer_idx, layer in enumerate(layers):
            if self._check_cancelled(run_id):
                yield {
                    "type": "cancelled",
                    "run_id": run_id,
                    "message": "Оркестрация отменена пользователем",
                }
                return
            yield {
                "type": "layer_started",
                "layer": layer_idx + 1,
                "total_layers": len(layers),
                "agents_in_layer": len(layer),
            }

            shared_q: asyncio.Queue[AgentEvent] = asyncio.Queue()
            pending: dict[asyncio.Task, tuple[int, AgentSpec]] = {}
            for agent_idx in layer:
                if agent_idx >= len(analysis_specs):
                    continue
                agent = analysis_specs[agent_idx]
                idx = agent_idx + 1
                dep_context = ""
                if agent.depends_on:
                    dep_parts = [
                        f"[Agent #{d + 1} output]:\n{ordered_outputs[d]}"
                        for d in agent.depends_on
                        if d in ordered_outputs
                    ]
                    if dep_parts:
                        dep_context = (
                            "\n\nContext from dependent agents:\n"
                            + "\n\n".join(dep_parts)
                            + "\n\n"
                        )
                prompt = _build_orchestration_prompt(
                    goal=goal,
                    agent=agent,
                    dependency_context=dep_context,
                    apply_changes=bool(executor),
                )
                yield _make_step_started(idx, total, agent)
                task = asyncio.create_task(
                    self._execute_agent_with_timeout(
                        agent, prompt, cli_settings, event_queue=shared_q, run_id=run_id
                    )
                )
                pending[task] = (agent_idx, agent)

            while pending:
                if self._check_cancelled(run_id):
                    for t in pending:
                        t.cancel()
                    yield {
                        "type": "cancelled",
                        "run_id": run_id,
                        "message": "Оркестрация отменена пользователем",
                    }
                    return
                while not shared_q.empty():
                    try:
                        evt = shared_q.get_nowait()
                        yield {
                            "type": "agent_output",
                            "agent_id": evt.agent_id,
                            "agent_name": evt.agent_name,
                            "event_type": evt.event_type,
                            "data": evt.data,
                            "timestamp": evt.timestamp,
                        }
                    except asyncio.QueueEmpty:
                        break
                done_set, _ = await asyncio.wait(
                    set(pending), timeout=0.5, return_when=asyncio.FIRST_COMPLETED
                )
                if not done_set:
                    continue
                for done in done_set:
                    agent_idx, agent = pending.pop(done)
                    idx = agent_idx + 1
                    try:
                        output, meta = await done
                    except Exception as e:
                        msg = str(e).strip() or "unknown failure"
                        output = f"[ERROR: {msg}]"
                        meta = {
                            "provider": "error",
                            "model": "",
                            "tools": [],
                            "error_kind": classify_error_message(msg),
                            "error_message": msg,
                            "input_tokens": 0,
                            "output_tokens": 0,
                        }
                    elapsed_s = round(meta.get("elapsed_s", 0), 2)
                    step_times.append(elapsed_s)
                    ordered_outputs[agent_idx] = output
                    ordered_meta[agent_idx] = meta
                    if is_error_meta(meta):
                        failures.append(build_failure_entry(agent, meta, output))
                    steps_count += 1
                    step = _make_step(idx, total, agent, output, meta)
                    step["type"] = "step_done"
                    step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
                    step["elapsed_s"] = elapsed_s
                    step["layer"] = layer_idx + 1
                    if step_times and steps_count < total:
                        step["eta_s"] = round(
                            sum(step_times) / len(step_times) * (total - steps_count), 1
                        )
                    yield step
            yield {
                "type": "layer_done",
                "layer": layer_idx + 1,
                "total_layers": len(layers),
            }

        assembled = [
            f"Agent {i + 1}:\n{ordered_outputs[i]}"
            for i in sorted(ordered_outputs)
            if not is_error_meta(ordered_meta.get(i))
        ]
        merged_input = "\n\n".join(assembled)

        if self._check_cancelled(run_id):
            yield {
                "type": "cancelled",
                "run_id": run_id,
                "message": "Оркестрация отменена перед синтезом",
            }
            return
        if not merged_input.strip():
            yield {
                "type": "synthesis_skipped",
                "reason": "all_agents_failed",
                "failed_agents": len(failures),
            }
            yield {
                "type": "mode_done",
                "final_output": build_failure_report(goal, failures),
                "steps_count": steps_count,
                "failures": failures,
            }
            return
        if failures:
            fail_lines = [
                f"- {f.get('agent', 'Agent')}: {f.get('kind', 'runtime')} — {f.get('message', '')}"
                for f in failures[:8]
            ]
            merged_input += (
                "\n\n---\nNOTE (not part of the answer — for context only): the following agents did not produce output:\n"
                + "\n".join(fail_lines)
            )

        yield {"type": "synthesis_started", "steps_count": steps_count}
        summary = await self._synthesize(goal, merged_input, run_id=run_id)
        yield {"type": "synthesis_done", "preview": summary[:280]}

        final_output = summary
        if executor:
            exec_index = steps_count + 1
            yield {
                "type": "execution_started",
                "index": exec_index,
                "total": total,
                "agent_id": executor.id,
                "agent_name": executor.name,
                "backend": executor.backend,
                "role": executor.role,
            }
            yield _make_step_started(exec_index, total, executor)
            exec_prompt = (
                f"Goal:\n{goal}\n\nSynthesized implementation plan:\n{summary}\n\n"
                "You are the execution agent in a real workspace. Apply the required changes directly to files, "
                "run relevant verification commands/tests, and then report exactly:\n"
                "1) files changed\n2) commands run\n3) results\n4) remaining issues."
            )
            t0 = time.monotonic()
            exec_out, exec_meta = "", {}
            async for evt in self._run_agent_with_live_events(
                executor, exec_prompt, cli_settings, run_id=run_id
            ):
                if evt["type"] == "agent_output":
                    yield evt
                elif evt["type"] == "agent_result":
                    exec_out, exec_meta = evt["output"], evt["meta"]
            elapsed_s = round(time.monotonic() - t0, 2)
            steps_count += 1
            exec_step = _make_step(exec_index, total, executor, exec_out, exec_meta)
            exec_step["type"] = "step_done"
            exec_step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
            exec_step["elapsed_s"] = elapsed_s
            yield exec_step
            yield {
                "type": "execution_done",
                "index": exec_index,
                "total": total,
                "agent_id": executor.id,
                "agent_name": executor.name,
                "preview": (exec_out or "").strip()[:280],
            }
            final_output = f"Implementation Plan:\n{summary}\n\nExecution Report:\n{exec_out}".strip()
        yield {
            "type": "mode_done",
            "final_output": final_output,
            "steps_count": steps_count,
            "failures": failures,
        }

    # -- Agentic Loop --
    async def _run_agentic_loop_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        *,
        max_rounds: int,
        cli_settings: dict[str, Any],
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        planner = agents[0]
        worker = agents[1] if len(agents) > 1 else agents[0]
        critic = agents[2] if len(agents) > 2 else agents[-1]
        context = f"Goal:\n{goal}"
        step_idx = 0
        total_steps = max(1, max_rounds) * 3
        round_times: list[float] = []
        failures: list[dict[str, str]] = []
        ok_steps = 0

        for round_num in range(1, max(1, max_rounds) + 1):
            if self._check_cancelled(run_id):
                yield {
                    "type": "cancelled",
                    "run_id": run_id,
                    "message": "Оркестрация отменена пользователем",
                }
                return
            round_t0 = time.monotonic()
            yield {
                "type": "round_started",
                "round": round_num,
                "max_rounds": max_rounds,
                "progress_pct": int(((round_num - 1) / max(max_rounds, 1)) * 100),
            }

            # Planner
            plan_prompt = (
                f"{context}\n\nRound {round_num}: create a concise next-step plan."
            )
            step_idx += 1
            yield _make_step_started(
                step_idx, total_steps, planner, round_num=round_num
            )
            t0 = time.monotonic()
            plan_out, plan_meta = "", {}
            async for evt in self._run_agent_with_live_events(
                planner, plan_prompt, cli_settings, run_id=run_id
            ):
                if evt["type"] == "agent_output":
                    yield evt
                elif evt["type"] == "agent_result":
                    plan_out, plan_meta = evt["output"], evt["meta"]
            elapsed_s = round(time.monotonic() - t0, 2)
            step = _make_step(
                step_idx, total_steps, planner, plan_out, plan_meta, round_num
            )
            step["type"] = "step_done"
            step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            step["elapsed_s"] = elapsed_s
            yield step
            if is_error_meta(plan_meta):
                failures.append(build_failure_entry(planner, plan_meta, plan_out))
            else:
                ok_steps += 1

            if self._check_cancelled(run_id):
                yield {
                    "type": "cancelled",
                    "run_id": run_id,
                    "message": "Оркестрация отменена пользователем",
                }
                return

            # Worker
            work_prompt = f"{context}\n\nPlan:\n{plan_out}\n\nExecute the plan and provide concrete output."
            step_idx += 1
            yield _make_step_started(step_idx, total_steps, worker, round_num=round_num)
            t0 = time.monotonic()
            work_out, work_meta = "", {}
            async for evt in self._run_agent_with_live_events(
                worker, work_prompt, cli_settings, run_id=run_id
            ):
                if evt["type"] == "agent_output":
                    yield evt
                elif evt["type"] == "agent_result":
                    work_out, work_meta = evt["output"], evt["meta"]
            elapsed_s = round(time.monotonic() - t0, 2)
            step = _make_step(
                step_idx, total_steps, worker, work_out, work_meta, round_num
            )
            step["type"] = "step_done"
            step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            step["elapsed_s"] = elapsed_s
            yield step
            if is_error_meta(work_meta):
                failures.append(build_failure_entry(worker, work_meta, work_out))
            else:
                ok_steps += 1

            if self._check_cancelled(run_id):
                yield {
                    "type": "cancelled",
                    "run_id": run_id,
                    "message": "Оркестрация отменена пользователем",
                }
                return

            # Critic
            review_prompt = (
                f"Goal:\n{goal}\n\nLatest output:\n{work_out}\n\n"
                "Critique the result and say if done. Start with `COMPLETE` if done, or `CONTINUE` if more iterations are needed."
            )
            step_idx += 1
            yield _make_step_started(step_idx, total_steps, critic, round_num=round_num)
            t0 = time.monotonic()
            review_out, review_meta = "", {}
            async for evt in self._run_agent_with_live_events(
                critic, review_prompt, cli_settings, run_id=run_id
            ):
                if evt["type"] == "agent_output":
                    yield evt
                elif evt["type"] == "agent_result":
                    review_out, review_meta = evt["output"], evt["meta"]
            elapsed_s = round(time.monotonic() - t0, 2)
            step = _make_step(
                step_idx, total_steps, critic, review_out, review_meta, round_num
            )
            step["type"] = "step_done"
            step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            step["elapsed_s"] = elapsed_s
            yield step
            if is_error_meta(review_meta):
                failures.append(build_failure_entry(critic, review_meta, review_out))
            else:
                ok_steps += 1

            context = f"Goal:\n{goal}\n\nPlan:\n{plan_out}\n\nExecution:\n{work_out}\n\nReview:\n{review_out}"
            round_elapsed = round(time.monotonic() - round_t0, 2)
            round_times.append(round_elapsed)
            complete = review_out.upper().lstrip().startswith("COMPLETE")
            eta_s = None
            if not complete and round_num < max_rounds and round_times:
                eta_s = round(
                    sum(round_times) / len(round_times) * (max_rounds - round_num), 1
                )
            yield {
                "type": "round_done",
                "round": round_num,
                "complete": complete,
                "progress_pct": int((step_idx / max(total_steps, 1)) * 100),
                "round_elapsed_s": round_elapsed,
                "eta_s": eta_s,
            }
            if ok_steps <= 0 and round_num == 1:
                yield {
                    "type": "synthesis_skipped",
                    "reason": "all_agents_failed",
                    "failed_agents": len(failures),
                }
                yield {
                    "type": "mode_done",
                    "final_output": build_failure_report(goal, failures),
                    "steps_count": step_idx,
                    "failures": failures,
                }
                return
            if complete:
                break

        if ok_steps <= 0:
            summary = build_failure_report(goal, failures)
            yield {
                "type": "synthesis_skipped",
                "reason": "all_agents_failed",
                "failed_agents": len(failures),
            }
        else:
            yield {"type": "synthesis_started", "steps_count": step_idx}
            summary = await self._synthesize(goal, context, run_id=run_id)
            yield {"type": "synthesis_done", "preview": summary[:280]}
        yield {
            "type": "mode_done",
            "final_output": summary,
            "steps_count": step_idx,
            "failures": failures,
        }

    # -- Synthesis --
    async def _synthesize(self, goal: str, combined: str, run_id: str = "") -> str:
        if not (combined or "").strip():
            return "Synthesis skipped: no successful agent output."
        from providers.base import Message, TaskType

        route = self.router.select_provider(
            TaskType.REASONING, prefer_light=False, needs_tools=False
        )
        if not route or self._llm_gateway is None:
            return combined
        provider, model = route
        messages = [
            Message(
                role="system",
                content=(
                    "You are a synthesis orchestrator. Merge agent outputs into one coherent final answer. "
                    "Use only facts present in the input. Do not fabricate completed work. "
                    "If some agents failed (timeout, error), mention it in ONE sentence at the very end. "
                    "Do NOT let failures dominate — lead with successful results.\n"
                    "CRITICAL OUTPUT RULES:\n"
                    "- Never narrate your synthesis process.\n"
                    "- Never produce status-report headers like 'Общий статус:', 'Integration status:'.\n"
                    "- Do NOT start with 'We received…', 'Synthesizing…', 'Based on agent results…'.\n"
                    "- Do NOT classify the result (success/failure/partial) — just give the answer.\n"
                    "- Start directly with the substantive content."
                ),
            ),
            Message(
                role="user",
                content=f"Goal:\n{goal}\n\nAgent outputs:\n{combined}\n\nReturn final merged answer.",
            ),
        ]
        try:
            result, _, _ = await self._llm_gateway.complete(
                messages,
                TaskType.REASONING,
                provider=provider,
                model=model,
                prefer_light=False,
                max_tier=1,
                purpose="multi_orchestrator_synthesize",
                run_id=run_id,
            )
            if result is None:
                return combined
            return (result.content or combined).strip()
        except Exception as e:
            logger.warning("Synthesis failed, returning merged input: %s", e)
            return combined


# -- Standalone helpers --
def _build_orchestration_prompt(
    *, goal: str, agent: AgentSpec, dependency_context: str, apply_changes: bool
) -> str:
    if agent.backend in HEAVY_BACKENDS:
        stage = (
            "Stage 1/2 (analysis before dedicated execution stage). Return only actionable plan items: files, commands, and test checklist."
            if apply_changes
            else "Stage 1/2 (planning only). Focus on decomposition and verification strategy. Do not run long commands, do not edit files, and keep output concise."
        )
        return f"Goal:\n{goal}\n\n{dependency_context}{stage}\n\nReturn:\n1) top-priority actions\n2) likely files/areas\n3) verification commands\n4) key risks."
    return (
        f"Goal:\n{goal}\n\n{dependency_context}"
        "Analyze this goal from your role perspective and return an execution-ready contribution: "
        "concrete fixes, exact files, commands, and verification steps."
    )


def _pick_execution_agent(agents: list[AgentSpec]) -> AgentSpec | None:
    for a in agents:
        if a.backend in {"codex_cli", "claude_code_cli", "copilot_cli", "cursor_cli"}:
            return a
    for a in agents:
        if a.role == "builder":
            return a
    return None


def _make_step(
    index: int,
    total: int,
    agent: AgentSpec,
    output: str,
    meta: dict[str, Any],
    round_num: int | None = None,
) -> dict[str, Any]:
    actual_model = meta.get("model", "")
    step: dict[str, Any] = {
        "index": index,
        "total": total,
        "agent_id": agent.id,
        "agent_name": agent.name,
        "backend": agent.backend,
        "role": agent.role,
        "provider": meta.get("provider", ""),
        "model": actual_model,
        "requested_model": agent.model or "",
        "requested_provider": agent.provider or "",
        "tools": meta.get("tools", []),
        "output": output,
        "preview": (output or "").strip()[:280],
        "input_tokens": meta.get("input_tokens", 0),
        "output_tokens": meta.get("output_tokens", 0),
        "error_kind": meta.get("error_kind", ""),
        "error_message": meta.get("error_message", ""),
    }
    if round_num is not None:
        step["round"] = round_num
    if agent.model and actual_model and agent.model != actual_model:
        logger.warning(
            "Model mismatch for '%s': requested=%s, actual=%s",
            agent.name,
            agent.model,
            actual_model,
        )
    return step


def _make_step_started(
    index: int, total: int, agent: AgentSpec, round_num: int | None = None
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "step_started",
        "index": index,
        "total": total,
        "agent_id": agent.id,
        "agent_name": agent.name,
        "backend": agent.backend,
        "role": agent.role,
        "progress_pct": int(((index - 1) / max(total, 1)) * 100),
    }
    if round_num is not None:
        payload["round"] = round_num
    return payload
