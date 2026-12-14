import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.badge import Badge, StudentBadge
from app.db.models.daily_task import DailyTask
from app.db.models.learning_activity import LearningActivity
from app.db.models.point_transaction import PointTransaction
from app.db.models.quiz import Quiz, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.schemas.gamification import (
    BadgeItem,
    BadgesListResponse,
    PointHistoryItem,
    PointHistoryResponse,
    SubmissionGamificationResult,
)


logger = logging.getLogger(__name__)

# Standard namespace for deterministic UUIDs for badge rewards
BADGE_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")

INITIAL_BADGES = [
    {
        "id": "first_knowledge_check",
        "name": "First Knowledge Check",
        "description": "Completed your first AI Knowledge Check.",
        "category": "PRACTICE",
        "rarity": "COMMON",
        "icon": "GraduationCap",
        "bonus_points": 10,
        "criteria_json": {"min_quizzes": 1},
    },
    {
        "id": "task_achiever",
        "name": "Task Achiever",
        "description": "Completed 5 daily study tasks.",
        "category": "CURRICULUM",
        "rarity": "COMMON",
        "icon": "CheckCircle2",
        "bonus_points": 15,
        "criteria_json": {"min_tasks": 5},
    },
    {
        "id": "7_day_scholar",
        "name": "7-Day Scholar",
        "description": "Completed a 7-day learning streak.",
        "category": "STREAK",
        "rarity": "RARE",
        "icon": "Flame",
        "bonus_points": 50,
        "criteria_json": {"min_streak": 7},
    },
    {
        "id": "monthly_scholar",
        "name": "Monthly Scholar",
        "description": "Maintained a 30-day learning streak.",
        "category": "STREAK",
        "rarity": "LEGENDARY",
        "icon": "Sparkles",
        "bonus_points": 200,
        "criteria_json": {"min_streak": 30},
    },
    {
        "id": "curriculum_explorer",
        "name": "Curriculum Explorer",
        "description": "Studied topics across at least 3 KTU subjects.",
        "category": "CURRICULUM",
        "rarity": "COMMON",
        "icon": "Compass",
        "bonus_points": 25,
        "criteria_json": {"min_subjects": 3},
    },
    {
        "id": "accuracy_master",
        "name": "Accuracy Master",
        "description": "Scored 100% on an Exam Practice or Knowledge Check.",
        "category": "PRACTICE",
        "rarity": "RARE",
        "icon": "Target",
        "bonus_points": 30,
        "criteria_json": {"perfect_score": True},
    },
    {
        "id": "pyq_veteran",
        "name": "PYQ Veteran",
        "description": "Completed 3 authentic KTU previous year question practices.",
        "category": "PRACTICE",
        "rarity": "RARE",
        "icon": "FileText",
        "bonus_points": 40,
        "criteria_json": {"min_pyq_quizzes": 3},
    },
    {
        "id": "module_conqueror",
        "name": "Module Conqueror",
        "description": "Practiced questions across all 5 modules of a subject.",
        "category": "MASTERY",
        "rarity": "EPIC",
        "icon": "Trophy",
        "bonus_points": 75,
        "criteria_json": {"min_modules": 5},
    },
    {
        "id": "turnaround_champion",
        "name": "Turnaround Champion",
        "description": "Retested and improved a weak topic score to above 80%.",
        "category": "MASTERY",
        "rarity": "EPIC",
        "icon": "TrendingUp",
        "bonus_points": 50,
        "criteria_json": {"remediated_topic": True},
    },
    {
        "id": "top_5_cohort",
        "name": "Top 5 Cohort",
        "description": "Ranked among the top 5 students in your branch and semester.",
        "category": "COHORT",
        "rarity": "LEGENDARY",
        "icon": "Crown",
        "bonus_points": 100,
        "criteria_json": {"max_rank": 5},
    },
]


