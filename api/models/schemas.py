"""
Pydantic schemas — shared request/response models across all routes.
"""

from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List
from enum import Enum


class LeadStatus(str, Enum):
    NEW = "new"
    RESEARCHED = "researched"
    SCORED = "scored"
    OUTREACH_SENT = "outreach_sent"
    REPLIED = "replied"
    QUALIFIED = "qualified"
    DISQUALIFIED = "disqualified"


class ICPProfile(BaseModel):
    """Ideal Customer Profile — tells the Researcher agent who to look for."""
    industry: str = Field(..., example="SaaS")
    company_size_min: int = Field(10, example=10)
    company_size_max: int = Field(500, example=500)
    job_titles: List[str] = Field(..., example=["VP Sales", "Head of Growth"])
    geography: Optional[str] = Field(None, example="United States")
    keywords: Optional[List[str]] = Field(None, example=["outbound", "revenue operations"])


class Lead(BaseModel):
    """A single sales lead."""
    id: Optional[str] = None
    first_name: str
    last_name: str
    email: Optional[EmailStr] = None
    linkedin_url: Optional[str] = None
    company: str
    job_title: str
    company_size: Optional[int] = None
    industry: Optional[str] = None
    score: Optional[float] = Field(None, ge=0, le=100)
    status: LeadStatus = LeadStatus.NEW
    outreach_copy: Optional[str] = None
    notes: Optional[str] = None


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
