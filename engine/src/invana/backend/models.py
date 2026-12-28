"""Every model, imported in one place so Alembic sees the whole schema.

A new model module is added here in the same change that creates it.
"""

from invana.backend.access.auth.api_key import ApiKey
from invana.backend.access.auth.mcp_calls import McpCall
from invana.backend.access.auth.tokens import RefreshToken
from invana.backend.access.identity.models import User
from invana.backend.access.record.recorder import AccessEvent
from invana.backend.ai.agents import Agent
from invana.backend.ai.preferences import AssistantPreferences
from invana.backend.ai.proposals import Proposal, ProposalStep
from invana.backend.ai.sessions import Session, Turn
from invana.backend.ai.tools.requests import ToolRequest
from invana.backend.boards.models import Board, BoardLastRead
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.sources.llm.access import LlmDefault
from invana.backend.connectors.sources.tools.sign_in import OAuthClient, OAuthPending
from invana.backend.connectors.storage import StorageSetting
from invana.backend.graphdata.loads import Load, LoadChange, LoadRecord, LoadRefusal
from invana.backend.graphs.graphs import Graph
from invana.backend.home.places import UserPlace
from invana.backend.ontology.conformance import Conformance
from invana.backend.ontology.icons import TypeIcon
from invana.backend.ontology.models.base import EdgeType, Model, ModelVersion, NodeType
from invana.backend.ontology.models.changes import DraftChange
from invana.backend.ontology.queryplan.log import QueryRun
from invana.backend.ontology.scope.fields import WorldField
from invana.backend.ontology.scope.world import World, WorldHiddenType, WorldLoss, WorldModel
from invana.backend.ontology.stitches import Stitch
from invana.backend.policies.models import (
    AccessPolicy,
    InstallKey,
    PolicyAttachment,
    PolicyField,
    PolicyModel,
    PolicyPath,
    PolicyRecords,
    PolicyTool,
    PrivateNetwork,
    RunStep,
    StandIn,
    StepField,
    StepFieldDaily,
    StepText,
)

__all__ = [
    "AccessEvent",
    "AccessPolicy",
    "Agent",
    "ApiKey",
    "AssistantPreferences",
    "Board",
    "BoardLastRead",
    "Conformance",
    "Connection",
    "DraftChange",
    "EdgeType",
    "Graph",
    "InstallKey",
    "LlmDefault",
    "Load",
    "LoadChange",
    "LoadRecord",
    "LoadRefusal",
    "McpCall",
    "Model",
    "ModelVersion",
    "NodeType",
    "OAuthClient",
    "OAuthPending",
    "PolicyAttachment",
    "PolicyField",
    "PolicyModel",
    "PolicyPath",
    "PolicyRecords",
    "PolicyTool",
    "PrivateNetwork",
    "Proposal",
    "ProposalStep",
    "QueryRun",
    "RefreshToken",
    "RunStep",
    "Session",
    "StandIn",
    "StepField",
    "StepFieldDaily",
    "StepText",
    "Stitch",
    "StorageSetting",
    "ToolRequest",
    "Turn",
    "TypeIcon",
    "User",
    "UserPlace",
    "World",
    "WorldField",
    "WorldHiddenType",
    "WorldLoss",
    "WorldModel",
]
