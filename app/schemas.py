"""Request/response models."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

Status = Literal["not_started", "in_progress", "blocked", "done"]
STATUSES = ("not_started", "in_progress", "blocked", "done")


class RegisterRequest(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: int
    email: str
    name: str


class AuthResponse(BaseModel):
    token: str
    user: UserOut


class _Titled(BaseModel):
    @field_validator("title", mode="before", check_fields=False)
    @classmethod
    def _strip_title(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class GoalCreate(_Titled):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    target_date: Optional[str] = None
    status: Status = "not_started"


class GoalUpdate(_Titled):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    target_date: Optional[str] = None
    status: Optional[Status] = None
    position: Optional[int] = None


class MilestoneCreate(_Titled):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    due_date: Optional[str] = None
    status: Status = "not_started"


class MilestoneUpdate(_Titled):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    due_date: Optional[str] = None
    status: Optional[Status] = None
    position: Optional[int] = None


class StepCreate(_Titled):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    status: Status = "not_started"


class StepUpdate(_Titled):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    status: Optional[Status] = None
    position: Optional[int] = None


class StepOut(BaseModel):
    id: int
    milestone_id: int
    title: str
    description: str
    status: str
    position: int


class MilestoneOut(BaseModel):
    id: int
    goal_id: int
    title: str
    description: str
    status: str
    due_date: Optional[str]
    position: int
    steps: List[StepOut] = []


class GoalOut(BaseModel):
    id: int
    title: str
    description: str
    status: str
    target_date: Optional[str]
    position: int
    milestone_count: int = 0
    step_count: int = 0
    done_step_count: int = 0
    progress: int = 0
    milestones: List[MilestoneOut] = []


# --- Agent payloads ---------------------------------------------------------


class AgentStatus(BaseModel):
    ai_enabled: bool
    model: str
    agents: List[dict]


class PlanRequest(BaseModel):
    goal_id: int
    notes: str = ""
    milestone_count: int = Field(default=4, ge=2, le=8)


class PlannedStep(_Titled):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""


class PlannedMilestone(_Titled):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    steps: List[PlannedStep] = []


class PlanResponse(BaseModel):
    source: str
    rationale: str = ""
    milestones: List[PlannedMilestone] = []


class PlanApplyRequest(BaseModel):
    goal_id: int
    milestones: List[PlannedMilestone]


class BreakdownRequest(BaseModel):
    milestone_id: int
    notes: str = ""
    step_count: int = Field(default=4, ge=2, le=10)


class BreakdownResponse(BaseModel):
    source: str
    rationale: str = ""
    steps: List[PlannedStep] = []


class BreakdownApplyRequest(BaseModel):
    milestone_id: int
    steps: List[PlannedStep]


class CoachRequest(BaseModel):
    goal_id: int
    question: str = ""


class NextAction(BaseModel):
    title: str
    why: str = ""


class CoachResponse(BaseModel):
    source: str
    summary: str = ""
    risks: List[str] = []
    next_actions: List[NextAction] = []

# --- Mind maps --------------------------------------------------------------

EntityType = Literal["goal", "milestone", "step"]
NodeColor = Literal["slate", "accent", "green", "blue", "amber"]

MAX_NODES = 300
MAX_EDGES = 600


class MindMapNode(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    text: str = Field(default="", max_length=200)
    x: float = Field(ge=-20000, le=20000)
    y: float = Field(ge=-20000, le=20000)
    color: NodeColor = "slate"

    @field_validator("text", mode="before")
    @classmethod
    def _clean_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class MindMapEdge(BaseModel):
    # "from" is a Python keyword, so the wire format uses source/target.
    source: str = Field(min_length=1, max_length=40)
    target: str = Field(min_length=1, max_length=40)


class MindMapCanvas(BaseModel):
    nodes: List[MindMapNode] = []
    edges: List[MindMapEdge] = []

    @model_validator(mode="after")
    def _check_graph(self) -> "MindMapCanvas":
        if len(self.nodes) > MAX_NODES:
            raise ValueError(f"a mind map can hold at most {MAX_NODES} nodes")
        if len(self.edges) > MAX_EDGES:
            raise ValueError(f"a mind map can hold at most {MAX_EDGES} connections")

        ids = [node.id for node in self.nodes]
        if len(set(ids)) != len(ids):
            raise ValueError("node ids must be unique")

        known = set(ids)
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError("every connection must join two existing nodes")
            if edge.source == edge.target:
                raise ValueError("a node cannot connect to itself")
        return self


class MindMapSave(BaseModel):
    title: str = Field(default="", max_length=200)
    canvas: MindMapCanvas


class MindMapOut(BaseModel):
    entity_type: str
    entity_id: int
    entity_title: str = ""
    title: str = ""
    canvas: MindMapCanvas
    updated_at: str = ""


class MindMapSummary(BaseModel):
    entity_type: str
    entity_id: int
    title: str = ""
    node_count: int = 0
    updated_at: str = ""
