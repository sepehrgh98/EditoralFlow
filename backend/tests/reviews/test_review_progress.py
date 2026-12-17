"""Progress decisions from graph branches do not require a database."""

import asyncio

from app.models.progress import ReviewProgress
from app.workflows.progress import ReviewProgressReporter


async def test_parallel_sections_coalesce_and_new_versions_reset_progress() -> None:
    snapshots: list[tuple[int, ReviewProgress]] = []
    written = asyncio.Event()

    async def save(version: int, progress: ReviewProgress) -> bool:
        snapshots.append((version, progress))
        written.set()
        return True

    reporter = ReviewProgressReporter(1, None, save, interval=0.01)
    writer = asyncio.create_task(reporter.run())
    try:
        reporter.start_section(1, "grammar")
        reporter.start_section(1, "style")
        reporter.finish_section(1, "grammar")
        reporter.start_claims(1, 3)
        reporter.finish_claim(1, "c2")
        reporter.start_claims(0, 10)
        reporter.finish_claim(1, "c2")
        reporter.finish_claim(1, "c1")
        async with asyncio.timeout(2):
            await written.wait()
        [snapshot] = snapshots
        assert snapshot[1] == {
            "grammar": {"stage": "grammar", "label": "Grammar complete", "done": 1, "total": 1},
            "style": {"stage": "style", "label": "Checking house style", "done": 0, "total": 1},
            "fact_check": {
                "stage": "fact_check",
                "label": "Checking claim 3 of 3",
                "done": 2,
                "total": 3,
            },
        }

        written.clear()
        reporter.start_section(2, "grammar")
        reporter.finish_section(1, "style", failed=True)
        reporter.finish_claim(1, "c3")
        reporter.start_claims(2, 0)
        reporter.finish_section(2, "fact_check")
        async with asyncio.timeout(2):
            await written.wait()
        version, sections = snapshots[1]
        assert version == 2
        assert set(sections) == {"grammar", "fact_check"}
        assert sections["fact_check"]["label"] == "No claims to check"
    finally:
        writer.cancel()
        await asyncio.gather(writer, return_exceptions=True)
