"""记忆端点：推荐记录清除只影响当前登录用户"""

from sqlalchemy import delete, select

from app.database.models import RecommendationRecord, User
from app.database.session import async_session


async def _user_id(username: str) -> int:
    """用户标识信息"""
    async with async_session() as session:
        user_id = await session.scalar(select(User.id).where(User.username == username))
    assert user_id is not None, f"测试用户 {username} 不存在"
    return user_id


async def _add_record(user_id: int, title: str) -> None:
    """add记录信息

    Args:
        user_id: 整数结果
        title: 文本结果
    """
    async with async_session() as session:
        session.add(
            RecommendationRecord(
                user_id=user_id,
                query_context="test_memory",
                keywords_used=[title],
                recommended_books=[{"title": title}],
                accepted=None,
            )
        )
        await session.commit()


def test_clear_recommendations_requires_login(client):
    """测试清空recommendationsrequires登录信息"""
    response = client.delete("/api/v1/memory/recommendations")
    assert response.status_code == 401


async def test_student_clears_only_own_recommendations(client, student):
    """测试学生clearsownrecommendations信息

    Args:
        client: 客户端参数
        student: 学生参数
    """
    student_id = await _user_id("student1")
    admin_id = await _user_id("admin")
    await _add_record(student_id, "学生测试书")
    await _add_record(admin_id, "管理员测试书")
    try:
        response = client.delete("/api/v1/memory/recommendations", headers=student)
        assert response.status_code == 200
        assert response.json()["deleted"] >= 1

        async with async_session() as session:
            student_records = (
                await session.scalars(
                    select(RecommendationRecord).where(RecommendationRecord.user_id == student_id)
                )
            ).all()
            admin_records = (
                await session.scalars(
                    select(RecommendationRecord).where(
                        RecommendationRecord.user_id == admin_id,
                        RecommendationRecord.query_context == "test_memory",
                    )
                )
            ).all()
        assert student_records == []
        assert len(admin_records) == 1, "清除接口不能删掉其他用户的推荐记录"
    finally:
        async with async_session() as session:
            await session.execute(
                delete(RecommendationRecord).where(
                    RecommendationRecord.user_id.in_([student_id, admin_id]),
                    RecommendationRecord.query_context == "test_memory",
                )
            )
            await session.commit()
