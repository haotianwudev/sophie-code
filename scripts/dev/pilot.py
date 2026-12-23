"""Drive the real SOPHIE TUI on the real model, headlessly, and save screenshots.

    uv run python scripts/dev/pilot.py OUTDIR WORKSPACE "prompt" [--plan] [--approve y|a|n]

Approvals are answered with --approve (default y); in plan mode the plan itself is approved with
"a" so the work runs. Screenshots: OUTDIR/thinking.svg (first thinking block), OUTDIR/plan.svg (when
a plan is up), OUTDIR/end.svg. Turn them into PNG with headless Chrome to look at them:
    chrome --headless=new --screenshot=end.png --window-size=1500,1150 file:///OUTDIR/end.svg
Uses an isolated SOPHIE_HOME under OUTDIR, so it never touches the real threads or memory.
"""

import argparse
import asyncio
from pathlib import Path

from sophie_code.core.agent import build_agent
from sophie_code.config import Settings
from sophie_code.core.threads import checkpointer_for
from sophie_code.ui.app import SophieApp, Thinking


async def main(a) -> None:
    out, ws = Path(a.outdir), Path(a.workspace)
    out.mkdir(parents=True, exist_ok=True)
    s = Settings(home=out / "home")
    cp = checkpointer_for(s.threads_db)
    app = SophieApp(build_agent(s, cwd=ws, checkpointer=cp), cp)
    async with app.run_test(size=(120, 48)) as pilot:
        app.query_one("#prompt").value = ("/plan " if a.plan else "") + a.prompt
        await pilot.press("enter")
        shot_thinking = False
        for i in range(int(a.timeout / 0.2)):
            await pilot.pause(0.2)
            if not shot_thinking and app.query(Thinking):
                await pilot.pause(1.0)
                app.save_screenshot(str(out / "thinking.svg"))
                shot_thinking = True
            if app.pending is not None:
                names = [r["name"] for r in app.pending["action_requests"]]
                if "exit_plan_mode" in names:
                    app.save_screenshot(str(out / "plan.svg"))
                    await pilot.press("a")
                else:
                    await pilot.press(a.approve)
            elif not app.running and i > 5:
                break
        await pilot.pause(0.5)
        app.save_screenshot(str(out / "end.svg"))
        print(f"mode={app.mode} tokens={app.tokens} thinking_blocks={len(app.query(Thinking))}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("outdir")
    p.add_argument("workspace")
    p.add_argument("prompt")
    p.add_argument("--plan", action="store_true")
    p.add_argument("--approve", default="y", choices=("y", "a", "n"))
    p.add_argument("--timeout", type=float, default=300)
    asyncio.run(main(p.parse_args()))
