"""Pipeline tool — LLM interface to pipeline engine."""

import logging

logger = logging.getLogger(__name__)

_pipeline_engine = None


def set_pipeline_engine(engine):
    global _pipeline_engine
    _pipeline_engine = engine


async def run_pipeline(name: str, task: str) -> str:
    """Run a predefined agent pipeline by name."""
    if _pipeline_engine is None:
        return "Error: pipeline engine not initialized"
    result = await _pipeline_engine.execute(name, task)
    return result.to_summary()


async def list_pipelines() -> str:
    """List all available agent pipelines."""
    if _pipeline_engine is None:
        return "Error: pipeline engine not initialized"
    pipelines = _pipeline_engine.list_pipelines()
    if not pipelines:
        return "No pipelines configured"
    lines = ["Available pipelines:"]
    for p in pipelines:
        lines.append(f"  {p['name']}: {p['description']} ({p['stages']} stages)")
    return "\n".join(lines)


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "run_pipeline",
            "description": (
                "Run a predefined sequential agent pipeline. Each stage passes its output to the next.\n"
                "Pipelines: 'feature' (research→implement→review), 'debug' (investigate→fix→verify), "
                "'review' (correctness + security review).\n"
                "Use list_pipelines to see all available pipelines."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Pipeline name (e.g. 'feature', 'debug', 'review')",
                    },
                    "task": {
                        "type": "string",
                        "description": "Task description passed to the pipeline",
                    },
                },
                "required": ["name", "task"],
            },
            "func": run_pipeline,
        },
        {
            "name": "list_pipelines",
            "description": "List all available agent pipelines with descriptions.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
            "func": list_pipelines,
        },
    ]
