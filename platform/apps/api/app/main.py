from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from redis import Redis
from app.config import settings
from app.database import database_is_ready
from app.routers.providers import router as directory_router
from app.routers.companies_house import router as companies_house_router
from app.routers.company_websites import router as company_websites_router
from app.routers.identity_review import router as identity_review_router
from app.routers.overture import router as overture_router
from app.routers.discovery import router as discovery_router
from app.routers.website_discovery import router as website_discovery_router
from app.routers.evidence import router as evidence_router
from app.routers.enrichment import router as enrichment_router
from app.routers.provider_access import router as provider_access_router
from app.routers.council_venues import router as council_venue_router

app = FastAPI(title=settings.app_name, version=settings.app_version, description="Everguide directory and provider management API")
app.add_middleware(CORSMiddleware, allow_origins=[origin.strip() for origin in settings.cors_allowed_origins.split(",") if origin.strip()], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(directory_router)
app.include_router(companies_house_router)
app.include_router(company_websites_router)
app.include_router(identity_review_router)
app.include_router(overture_router)
app.include_router(discovery_router)
app.include_router(website_discovery_router)
app.include_router(evidence_router)
app.include_router(enrichment_router)
app.include_router(provider_access_router)
app.include_router(council_venue_router)

@app.get("/health", tags=["health"])
def health(): return {"status":"ok","service":"everguide-api","version":settings.app_version}

@app.get("/health/ready", tags=["health"])
def readiness():
    try:
        database_is_ready(); Redis.from_url(settings.redis_url,socket_connect_timeout=2).ping()
    except Exception as exc: raise HTTPException(status_code=503,detail=f"Dependency not ready: {type(exc).__name__}")
    return {"status":"ready","database":"connected","postgis":"available","redis":"connected"}

@app.get("/api/v1")
def api_root(): return {"name":settings.app_name,"version":settings.app_version,"message":"Everguide core directory API is running."}
