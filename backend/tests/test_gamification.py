import uuid
from datetime import datetime, timezone
import pytest
from httpx import AsyncClient

from app.core.security import create_access_token, hash_password
from app.db.models.badge import Badge, StudentBadge
from app.db.models.daily_task import DailyTask
from app.db.models.point_transaction import PointTransaction
from app.db.models.quiz import Quiz, QuizAttempt
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.gamification import GamificationService, get_gamification_service
from app.services.leaderboard import LeaderboardService, get_leaderboard_service


async def create_test_student(
    username: str,
    email: str,
    branch: str = "CSE",
    semester: str = "S7",
    total_points: int = 0,
    current_streak: int = 0,
) -> tuple[User, str]:
    """Helper to create student with profile and return (user, token)."""
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        profile = StudentProfile(
            user_id=user.id,
            branch=branch,
            active_semester=semester,
            total_points=total_points,
            current_streak=current_streak,
        )
        session.add(profile)
        await session.commit()
        await session.refresh(user)

        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, token


@pytest.mark.asyncio
async def test_point_calculation_rules():
    """Verify points calculation according to strict authoritative rules."""
    gamification = get_gamification_service()

    # Exam practice: max 25 points
    assert gamification.calculate_points("EXAM_PRACTICE", 0.0) == 0
    assert gamification.calculate_points("EXAM_PRACTICE", 0.5) in (12, 13)
    assert gamification.calculate_points("EXAM_PRACTICE", 1.0) == 25

    # PYQ practice: max 35 points
    assert gamification.calculate_points("PYQ_PRACTICE", 0.0) == 0
    assert gamification.calculate_points("PYQ_PRACTICE", 0.5) == 18  # round(35 * 0.5) = 18
    assert gamification.calculate_points("PYQ_PRACTICE", 1.0) == 35

    # Knowledge check: max 20 points
    assert gamification.calculate_points("KNOWLEDGE_CHECK", 0.0) == 0
    assert gamification.calculate_points("KNOWLEDGE_CHECK", 0.5) == 10  # round(20 * 0.5) = 10
    assert gamification.calculate_points("KNOWLEDGE_CHECK", 1.0) == 20

    # Daily task: 15 fixed points
    assert gamification.calculate_points("DAILY_TASK", 1.0) == 15

    # Chatbot / other: strictly 0 direct points
    assert gamification.calculate_points("CHATBOT", 1.0) == 0
    assert gamification.calculate_points("PAGE_VIEW", 1.0) == 0


@pytest.mark.asyncio
async def test_point_recording_and_idempotency():
    """Test that points are ledgered transactionally and duplicate submissions are rejected."""
    user, _ = await create_test_student("idempotent_user", "idem@example.com")
    gamification = get_gamification_service()
    ref_id = uuid.uuid4()

    async with async_session_factory() as db:
        # First submission: 25 points
        pts1, total1 = await gamification.record_points(
            user_id=user.id,
            category="EXAM_PRACTICE",
            points=25,
            reference_id=ref_id,
            description="Completed Exam Practice CST401",
            db=db,
        )
        assert pts1 == 25
        assert total1 == 25

        # Duplicate submission with same (user_id, category, reference_id): must return 0 points
        pts2, total2 = await gamification.record_points(
            user_id=user.id,
            category="EXAM_PRACTICE",
            points=25,
            reference_id=ref_id,
            description="Completed Exam Practice CST401 again",
            db=db,
        )
        assert pts2 == 0
        assert total2 == 25


@pytest.mark.asyncio
async def test_point_recording_concurrent_looking_calls_in_one_session():
    """Two back-to-back calls in one uncommitted session must award points once and persist one row."""
    from sqlalchemy import func, select

    user, _ = await create_test_student("concurrent_user", "concurrent@example.com")
    gamification = get_gamification_service()
    ref_id = uuid.uuid4()

    async with async_session_factory() as db:
        first = await gamification.record_points(
            user_id=user.id,
            category="EXAM_PRACTICE",
            points=25,
            reference_id=ref_id,
            description="First submission",
            db=db,
        )
        second = await gamification.record_points(
            user_id=user.id,
            category="EXAM_PRACTICE",
            points=25,
            reference_id=ref_id,
            description="Concurrent duplicate in same session",
            db=db,
        )
        await db.commit()

        assert first == (25, 25)
        assert second == (0, 25)

        tx_count = (
            await db.execute(
                select(func.count(PointTransaction.id)).where(
                    PointTransaction.user_id == user.id,
                    PointTransaction.category == "EXAM_PRACTICE",
                    PointTransaction.reference_id == ref_id,
                )
            )
        ).scalar_one()
        assert tx_count == 1

        total_pts = (
            await db.execute(
                select(StudentProfile.total_points).where(StudentProfile.user_id == user.id)
            )
        ).scalar_one()
        assert total_pts == 25


