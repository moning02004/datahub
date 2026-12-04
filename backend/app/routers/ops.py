"""작업 진행 단계 조회 (services/progress.py). 화면이 생성 요청을 기다리는 동안 폴링한다."""

from fastapi import APIRouter, HTTPException

from ..schemas import OpProgressOut
from ..services import progress

router = APIRouter(prefix="/ops", tags=["ops"])


@router.get("/{op_id}", response_model=OpProgressOut)
async def get_op(op_id: str):
    op = progress.get(op_id)
    if not op:
        raise HTTPException(404, "진행 중인 작업이 아니에요")
    return op.view()
