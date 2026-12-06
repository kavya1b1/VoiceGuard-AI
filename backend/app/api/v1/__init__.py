"""API v1 router aggregation."""

from fastapi import APIRouter

from app.api.v1 import analytics, auth, conversations, policies, system

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(conversations.router)
api_router.include_router(policies.router)
api_router.include_router(analytics.router)
api_router.include_router(system.router)
