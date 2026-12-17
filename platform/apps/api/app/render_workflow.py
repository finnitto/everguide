"""Task registration for the optional staging Render Workflow."""
from render import Retry, TaskContext, Workflows

from app.render_directory_jobs import WORKFLOW_TIMEOUTS, run_from_render

app = Workflows()
no_retry = Retry(max_retries=0, wait_duration_ms=1000)


@app.task(plan="flex", timeout_seconds=WORKFLOW_TIMEOUTS["small"], retry=no_retry)
def directory_small(ctx: TaskContext, run_id: int):
    return run_from_render(run_id, "small", ctx.metadata.task_run_id)


@app.task(plan="2c-4g", timeout_seconds=WORKFLOW_TIMEOUTS["england"], retry=no_retry)
def directory_england(ctx: TaskContext, run_id: int):
    return run_from_render(run_id, "england", ctx.metadata.task_run_id)


if __name__ == "__main__":
    app.start()
