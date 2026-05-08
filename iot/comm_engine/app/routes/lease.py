from fastapi import APIRouter, HTTPException, status

from .. import schemas, services


router = APIRouter()


@router.post("/request", response_model=schemas.LeaseGrant | schemas.LeaseDeny)
async def request_lease(payload: schemas.LeaseRequest) -> schemas.LeaseGrant | schemas.LeaseDeny:
    granted, lease, ttl = await services.handle_lease_request(payload)
    if not granted or lease is None:
        retry_hint = max(ttl, 60) if ttl else 300
        return schemas.LeaseDeny(retry_hint_s=retry_hint)

    return schemas.LeaseGrant(status="granted", lease_id=lease.lease_id, ttl_s=ttl, manifest=lease.manifest)


@router.post("/complete", status_code=status.HTTP_202_ACCEPTED)
async def complete_lease(payload: schemas.LeaseComplete) -> dict[str, str]:
    success = await services.complete_lease(payload.lease_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lease not found")

    return {"status": "accepted"}
