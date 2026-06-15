"""
Pydantic v2 schemas — shared request/response models across all routes.

Key Pydantic v2 patterns used here:
  - Field(default_factory=...)  → generates fresh values per instance (UUIDs, timestamps)
  - model_validator(mode='before') → cross-field validation before type coercion
  - field_validator           → per-field post-processing
  - model_dump() / model_dump_json() → serialization (replaces v1 .dict() / .json())
  - ConfigDict                → replaces v1 class Config
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


# ── State machine ────────────────────────────────────────────────────────────
class LeadStatus(str, Enum):
    """
    Every Lead travels this pipeline left → right.
    Agents only advance status — they never go backward.

    new → researched → scored → outreach_sent → replied → qualified
                                              ↘ disqualified
    """
    NEW           = "new"
    RESEARCHED    = "researched"
    SCORED        = "scored"
    OUTREACH_SENT = "outreach_sent"
    REPLIED       = "replied"
    QUALIFIED     = "qualified"
    DISQUALIFIED  = "disqualified"


# ── Ideal Customer Profile ────────────────────────────────────────────────────
class ICPProfile(BaseModel):
    """
    Tells the Researcher agent *who* to look for.
    All fields become the Proxycurl search query.
    """
    model_config = ConfigDict(
        json_schema_extra={               # shown in /docs as a live example
            "example": {
                "industry": "SaaS",
                "company_size_min": 10,
                "company_size_max": 500,
                "job_titles": ["VP Sales", "Head of Revenue", "CRO"],
                "geography": ["United States", "Canada"],
                "keywords": ["outbound", "pipeline", "B2B"]
            }
        }
    )

    industry:          str            = Field(...,  description="Target industry (e.g. 'SaaS', 'FinTech')")
    company_size_min:  int            = Field(10,   ge=1,    description="Minimum headcount")
    company_size_max:  int            = Field(500,  ge=1,    description="Maximum headcount")
    job_titles:        List[str]      = Field(...,  min_length=1, description="Target job titles")
    geography:         List[str]      = Field(default_factory=list, description="Countries or regions")
    keywords:          List[str]      = Field(default_factory=list, description="Must-have keywords in profile")

    @model_validator(mode="after")
    def size_range_must_be_valid(self) -> ICPProfile:
        """company_size_min must be ≤ company_size_max."""
        if self.company_size_min > self.company_size_max:
            raise ValueError(
                f"company_size_min ({self.company_size_min}) "
                f"cannot exceed company_size_max ({self.company_size_max})"
            )
        return self

    @field_validator("job_titles", "geography", "keywords", mode="before")
    @classmethod
    def coerce_string_to_list(cls, v):
        """Accept a bare string where a list is expected — forgiving API."""
        if isinstance(v, str):
            return [v]
        return v


# ── Lead ──────────────────────────────────────────────────────────────────────
class Lead(BaseModel):
    """
    A single sales prospect.
    Created by the Researcher, scored by the Scorer,
    contacted by the Outreach agent, tracked by Engagement.
    """
    model_config = ConfigDict(use_enum_values=True)   # serialize enums as strings

    # identity — auto-generated if omitted
    id:           str       = Field(default_factory=lambda: str(uuid.uuid4()))
    created_at:   datetime  = Field(default_factory=lambda: datetime.now(timezone.utc))

    # core fields
    first_name:   str
    last_name:    str
    email:        Optional[EmailStr] = None           # verified by Proxycurl
    linkedin_url: Optional[str]      = None
    company:      str
    job_title:    str
    company_size: Optional[int]      = None
    industry:     Optional[str]      = None

    # enrichment — filled in by agents
    score:           Optional[float]  = Field(None, ge=0, le=100)
    status:          LeadStatus       = LeadStatus.NEW
    outreach_copy:   Optional[str]    = None          # email body written by Outreach agent
    dm_copy:         Optional[str]    = None          # LinkedIn DM written by Outreach agent
    gmail_thread_id: Optional[str]    = None          # set when Gmail draft is created
    notes:           Optional[str]    = None

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


class LeadResearchRequest(BaseModel):
    """Kick off a lead research run."""
    icp: ICPProfile
    max_leads: int = Field(50, ge=1, le=500)
    campaign_id: Optional[str] = None


class LeadResearchResponse(BaseModel):
    run_id: str
    status: str
    message: str


class CampaignCreate(BaseModel):
    name: str
    icp: ICPProfile
    email_template: Optional[str] = None
    max_leads: int = Field(100, ge=1, le=1000)


class Campaign(BaseModel):
    id: str
    name: str
    status: str
    leads_found: int = 0
    leads_outreached: int = 0
    replies: int = 0
