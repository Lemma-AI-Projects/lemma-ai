"""Course library reads (syllabus, knowledge map) and course deletion.

Not yours, not there and deleted all answer 404 course_not_found on reads. A
course whose map or syllabus is not written yet answers 200 with empty
content. Deleting withdraws the course's unfinished schedule tasks in the
same transaction; deleting again answers 204 too.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db
from core.errors import BusinessError
from core.security import CurrentUser, get_current_user
from schemas.course import KnowledgeMapOut, SyllabusOut
from services import course_deletion, course_library

router = APIRouter(prefix="/courses", tags=["courses"])

_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="course_not_found")


@router.get("/{course_id}/syllabus", response_model=SyllabusOut)
async def get_syllabus(
    course_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SyllabusOut:
    syllabus = await course_library.get_syllabus(
        db, user_id=current_user.id, course_id=course_id, include_deleted=False
    )
    if syllabus is None:
        raise _NOT_FOUND
    return SyllabusOut.model_validate(syllabus)


@router.get("/{course_id}/knowledge-map", response_model=KnowledgeMapOut)
async def get_knowledge_map(
    course_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeMapOut:
    knowledge_map = await course_library.get_knowledge_map(
        db, user_id=current_user.id, course_id=course_id, include_deleted=False
    )
    if knowledge_map is None:
        raise _NOT_FOUND
    return KnowledgeMapOut.model_validate(knowledge_map)


@router.delete("/{course_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_course(
    course_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    try:
        await course_deletion.delete_course(db, user_id=current_user.id, course_id=course_id)
    except BusinessError as error:
        raise HTTPException(status_code=error.status_code, detail=error.code) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
