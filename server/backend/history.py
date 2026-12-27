"""Python business handlers for history."""
from __future__ import annotations
from datetime import date
from .common import page

class HistoryMixin:

    def get_my_history(self, user, p, token):
        limit, offset = page(p)
        items = self.rows("""SELECT * FROM (
            SELECT 'PRACTICE' AS kind,s.id AS attempt_id,NULL AS room_id,s.topic AS title,s.topic,s.difficulty,s.score,s.correct_count,s.question_count AS total,s.duration_seconds,s.submitted_at AS completed_at,s.state
            FROM practice_sessions s WHERE s.user_id=? AND s.state IN ('SUBMITTED','AUTO_SUBMITTED')
            UNION ALL
            SELECT 'EXAM',r.id,r.id,r.name,NULL,NULL,p.score,p.correct_count,
                (SELECT COUNT(*) FROM room_questions q WHERE q.room_id=r.id),r.duration_seconds,p.submitted_at,p.state
            FROM room_participants p JOIN exam_rooms r ON r.id=p.room_id
            WHERE p.user_id=? AND p.state IN ('SUBMITTED','AUTO_SUBMITTED')
            ) ORDER BY completed_at DESC, kind, attempt_id DESC LIMIT ? OFFSET ?""", (user["id"], user["id"], limit + 1, offset))
        for item in items:
            item["score"] = round(item["score"] or 0, 2)
        return {"attempts": items[:limit], "limit": limit, "offset": offset, "has_more": len(items) > limit}

    def get_my_stats(self, user, p, token):
        summary = self.one("""SELECT COUNT(*),COALESCE(SUM(score),0),COALESCE(SUM(correct_count),0),COALESCE(SUM(total),0) FROM (
            SELECT score,correct_count,question_count AS total FROM practice_sessions WHERE user_id=? AND state IN ('SUBMITTED','AUTO_SUBMITTED')
            UNION ALL SELECT score,correct_count,(SELECT COUNT(*) FROM room_questions WHERE room_id=p.room_id) FROM room_participants p WHERE user_id=? AND state IN ('SUBMITTED','AUTO_SUBMITTED'))""", (user["id"], user["id"]))
        attempts, score_sum, correct, total = summary
        buckets = {}
        queries = (
            ("""SELECT COALESCE(NULLIF(q.topic_snapshot,''),s.topic),COALESCE(NULLIF(q.difficulty_snapshot,''),s.difficulty),COUNT(*),COALESCE(SUM(CASE WHEN a.selected_option_position=q.correct_option_position THEN 1 ELSE 0 END),0) FROM practice_sessions s JOIN practice_session_questions q ON q.session_id=s.id LEFT JOIN practice_answers a ON a.session_id=q.session_id AND a.question_id=q.question_id WHERE s.user_id=? AND s.state IN ('SUBMITTED','AUTO_SUBMITTED') GROUP BY 1,2""",),
            ("""SELECT COALESCE(NULLIF(q.topic_snapshot,''),base.topic),COALESCE(NULLIF(q.difficulty_snapshot,''),base.difficulty),COUNT(*),COALESCE(SUM(CASE WHEN a.selected_option_id=q.correct_option_snapshot THEN 1 ELSE 0 END),0) FROM room_participants p JOIN room_questions q ON q.room_id=p.room_id LEFT JOIN questions base ON base.id=q.question_id LEFT JOIN attempt_answers a ON a.room_id=q.room_id AND a.question_id=q.question_id AND a.user_id=p.user_id WHERE p.user_id=? AND p.state IN ('SUBMITTED','AUTO_SUBMITTED') GROUP BY 1,2""",),
        )
        for (sql,) in queries:
            for topic, difficulty, count, correct_count in self.db.execute(sql, (user["id"],)):
                key = (topic or "Khác", difficulty or "unknown")
                old = buckets.get(key, (0, 0))
                buckets[key] = (old[0] + count, old[1] + correct_count)
        by_topic = [{"topic": key[0], "difficulty": key[1], "correct_count": values[1], "total": values[0], "accuracy_percent": round(100 * values[1] / values[0], 2)} for key, values in sorted(buckets.items())]
        dates = [date.fromisoformat(row[0]) for row in self.db.execute("""SELECT date(completed_at) FROM (
            SELECT submitted_at AS completed_at FROM practice_sessions WHERE user_id=? AND state IN ('SUBMITTED','AUTO_SUBMITTED')
            UNION ALL SELECT submitted_at FROM room_participants WHERE user_id=? AND state IN ('SUBMITTED','AUTO_SUBMITTED'))
            WHERE completed_at IS NOT NULL GROUP BY date(completed_at) ORDER BY date(completed_at) DESC""", (user["id"], user["id"]))]
        streak = 0
        for i, current in enumerate(dates):
            if i and (dates[i - 1] - current).days != 1:
                break
            streak += 1
        return {"attempts": attempts, "average_score": round(score_sum / attempts, 2) if attempts else 0, "correct_count": correct, "total_questions": total, "accuracy_percent": round(100 * correct / total, 2) if total else 0, "streak_days": streak, "by_topic": by_topic}