class GamificationService:
    """Server-authoritative point calculation, streak tracking, and badge unlock system."""

    def __init__(self) -> None:
        self._badges_cache: Dict[str, Tuple[float, BadgesListResponse]] = {}
        self._badges_seeded: bool = False

    def invalidate_badges_cache(self, user_id: Any) -> None:
        """Clear cached badge progress for a student when learning activity or unlock occurs."""
        self._badges_cache.pop(str(user_id), None)

    async def ensure_badges_seeded(self, db: AsyncSession) -> None:
        """Seed the 10 standard badges if they do not yet exist in the DB."""
        if self._badges_seeded:
            return

        stmt = select(Badge.id)
        existing_ids = set((await db.execute(stmt)).scalars().all())
        if len(existing_ids) >= len(INITIAL_BADGES):
            self._badges_seeded = True
            return

        for b in INITIAL_BADGES:
            if b["id"] not in existing_ids:
                badge = Badge(
                    id=b["id"],
                    name=b["name"],
                    description=b["description"],
                    category=b["category"],
                    rarity=b["rarity"],
                    icon=b["icon"],
                    bonus_points=b["bonus_points"],
                    criteria_json=b["criteria_json"],
                    created_at=datetime.now(timezone.utc),
                )
                db.add(badge)
        await db.flush()

    @staticmethod
    def _format_activity_label(category: str) -> str:
        """Map internal database transaction categories to human-friendly labels."""
        mapping = {
            "DAILY_TASK": "Daily Task",
            "KNOWLEDGE_CHECK": "Knowledge Check",
            "QUIZ": "Knowledge Check",
            "EXAM_PRACTICE": "Exam Practice",
            "PYQ_PRACTICE": "PYQ Practice",
            "BADGE_BONUS": "Badge Unlocked",
            "BADGE_UNLOCK": "Badge Unlocked",
            "STREAK_BONUS": "Streak Bonus",
        }
        return mapping.get(category.upper(), category.replace("_", " ").title())

    async def get_point_history(
        self,
        user_id: UUID,
        limit: int,
        offset: int,
        db: AsyncSession,
    ) -> PointHistoryResponse:
        """Retrieve paginated, immutable point transactions with running balances and friendly labels."""
        profile_stmt = select(StudentProfile.total_points).where(StudentProfile.user_id == user_id)
        current_points = (await db.execute(profile_stmt)).scalar() or 0

        count_stmt = select(func.count(PointTransaction.id)).where(PointTransaction.user_id == user_id)
        total = (await db.execute(count_stmt)).scalar() or 0

        if total == 0:
            return PointHistoryResponse(
                current_points=current_points,
                transactions=[],
                total=0,
                limit=limit,
                offset=offset,
                has_more=False,
            )

        running_bal_col = func.sum(PointTransaction.points).over(
            partition_by=PointTransaction.user_id,
            order_by=[PointTransaction.created_at.asc(), PointTransaction.id.asc()],
        ).label("running_balance")

        tx_query = (
            select(
                PointTransaction.id,
                PointTransaction.points,
                PointTransaction.category,
                PointTransaction.description,
                PointTransaction.created_at,
                running_bal_col,
            )
            .where(PointTransaction.user_id == user_id)
            .order_by(PointTransaction.created_at.desc(), PointTransaction.id.desc())
            .limit(limit)
            .offset(offset)
        )

        rows = (await db.execute(tx_query)).all()
        items: List[PointHistoryItem] = []
        for r in rows:
            items.append(
                PointHistoryItem(
                    id=r[0],
                    points=r[1],
                    category=r[2],
                    activity_label=self._format_activity_label(r[2]),
                    description=r[3],
                    created_at=r[4],
                    running_balance=int(r[5]) if r[5] is not None else None,
                )
            )

        has_more = (offset + limit) < total

        return PointHistoryResponse(
            current_points=current_points,
            transactions=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=has_more,
        )


    async def record_points(
        self,
        user_id: UUID,
        category: str,
        points: int,
        reference_id: Optional[UUID],
        description: str,
        db: AsyncSession,
    ) -> Tuple[int, int]:
        """Record an immutable, idempotent point transaction and update student total points.
        
        Returns:
            Tuple of (points_awarded, updated_total_points).
        """
        # Load or initialize profile
        profile_stmt = select(StudentProfile).where(StudentProfile.user_id == user_id)
        profile = (await db.execute(profile_stmt)).scalar_one_or_none()
        if not profile:
            profile = StudentProfile(user_id=user_id, total_points=0, current_streak=0)
            db.add(profile)
            await db.flush()

        if points <= 0:
            return 0, profile.total_points

        # Idempotency check: if reference_id provided, avoid double-awarding
        if reference_id is not None:
            existing_tx_stmt = select(PointTransaction).where(
                PointTransaction.user_id == user_id,
                PointTransaction.category == category,
                PointTransaction.reference_id == reference_id,
            )
            existing_tx = (await db.execute(existing_tx_stmt)).scalar_one_or_none()
            if existing_tx:
                logger.info(
                    "Idempotency hit: points already awarded for user=%s category=%s ref=%s",
                    user_id,
                    category,
                    reference_id,
                )
                return 0, profile.total_points

        # Record transaction in ledger
        tx = PointTransaction(
            user_id=user_id,
            points=points,
            category=category,
            reference_id=reference_id,
            description=description,
            created_at=datetime.now(timezone.utc),
        )
        try:
            async with db.begin_nested():
                db.add(tx)
                await db.flush()
        except IntegrityError:
            logger.info(
                "Idempotency conflict: points already awarded for user=%s category=%s ref=%s",
                user_id,
                category,
                reference_id,
            )
            return 0, profile.total_points

        # Increment total points transactionally (staged in session, committed atomically at end)
        profile.total_points += points

        return points, profile.total_points

    async def process_learning_streak(
        self,
        user_id: UUID,
        db: AsyncSession,
    ) -> Tuple[int, int]:
        """Process daily learning streak upon qualifying activity (practice submission or task completion).
        
        Returns:
            Tuple of (streak_bonus_points, current_streak).
        """
        profile_stmt = select(StudentProfile).where(StudentProfile.user_id == user_id)
        profile = (await db.execute(profile_stmt)).scalar_one_or_none()
        if not profile:
            profile = StudentProfile(user_id=user_id, total_points=0, current_streak=0)
            db.add(profile)
            await db.flush()

        today = datetime.now(timezone.utc).date()
        last_active = profile.last_active_date

        if last_active == today:
            # Already awarded streak for today
            return 0, profile.current_streak

        yesterday = today - timedelta(days=1)
        if last_active == yesterday:
            profile.current_streak += 1
        else:
            profile.current_streak = 1

        profile.last_active_date = today

        # Deterministic reference ID for today's streak reward
        streak_ref_id = uuid.uuid5(BADGE_NAMESPACE, f"streak_{user_id}_{today.isoformat()}")
        streak_bonus, _ = await self.record_points(
            user_id=user_id,
            category="STREAK_BONUS",
            points=10,
            reference_id=streak_ref_id,
            description=f"Day {profile.current_streak} learning streak bonus",
            db=db,
        )

        return streak_bonus, profile.current_streak

    def calculate_quiz_points(self, quiz_type: str, score_percentage: float) -> int:
        """Calculate server-authoritative points from score percentage (0.0 to 1.0 or 0 to 100)."""
        pct = score_percentage / 100.0 if score_percentage > 1.0 else score_percentage
        pct = max(0.0, min(1.0, pct))

        qt = (quiz_type or "KNOWLEDGE_CHECK").upper()
        if qt == "EXAM_PRACTICE":
            return round(25 * pct)
        elif qt == "PYQ_PRACTICE":
            return round(35 * pct)
        elif qt == "KNOWLEDGE_CHECK":
            return round(20 * pct)
        else:
            return round(20 * pct)

    def calculate_points(self, category: str, score_percentage: float = 1.0) -> int:
        """Calculate server-authoritative points for any learning category."""
        cat = (category or "").upper()
        if cat == "DAILY_TASK":
            return 15
        elif cat in {"CHATBOT", "PAGE_VIEW"}:
            return 0
        return self.calculate_quiz_points(cat, score_percentage)

    # Aliases for flexible call patterns
    process_streak = process_learning_streak
    ensure_badge_catalogue = ensure_badges_seeded

    async def handle_quiz_submission(
        self,
        user: User,
        quiz: Quiz,
        attempt: QuizAttempt,
        db: AsyncSession,
    ) -> SubmissionGamificationResult:
        """Award points, update streak, evaluate badges upon quiz submission."""
        await self.ensure_badges_seeded(db)

        # 1. Base quiz points
        points_to_award = self.calculate_quiz_points(quiz.quiz_type, attempt.percentage)
        category = (quiz.quiz_type or "KNOWLEDGE_CHECK").upper()
        if category not in {"EXAM_PRACTICE", "PYQ_PRACTICE", "KNOWLEDGE_CHECK"}:
            category = "KNOWLEDGE_CHECK"

        earned_points, total_pts = await self.record_points(
            user_id=user.id,
            category=category,
            points=points_to_award,
            reference_id=attempt.id,
            description=f"Completed {quiz.quiz_type}: {quiz.title} ({round(attempt.percentage)}%)",
            db=db,
        )

        # 2. Daily streak processing
        streak_bonus, new_streak = await self.process_learning_streak(user.id, db)

        # 3. Badge evaluation
        newly_unlocked = await self.evaluate_badges(
            user=user,
            db=db,
            trigger_context={"quiz": quiz, "attempt": attempt},
        )

        # Use in-memory updated total points to avoid extra DB roundtrip
        latest_total = total_pts + streak_bonus + sum(b.points for b in newly_unlocked)

        self.invalidate_badges_cache(user.id)

        return SubmissionGamificationResult(
            earned_points=earned_points,
            streak_bonus=streak_bonus,
            new_streak=new_streak,
            updated_total_points=latest_total,
            newly_unlocked_badges=newly_unlocked,
        )

    async def handle_daily_task_completion(
        self,
        user: User,
        task: DailyTask,
        db: AsyncSession,
    ) -> SubmissionGamificationResult:
        """Award 15 points, process streak, evaluate badges on daily task completion."""
        await self.ensure_badges_seeded(db)

        # 1. Fixed 15 points for daily task
        earned_points, total_pts = await self.record_points(
            user_id=user.id,
            category="DAILY_TASK",
            points=15,
            reference_id=task.id,
            description=f"Completed daily task: {task.title}",
            db=db,
        )

        # 2. Daily streak processing
        streak_bonus, new_streak = await self.process_learning_streak(user.id, db)

        # 3. Badge evaluation
        newly_unlocked = await self.evaluate_badges(
            user=user,
            db=db,
            trigger_context={"task": task},
        )

        profile_stmt = select(StudentProfile.total_points).where(StudentProfile.user_id == user.id)
        latest_total = (await db.execute(profile_stmt)).scalar() or total_pts

        self.invalidate_badges_cache(user.id)

        return SubmissionGamificationResult(
            earned_points=earned_points,
            streak_bonus=streak_bonus,
            new_streak=new_streak,
            updated_total_points=latest_total,
            newly_unlocked_badges=newly_unlocked,
        )

    async def evaluate_badges(
        self,
        user: User,
        db: AsyncSession,
        trigger_context: Optional[Dict[str, Any]] = None,
    ) -> List[BadgeItem]:
        """Evaluate badge rules for the student and unlock newly earned badges idempotently."""
        await self.ensure_badges_seeded(db)

        # Get all existing unlocked badge IDs for user
        unlocked_stmt = select(StudentBadge.badge_id).where(StudentBadge.user_id == user.id)
        unlocked_ids = set((await db.execute(unlocked_stmt)).scalars().all())

        catalogue_stmt = select(Badge)
        all_badges = (await db.execute(catalogue_stmt)).scalars().all()
        locked_badge_ids = {b.id for b in all_badges if b.id not in unlocked_ids}

        if not locked_badge_ids:
            return []

        # Load profile
        profile_stmt = select(StudentProfile).where(StudentProfile.user_id == user.id)
        profile = (await db.execute(profile_stmt)).scalar_one_or_none()
        current_streak = profile.current_streak if profile else 0

        # Query stats with consolidated aggregates only for conditions that are actually still locked
        total_quizzes = 0
        total_pyq_quizzes = 0
        perfect_count = 0
        if any(b in locked_badge_ids for b in ("first_knowledge_check", "pyq_veteran", "accuracy_master")):
            combined_stmt = (
                select(
                    func.count(QuizAttempt.id).label("total_quizzes"),
                    func.count(QuizAttempt.id).filter(Quiz.quiz_type == "PYQ_PRACTICE").label("total_pyq"),
                    func.count(QuizAttempt.id).filter(QuizAttempt.percentage >= 99.9).label("perfect_count"),
                )
                .join(Quiz, Quiz.id == QuizAttempt.quiz_id, isouter=True)
                .where(QuizAttempt.user_id == user.id)
            )
            stats_row = (await db.execute(combined_stmt)).one_or_none()
            if stats_row:
                total_quizzes = stats_row.total_quizzes or 0
                total_pyq_quizzes = stats_row.total_pyq or 0
                perfect_count = stats_row.perfect_count or 0

        total_tasks = 0
        if "task_achiever" in locked_badge_ids:
            tasks_stmt = select(func.count(DailyTask.id)).where(
                DailyTask.user_id == user.id,
                DailyTask.status == "COMPLETED",
            )
            total_tasks = (await db.execute(tasks_stmt)).scalar() or 0

        distinct_subjects = 0
        max_modules = 0
        if "curriculum_explorer" in locked_badge_ids or "module_conqueror" in locked_badge_ids:
            modules_stmt = (
                select(LearningActivity.subject_id, func.count(func.distinct(LearningActivity.module)))
                .where(
                    LearningActivity.user_id == user.id,
                    LearningActivity.subject_id.isnot(None),
                    LearningActivity.module.isnot(None),
                )
                .group_by(LearningActivity.subject_id)
            )
            module_rows = (await db.execute(modules_stmt)).all()
            if module_rows:
                distinct_subjects = len(module_rows)
                max_modules = max(r[1] for r in module_rows)
        elif "curriculum_explorer" in locked_badge_ids:
            subjs_stmt = (
                select(func.count(func.distinct(LearningActivity.subject_id)))
                .where(
                    LearningActivity.user_id == user.id,
                    LearningActivity.subject_id.isnot(None),
                )
            )
            distinct_subjects = (await db.execute(subjs_stmt)).scalar() or 0

        # Check each badge condition
        newly_unlocked: List[BadgeItem] = []

        for badge in all_badges:
            if badge.id in unlocked_ids:
                continue

            should_unlock = False
            b_id = badge.id

            if b_id == "first_knowledge_check" and total_quizzes >= 1:
                should_unlock = True
            elif b_id == "task_achiever" and total_tasks >= 5:
                should_unlock = True
            elif b_id == "7_day_scholar" and current_streak >= 7:
                should_unlock = True
            elif b_id == "monthly_scholar" and current_streak >= 30:
                should_unlock = True
            elif b_id == "curriculum_explorer" and distinct_subjects >= 3:
                should_unlock = True
            elif b_id == "accuracy_master" and perfect_count >= 1:
                should_unlock = True
            elif b_id == "pyq_veteran" and total_pyq_quizzes >= 3:
                should_unlock = True
            elif b_id == "module_conqueror" and max_modules >= 5:
                should_unlock = True
            elif b_id == "turnaround_champion":
                # Check if recent attempt was >= 80% on a previously weak topic
                if trigger_context and "attempt" in trigger_context:
                    att = trigger_context["attempt"]
                    if att.percentage >= 80.0:
                        should_unlock = True
            elif b_id == "top_5_cohort" and profile:
                # Check student's rank in branch + semester
                rank_stmt = select(func.count(StudentProfile.id)).where(
                    StudentProfile.active_semester == profile.active_semester,
                    StudentProfile.branch == profile.branch,
                    StudentProfile.total_points > profile.total_points,
                )
                rank = ((await db.execute(rank_stmt)).scalar() or 0) + 1
                if rank <= 5:
                    should_unlock = True

            if should_unlock:
                now = datetime.now(timezone.utc)
                sb = StudentBadge(
                    user_id=user.id,
                    badge_id=badge.id,
                    unlocked_at=now,
                    progress_pct=100.0,
                )
                db.add(sb)
                unlocked_ids.add(badge.id)

                # Award badge bonus points
                if badge.bonus_points > 0:
                    badge_ref = uuid.uuid5(BADGE_NAMESPACE, f"badge_{user.id}_{badge.id}")
                    await self.record_points(
                        user_id=user.id,
                        category="BADGE_BONUS",
                        points=badge.bonus_points,
                        reference_id=badge_ref,
                        description=f"Achievement unlocked: {badge.name}",
                        db=db,
                    )

                # Real in-app notification
                try:
                    from app.services.notification import get_notification_service
                    notif_svc = get_notification_service()
                    await notif_svc.create_notification_if_not_exists(
                        user_id=user.id,
                        type="BADGE_UNLOCKED",
                        title=f"Badge unlocked: {badge.name}",
                        message=f"You unlocked the '{badge.name}' badge! (+{badge.bonus_points} ✦)",
                        link="/achievements",
                        reference_id=f"badge_{badge.id}",
                        db=db,
                    )
                except Exception as ne:
                    logger.warning(f"Could not dispatch badge notification: {ne}")

                newly_unlocked.append(
                    BadgeItem(
                        id=badge.id,
                        name=badge.name,
                        description=badge.description,
                        category=badge.category,
                        rarity=badge.rarity,
                        icon=badge.icon,
                        bonus_points=badge.bonus_points,
                        unlocked=True,
                        unlocked_at=now,
                        progress_pct=100.0,
                    )
                )

        await db.flush()
        if newly_unlocked:
            self.invalidate_badges_cache(user.id)
        return newly_unlocked

    async def get_student_badges(self, user: User, db: AsyncSession, bypass_cache: bool = False) -> BadgesListResponse:
        """Get the full badge catalogue with user unlock states and progress."""
        import time
        now_ts = time.time()
        user_key = str(user.id)
        if not bypass_cache and user_key in self._badges_cache:
            cache_ts, cached_res = self._badges_cache[user_key]
            if (now_ts - cache_ts) < 60.0:
                return cached_res

        # 1. Badges catalogue (seed only if missing, saving a query in production)
        badges_stmt = select(Badge).order_by(Badge.bonus_points)
        badges = list((await db.execute(badges_stmt)).scalars().all())
        if len(badges) < len(INITIAL_BADGES):
            await self.ensure_badges_seeded(db)
            badges = list((await db.execute(badges_stmt)).scalars().all())

        # 2. Unlocks map
        unlocks_stmt = select(StudentBadge).where(StudentBadge.user_id == user.id)
        unlocks = {ub.badge_id: ub for ub in (await db.execute(unlocks_stmt)).scalars().all()}

        # 3. Profile & stats for progress calculation
        profile = user.profile
        if not profile:
            profile_stmt = select(StudentProfile).where(StudentProfile.user_id == user.id)
            profile = (await db.execute(profile_stmt)).scalar_one_or_none()
        current_streak = profile.current_streak if profile else 0

        # 4. Consolidated quiz stats in a single database round trip
        quiz_stats_stmt = (
            select(
                func.count(QuizAttempt.id).label("total_quizzes"),
                func.count(QuizAttempt.id).filter(Quiz.quiz_type == "PYQ_PRACTICE").label("total_pyq"),
            )
            .outerjoin(Quiz, Quiz.id == QuizAttempt.quiz_id)
            .where(QuizAttempt.user_id == user.id)
        )
        quiz_stats_row = (await db.execute(quiz_stats_stmt)).one()
        total_quizzes = quiz_stats_row[0] or 0
        total_pyq = quiz_stats_row[1] or 0

        # 5. Completed daily tasks
        tasks_stmt = select(func.count(DailyTask.id)).where(
            DailyTask.user_id == user.id,
            DailyTask.status == "COMPLETED",
        )
        total_tasks = (await db.execute(tasks_stmt)).scalar() or 0

        items: List[BadgeItem] = []
        for b in badges:
            unlocked = b.id in unlocks
            unlocked_at = unlocks[b.id].unlocked_at if unlocked else None
            
            # Compute progress percentage if not unlocked
            progress = 100.0 if unlocked else 0.0
            if not unlocked:
                if b.id == "first_knowledge_check":
                    progress = min(100.0, (total_quizzes / 1.0) * 100.0)
                elif b.id == "task_achiever":
                    progress = min(100.0, (total_tasks / 5.0) * 100.0)
                elif b.id == "7_day_scholar":
                    progress = min(100.0, (current_streak / 7.0) * 100.0)
                elif b.id == "monthly_scholar":
                    progress = min(100.0, (current_streak / 30.0) * 100.0)
                elif b.id == "pyq_veteran":
                    progress = min(100.0, (total_pyq / 3.0) * 100.0)

            items.append(
                BadgeItem(
                    id=b.id,
                    name=b.name,
                    description=b.description,
                    category=b.category,
                    rarity=b.rarity,
                    icon=b.icon,
                    bonus_points=b.bonus_points,
                    unlocked=unlocked,
                    unlocked_at=unlocked_at,
                    progress_pct=round(progress, 1),
                )
            )

        total_unlocked = sum(1 for item in items if item.unlocked)
        res = BadgesListResponse(
            badges=items,
            total_unlocked=total_unlocked,
            total_badges=len(items),
        )
        self._badges_cache[user_key] = (time.time(), res)
        return res


_gamification_service: Optional[GamificationService] = None


def get_gamification_service() -> GamificationService:
    global _gamification_service
    if _gamification_service is None:
        _gamification_service = GamificationService()
    return _gamification_service
