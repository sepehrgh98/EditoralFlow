from uuid import UUID, uuid4

from psycopg import AsyncConnection

from app.models.editor_decision import ApproveDecision, ClaimOverride
from app.models.fact_check import Claim, ClaimResult, Label, Verdict
from app.security.workspaces import WorkspaceScope, workspace_scope
from app.storage.reviews import ReviewRepository

DRAFT = "Statins cut heart deaths."


def result(claim_id: str, label: Label) -> ClaimResult:
    return ClaimResult(
        claim=Claim(id=claim_id, text=f"Claim {claim_id}.", source_sentence="Draft."),
        verdict=Verdict(label=label, explanation=""),
        retrieved_doc_ids=[],
        confidence=1.0,
    )


async def approve_as(repository: ReviewRepository, scope: WorkspaceScope | None) -> UUID:
    """Approve a new review, overriding one verdict and repeating another."""
    token = workspace_scope.set(scope)
    try:
        job = await repository.create_review(DRAFT)
        assert await repository.transition(job.id, expected="queued", status="waiting_for_editor")
        decision = ApproveDecision(
            action="approve",
            editor_name="Dana",
            overrides=[
                ClaimOverride(claim_id="c1", label="supported", reason="Newer source."),
                ClaimOverride(claim_id="c2", label="supported", reason="Agreed."),
            ],
        )
        claims = [result("c1", "contradicted"), result("c2", "supported")]
        assert await repository.record_decision(job.id, 1, decision, claims) is not None
    finally:
        workspace_scope.reset(token)
    return job.id


async def add_workspace(database_url: str, *, account: bool) -> WorkspaceScope:
    editor = uuid4() if account else None
    workspace = uuid4()
    async with await AsyncConnection.connect(database_url) as conn:
        if editor is not None:
            await conn.execute(
                "INSERT INTO editor_accounts (id, email) VALUES (%s, %s)",
                (editor, f"{editor}@example.test"),
            )
        await conn.execute(
            """
            INSERT INTO workspaces (id, token_hash, expires_at, editor_account_id)
            VALUES (%s, %s, 'infinity', %s)
            """,
            (workspace, str(workspace), editor),
        )
    return WorkspaceScope(workspace_id=workspace, editor_id=editor)
