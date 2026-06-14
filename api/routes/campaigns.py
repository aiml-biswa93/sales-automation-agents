"""
Campaigns Router — Phase 1

A Campaign groups an ICP, a set of leads, and outreach settings.
Clients create a campaign once; agents keep filling it with leads.
"""

import uuid
from fastapi import APIRouter, HTTPException
from typing import List

from api.models.schemas import Campaign, CampaignCreate

router = APIRouter()

_campaigns_db: dict[str, Campaign] = {}


@router.post("", response_model=Campaign, status_code=201)
async def create_campaign(payload: CampaignCreate):
    """Create a new outreach campaign."""
    campaign = Campaign(
        id=str(uuid.uuid4()),
        name=payload.name,
        status="active",
    )
    _campaigns_db[campaign.id] = campaign
    return campaign


@router.get("", response_model=List[Campaign])
async def list_campaigns():
    return list(_campaigns_db.values())


@router.get("/{campaign_id}", response_model=Campaign)
async def get_campaign(campaign_id: str):
    campaign = _campaigns_db.get(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail=f"Campaign {campaign_id} not found")
    return campaign


@router.delete("/{campaign_id}", status_code=204)
async def delete_campaign(campaign_id: str):
    if campaign_id not in _campaigns_db:
        raise HTTPException(status_code=404, detail=f"Campaign {campaign_id} not found")
    del _campaigns_db[campaign_id]
