"""The assistant's own errors, each with a stable ``code`` for problem+json."""

from invana.backend.core.errors import Conflict, ValidationFailed


class AssistantNoLlm(ValidationFailed):
    """No LLM to think with: none picked and no ``assistant`` default, the one picked is off, or it is gone."""

    code = "assistant.no_llm"
    title = "No LLM for the assistant"


class AssistantLlmNoTools(ValidationFailed):
    """The LLM picked takes no tools, so it cannot read the Graph."""

    code = "assistant.llm_no_tools"
    title = "The LLM takes no tools"


class AssistantBusy(Conflict):
    """A turn is running or waiting for its person in this session; it ends, or is stopped, before the next."""

    code = "assistant.busy"
    title = "A turn is running"


class RequestDecided(Conflict):
    """A tool request already approved, denied or expired: it is decided once."""

    code = "request.decided"
    title = "The request is decided"


class AssistantBoardConversation(Conflict):
    """A turn on a board that is not the session's: each board has one conversation, and a session one board."""

    code = "assistant.board_conversation"
    title = "Another board's conversation"


class ProposalStale(Conflict):
    """A step no longer fits what it was proposed against; it is saved ``stale`` and nothing was applied."""

    code = "proposal.stale"
    title = "The step no longer fits"
