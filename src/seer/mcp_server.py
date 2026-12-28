"""MCP server: Seer's lessons and answers as tools for other agents (and for Claude Code).

    seer mcp                                   # stdio
    seer mcp --transport http --port 8105      # streamable HTTP
"""

from __future__ import annotations

from typing import Any

from .service import SeerService

INSTRUCTIONS = """Seer is the reasoning layer and the memory of lessons learned in an operations center. Use
search_lessons before diagnosing something, add_lesson when a case teaches something worth remembering (a cause, a
fix, what to check first), which a person then accepts or declines, and ask for an answer that cites lessons. For a
number, such as a decline, a machine against its curve or a remaining life, use list_methods and run_method instead
of working it out. Seer never acts on equipment."""


def build_server(svc: SeerService) -> Any:
    from fastmcp import FastMCP

    mcp = FastMCP(name="seer", instructions=INSTRUCTIONS)

    @mcp.tool
    async def list_projects() -> list[dict[str, Any]]:
        """The projects Seer has answers and lessons of: the namespace in Lattice (name), its sites, and whether it is an exercise
        (not real)."""
        return await svc.projects_listed()

    @mcp.tool
    async def ask(question: str, entities: list[str] | None = None, case_id: str | None = None,
                  project: str | None = None) -> dict[str, Any]:
        """Answer a question from Seer's lessons and its model. entities are Lattice ids. project, from list_projects, is for a
        question about no entity or case."""
        ans = await svc.ask(question, entities=entities, case_id=case_id, asked_by="mcp", project=project)
        return ans.model_dump(mode="json")

    @mcp.tool
    async def draft_alarm(text: str) -> dict[str, Any]:
        """Turn a sentence such as "tell me if the garage is open for an hour" into a draft alarm in Sigint. The result lists
        what is missing or guessed. A draft watches nothing until a person has checked it and turned it on, which no agent can."""
        return (await svc.draft_alarm(text)).model_dump(mode="json")

    @mcp.tool
    async def draft_process(process: str, text: str) -> dict[str, Any]:
        """Turn a sentence such as "after triage, have ops check the house within 30 minutes" into a draft change to a process in
        Dispatch. The result lists what is missing or guessed. No case follows a draft until a person has checked it and turned
        it on, which no agent can."""
        return (await svc.draft_process(process, text)).model_dump(mode="json")

    @mcp.tool
    async def investigate_case(case_id: str) -> dict[str, Any]:
        """Look into a Dispatch case: what changed before it, what is happening around it, earlier cases and what was
        decided on them, and what could have
        caused it, each cause with its evidence. Advice only; it changes nothing."""
        return (await svc.investigate(case_id, asked_by="mcp")).model_dump(mode="json")

    @mcp.tool
    def case_investigations(case_id: str) -> list[dict[str, Any]]:
        """What Seer already found about a case, newest first."""
        return [i.model_dump(mode="json") for i in svc.investigations(case_id)]

    @mcp.tool
    async def list_methods(project: str | None = None) -> list[dict[str, Any]]:
        """The calculations Seer can run: the practice each follows, when it holds, its inputs as a JSON Schema, an example.
        Give the project from list_projects that the work is in, to see only those that are of use there."""
        return await svc.methods_listed(project)

    @mcp.tool
    async def run_method(name: str, inputs: dict[str, Any], project: str | None = None) -> dict[str, Any]:
        """Run a calculation from list_methods. The result has its range, how it was worked out and what from. One that can't
        answer says what is missing, in refused and says: don't estimate instead."""
        return (await svc.run_method(name, inputs, project)).model_dump(mode="json")

    @mcp.tool
    async def search_lessons(query: str, entities: list[str] | None = None, limit: int = 5,
                             project: str | None = None) -> list[dict[str, Any]]:
        """Lessons that bear on a question, best first, optionally only of one project from list_projects."""
        its = await svc.projects.where(project) if project else ("1 = 1", [])
        return [x.model_dump(mode="json") for x in svc.knowledge.search(query, entities=entities, limit=limit, where=its)]

    @mcp.tool
    async def lessons_for_case(case_id: str, limit: int = 5) -> list[dict[str, Any]]:
        """What earlier cases taught that bears on a Dispatch case, best first, each with why it was picked."""
        return [x.model_dump(mode="json") for x in await svc.lessons_for(case_id, limit)]

    @mcp.tool
    async def options_for_case(case_id: str) -> dict[str, Any]:
        """What each option at the open step of a Dispatch case is expected to cost, with what is lost until it works, from the
        site's own estimates. It counts money only, and a person decides."""
        return (await svc.options_for(case_id)).model_dump(mode="json")

    @mcp.tool
    async def draft_lesson(case_id: str) -> dict[str, Any]:
        """Draft what a closed Dispatch case taught, each part with its evidence. It counts in no answer until a person
        accepts it, which no agent can. state is nothing when there is no lesson in the case."""
        return (await svc.lesson_drafts.draft(case_id, asked_by="agent:mcp")).model_dump(mode="json")

    @mcp.tool
    async def lesson_drafts(project: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """Drafts of lessons that wait for a person, newest first. They aren't lessons yet: don't rely on them."""
        its = await svc.projects.where(project) if project else ("1 = 1", [])
        return [d.model_dump(mode="json") for d in svc.lesson_drafts.all(limit=limit, where=its)]

    @mcp.tool
    def get_knowledge(entity: str) -> dict[str, Any] | None:
        """What is known about a thing as it stands now, by its Lattice id: statements a person accepted, each with its
        evidence. One with doubts rests on something that no longer holds. Null when there is no page yet."""
        page = svc.pages.find(entity)
        return page.model_dump(mode="json") if page else None

    @mcp.tool
    async def draft_knowledge(entity: str) -> dict[str, Any]:
        """Draft what is known about a thing from its lessons, cases and documents. It counts in no answer until a person
        accepts it, which no agent can."""
        return (await svc.pages.draft(entity, asked_by="agent:mcp")).model_dump(mode="json")

    @mcp.tool
    def add_lesson(title: str, body: str, tags: list[str] | None = None, entities: list[str] | None = None,
                   origin: str | None = None, source: str | None = None) -> dict[str, Any]:
        """Say what you learned, for a person to accept. It is a draft until then, and counts in no answer. origin is where it
        came from, such as a Dispatch case id. source is its old name."""
        draft = svc.lesson_drafts.said(title, body, tags=tags or [], entities=entities or [], origin=origin or source,
                                       by="agent:mcp")  # fmt: skip
        return draft.model_dump(mode="json")

    @mcp.tool
    def get_lesson(lesson_id: str) -> dict[str, Any]:
        """One lesson."""
        return svc.knowledge.get(lesson_id).model_dump(mode="json")

    return mcp
