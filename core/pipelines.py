"""Pipeline engine — sequential/parallel step execution."""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from typing import Callable, Optional

import yaml

from core.subagent import SubAgent, SubAgentResult
from core.router import ProviderRouter
from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

_DEFAULT_CONFIG = os.path.join(os.path.dirname(__file__), "..", "data", "pipelines.yaml")


@dataclass
class PipelineStageResult:
    stage_index: int
    persona: str
    output: str
    status: str
    error: str = ""
    tokens_used: int = 0


@dataclass
class PipelineResult:
    pipeline_name: str
    task: str
    stages: list[PipelineStageResult] = field(default_factory=list)
    status: str = "completed"  # completed | failed | partial

    @property
    def final_output(self) -> str:
        for s in reversed(self.stages):
            if s.status == "completed" and s.output:
                return s.output
        return ""

    def to_summary(self) -> str:
        lines = [f"Pipeline '{self.pipeline_name}' — {self.status}"]
        for s in self.stages:
            status_icon = "OK" if s.status == "completed" else "FAIL"
            lines.append(f"  Stage {s.stage_index + 1} [{s.persona}] {status_icon}: {s.output[:200]}" if s.output else
                         f"  Stage {s.stage_index + 1} [{s.persona}] {status_icon}: {s.error}")
        return "\n".join(lines)


class PipelineEngine:
    """Runs predefined sequential sub-agent pipelines from YAML config."""

    def __init__(
        self,
        router: ProviderRouter,
        tool_registry: ToolRegistry,
        config_path: str = _DEFAULT_CONFIG,
        on_event: Optional[Callable] = None,
        llm_gateway=None,
    ):
        self.router = router
        self.tools = tool_registry
        self.on_event = on_event
        self.llm_gateway = llm_gateway
        self._pipelines: dict[str, dict] = {}
        self._semaphore = asyncio.Semaphore(1)  # pipelines run sequentially per stage
        self._load(config_path)

    def _load(self, config_path: str):
        try:
            with open(config_path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            self._pipelines = data.get("pipelines", {})
            logger.info("Loaded %d pipelines from %s", len(self._pipelines), config_path)
        except FileNotFoundError:
            logger.warning("pipelines.yaml not found at %s", config_path)
        except Exception as e:
            logger.error("Failed to load pipelines.yaml: %s", e)

    def list_pipelines(self) -> list[dict]:
        return [
            {"name": name, "description": cfg.get("description", ""), "stages": len(cfg.get("stages", []))}
            for name, cfg in self._pipelines.items()
        ]

    async def execute(self, pipeline_name: str, task: str) -> PipelineResult:
        """Run a pipeline sequentially, each stage receives the previous output."""
        cfg = self._pipelines.get(pipeline_name)
        if not cfg:
            return PipelineResult(
                pipeline_name=pipeline_name,
                task=task,
                status="failed",
                stages=[PipelineStageResult(0, "none", "", "failed", f"Unknown pipeline: {pipeline_name}")],
            )

        stages_cfg = cfg.get("stages", [])
        result = PipelineResult(pipeline_name=pipeline_name, task=task)
        prev_output = ""

        for i, stage_def in enumerate(stages_cfg):
            persona = stage_def.get("persona", "default")
            template = stage_def.get("task_template", "{task}")
            task_text = template.format(task=task, prev_output=prev_output)

            agent = SubAgent(
                step_id=i,
                description=task_text,
                router=self.router,
                tool_registry=self.tools,
                semaphore=self._semaphore,
                llm_gateway=self.llm_gateway,
                on_event=self.on_event,
                persona=persona,
            )

            logger.info("Pipeline '%s' stage %d/%d [%s]", pipeline_name, i + 1, len(stages_cfg), persona)
            agent_result: SubAgentResult = await agent.execute()

            stage_result = PipelineStageResult(
                stage_index=i,
                persona=persona,
                output=agent_result.output,
                status=agent_result.status,
                error=agent_result.error,
                tokens_used=agent_result.tokens_used,
            )
            result.stages.append(stage_result)

            if agent_result.status in ("failed", "timeout"):
                result.status = "partial"
                logger.warning("Pipeline '%s' stage %d failed: %s", pipeline_name, i + 1, agent_result.error)
                # Continue with empty prev_output to allow remaining stages best-effort
                prev_output = ""
            else:
                prev_output = agent_result.output

        return result