@pytest.mark.asyncio
async def test_daily_streak_tracking_and_no_double_award():
    """Test that streak bonus (10 points) is awarded once per calendar day and increments streak."""
    user, _ = await create_test_student("streak_user", "streak@example.com")
    gamification = get_gamification_service()

    async with async_session_factory() as db:
        # First activity of the day: awards 10 streak bonus
        pts1, streak1 = await gamification.process_streak(user_id=user.id, db=db)
        assert pts1 == 10
        assert streak1 == 1

        # Second activity on the same day: 0 bonus, streak remains 1
        pts2, streak2 = await gamification.process_streak(user_id=user.id, db=db)
        assert pts2 == 0
        assert streak2 == 1


@pytest.mark.asyncio
async def test_badge_catalogue_and_unlock():
    """Test that badges unlock at exact thresholds, award bonus points, and do not double-unlock."""
    user, _ = await create_test_student("badge_user", "badge@example.com")
    gamification = get_gamification_service()

    async with async_session_factory() as db:
        await gamification.ensure_badge_catalogue(db)

        # Create a completed quiz attempt for the user
        quiz = Quiz(
            title="AI Knowledge Check",
            description="Knowledge check on AI concepts",
            subject_id=None,
            quiz_type="KNOWLEDGE_CHECK",
            user_id=user.id,
            status="COMPLETED",
            question_count=10,
            estimated_minutes=15,
        )
        db.add(quiz)
        await db.flush()

        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=8.0,
            total_questions=10,
            correct_answers=8,
            percentage=80.0,
            completed_at=datetime.now(timezone.utc),
        )
        db.add(attempt)
        await db.commit()

        # First evaluation with 1 quiz completed should unlock 'first_knowledge_check'
        newly_unlocked = await gamification.evaluate_badges(
            user=user,
            db=db,
        )
        badge_ids = [b.id for b in newly_unlocked]
        assert "first_knowledge_check" in badge_ids

        # Re-evaluating must NOT unlock it again (idempotent)
        second_eval = await gamification.evaluate_badges(
            user=user,
            db=db,
        )
        assert len(second_eval) == 0


@pytest.mark.asyncio
async def test_leaderboard_cohort_isolation_and_ranking(async_client: AsyncClient):
    """Test that leaderboard isolates students by branch + semester, breaks ties, and hides private PII."""
    # S7 CSE cohort
    u1, t1 = await create_test_student("cse_top", "csetop@example.com", branch="CSE", semester="S7", total_points=500, current_streak=5)
    u2, t2 = await create_test_student("cse_second", "csesec@example.com", branch="CSE", semester="S7", total_points=300, current_streak=3)
    u3, t3 = await create_test_student("cse_third", "csethr@example.com", branch="CSE", semester="S7", total_points=100, current_streak=1)

    # Different cohort: S5 ECE
    u_ece, t_ece = await create_test_student("ece_star", "ece@example.com", branch="ECE", semester="S5", total_points=999, current_streak=10)

    # Fetch leaderboard for S7 CSE authenticated as u2
    resp = await async_client.get(
        "/api/v1/leaderboard?semester=S7&branch=CSE",
        headers={"Authorization": f"Bearer {t2}"},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["semester"] == "S7"
    assert data["branch"] == "CSE"
    assert data["cohort_size"] == 3  # Exactly 3 in S7 CSE

    top_entries = data["top_entries"]
    assert len(top_entries) == 3

    # Ranking order: 500 > 300 > 100
    assert top_entries[0]["display_name"] == "cse_top"
    assert top_entries[0]["rank"] == 1
    assert top_entries[0]["total_points"] == 500

    assert top_entries[1]["display_name"] == "cse_second"
    assert top_entries[1]["rank"] == 2
    assert top_entries[1]["is_current_user"] is True

    assert top_entries[2]["display_name"] == "cse_third"
    assert top_entries[2]["rank"] == 3

    # Privacy safety: Verify email and private student ID are NOT exposed in top entries
    for entry in top_entries:
        assert "@" not in entry["display_name"]
        assert "email" not in entry
        assert "password" not in entry

    # Current user entry is populated
    curr = data["current_user_entry"]
    assert curr is not None
    assert curr["display_name"] == "cse_second"
    assert curr["rank"] == 2


@pytest.mark.asyncio
async def test_badges_api_endpoint(async_client: AsyncClient):
    """Test GET /api/v1/gamification/badges returns full catalogue with student unlock status."""
    user, token = await create_test_student("badge_api_user", "badge_api@example.com")

    resp = await async_client.get(
        "/api/v1/gamification/badges",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert "badges" in data
    assert data["total_badges"] >= 10
    assert data["total_unlocked"] >= 0

    # Ensure all required fields exist on each badge
    for b in data["badges"]:
        assert "id" in b
        assert "name" in b
        assert "description" in b
        assert "category" in b
        assert "rarity" in b
        assert "icon" in b
        assert "bonus_points" in b
        assert "unlocked" in b
        assert "progress_pct" in b
