import json
import sqlite3
from typing import Dict, List, Optional, Tuple
from schemas import QuizItem, StudyMaterial

DB_PATH = "study_helper.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS quiz_sets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pdf_name TEXT NOT NULL,
                page_range TEXT NOT NULL,
                difficulty TEXT DEFAULT '기본',
                summary TEXT NOT NULL,
                context_text TEXT DEFAULT '',
                last_score TEXT DEFAULT NULL,
                last_solved_at TIMESTAMP DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                set_id INTEGER NOT NULL,
                question_type TEXT DEFAULT 'mcq',
                question TEXT NOT NULL,
                options_json TEXT NOT NULL,
                answer_index INTEGER NOT NULL,
                model_answer TEXT DEFAULT '',
                explanation TEXT NOT NULL,
                source_page INTEGER NOT NULL,
                FOREIGN KEY (set_id) REFERENCES quiz_sets(id)
            );

            CREATE TABLE IF NOT EXISTS wrong_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question_id INTEGER NOT NULL,
                user_answer INTEGER NOT NULL,
                user_text_answer TEXT DEFAULT '',
                wrong_count INTEGER DEFAULT 1,
                is_resolved INTEGER DEFAULT 0,
                solved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (question_id) REFERENCES questions(id)
            );
            """
        )

        # 기존 DB 파일 호환 마이그레이션
        migrations = [
            "ALTER TABLE quiz_sets ADD COLUMN difficulty TEXT DEFAULT '기본'",
            "ALTER TABLE quiz_sets ADD COLUMN context_text TEXT DEFAULT ''",
            "ALTER TABLE quiz_sets ADD COLUMN last_score TEXT DEFAULT NULL",
            "ALTER TABLE quiz_sets ADD COLUMN last_solved_at TIMESTAMP DEFAULT NULL",
            "ALTER TABLE questions ADD COLUMN question_type TEXT DEFAULT 'mcq'",
            "ALTER TABLE questions ADD COLUMN model_answer TEXT DEFAULT ''",
            "ALTER TABLE wrong_notes ADD COLUMN wrong_count INTEGER DEFAULT 1",
            "ALTER TABLE wrong_notes ADD COLUMN user_text_answer TEXT DEFAULT ''",
        ]
        for sql in migrations:
            try:
                conn.execute(sql)
            except sqlite3.OperationalError:
                pass


def save_study_material(
    pdf_name: str,
    page_range: str,
    difficulty: str,
    context_text: str,
    material: StudyMaterial,
) -> Tuple[int, List[dict]]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO quiz_sets (pdf_name, page_range, difficulty, summary, context_text)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pdf_name, page_range, difficulty, material.summary, context_text),
        )
        set_id = cur.lastrowid

        saved_questions = []
        for q in material.quizzes:
            cur.execute(
                """
                INSERT INTO questions (
                    set_id, question_type, question, options_json,
                    answer_index, model_answer, explanation, source_page
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    set_id,
                    q.question_type,
                    q.question,
                    json.dumps(q.options, ensure_ascii=False),
                    q.answer_index,
                    q.model_answer,
                    q.explanation,
                    q.source_page,
                ),
            )
            saved_questions.append(
                {
                    "id": cur.lastrowid,
                    "question_type": q.question_type,
                    "question": q.question,
                    "options": q.options,
                    "answer_index": q.answer_index,
                    "model_answer": q.model_answer,
                    "explanation": q.explanation,
                    "source_page": q.source_page,
                }
            )
        return set_id, saved_questions


def update_question(question_id: int, new_quiz: QuizItem) -> dict:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE questions
            SET question_type = ?, question = ?, options_json = ?,
                answer_index = ?, model_answer = ?, explanation = ?, source_page = ?
            WHERE id = ?
            """,
            (
                new_quiz.question_type,
                new_quiz.question,
                json.dumps(new_quiz.options, ensure_ascii=False),
                new_quiz.answer_index,
                new_quiz.model_answer,
                new_quiz.explanation,
                new_quiz.source_page,
                question_id,
            ),
        )
        conn.execute("DELETE FROM wrong_notes WHERE question_id = ?", (question_id,))

    return {
        "id": question_id,
        "question_type": new_quiz.question_type,
        "question": new_quiz.question,
        "options": new_quiz.options,
        "answer_index": new_quiz.answer_index,
        "model_answer": new_quiz.model_answer,
        "explanation": new_quiz.explanation,
        "source_page": new_quiz.source_page,
    }


def grade_and_record(
    set_id: Optional[int],
    questions: List[dict],
    user_answers: Dict[int, object],
    essay_grades: Optional[Dict[int, dict]] = None,
) -> dict:
    essay_grades = essay_grades or {}
    correct_count = 0
    details = []

    with get_conn() as conn:
        cur = conn.cursor()
        for q in questions:
            qid = q["id"]
            qtype = q.get("question_type", "mcq")
            ans = user_answers.get(qid)

            if qtype == "essay":
                user_text = str(ans or "").strip()
                eg = essay_grades.get(qid, {"score": 0, "is_correct": False, "feedback": ""})
                is_correct = bool(eg["is_correct"])
                chosen_idx = -1
                if is_correct:
                    correct_count += 1
                else:
                    _upsert_wrong_note(cur, qid, chosen_idx, user_text)
                details.append(
                    {
                        **q,
                        "user_answer": chosen_idx,
                        "user_text_answer": user_text,
                        "essay_score": eg["score"],
                        "essay_feedback": eg["feedback"],
                        "is_correct": is_correct,
                    }
                )
            else:
                chosen_idx = int(ans) if ans is not None else -1
                is_correct = chosen_idx == q["answer_index"]
                if is_correct:
                    correct_count += 1
                else:
                    _upsert_wrong_note(cur, qid, chosen_idx, "")
                details.append(
                    {
                        **q,
                        "user_answer": chosen_idx,
                        "user_text_answer": "",
                        "is_correct": is_correct,
                    }
                )

        if set_id is not None:
            score_str = f"{correct_count}/{len(questions)}"
            cur.execute(
                """
                UPDATE quiz_sets
                SET last_score = ?, last_solved_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (score_str, set_id),
            )

    return {
        "total": len(questions),
        "correct": correct_count,
        "details": details,
    }


def _upsert_wrong_note(
    cur: sqlite3.Cursor, qid: int, chosen_idx: int, user_text: str
) -> None:
    existing = cur.execute(
        "SELECT id FROM wrong_notes WHERE question_id = ? AND is_resolved = 0",
        (qid,),
    ).fetchone()
    if existing:
        cur.execute(
            """
            UPDATE wrong_notes
            SET user_answer = ?, user_text_answer = ?,
                wrong_count = COALESCE(wrong_count, 1) + 1, solved_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (chosen_idx, user_text, existing["id"]),
        )
    else:
        cur.execute(
            """
            INSERT INTO wrong_notes (question_id, user_answer, user_text_answer, wrong_count)
            VALUES (?, ?, ?, 1)
            """,
            (qid, chosen_idx, user_text),
        )


def get_all_quiz_sets() -> List[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.pdf_name, s.page_range, COALESCE(s.difficulty, '기본') AS difficulty,
                   s.summary, s.last_score, s.last_solved_at, s.created_at,
                   COUNT(q.id) AS question_count
            FROM quiz_sets s
            LEFT JOIN questions q ON s.id = q.set_id
            GROUP BY s.id
            ORDER BY s.id DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def load_quiz_set(set_id: int) -> Optional[dict]:
    with get_conn() as conn:
        set_row = conn.execute("SELECT * FROM quiz_sets WHERE id = ?", (set_id,)).fetchone()
        if not set_row:
            return None

        q_rows = conn.execute(
            "SELECT * FROM questions WHERE set_id = ? ORDER BY id ASC", (set_id,)
        ).fetchall()

    questions = []
    for r in q_rows:
        questions.append(
            {
                "id": r["id"],
                "question_type": r["question_type"] or "mcq",
                "question": r["question"],
                "options": json.loads(r["options_json"]),
                "answer_index": r["answer_index"],
                "model_answer": r["model_answer"] or "",
                "explanation": r["explanation"],
                "source_page": r["source_page"],
            }
        )

    data = dict(set_row)
    data["questions"] = questions
    return data


def delete_quiz_set(set_id: int) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            DELETE FROM wrong_notes
            WHERE question_id IN (SELECT id FROM questions WHERE set_id = ?)
            """,
            (set_id,),
        )
        conn.execute("DELETE FROM questions WHERE set_id = ?", (set_id,))
        conn.execute("DELETE FROM quiz_sets WHERE id = ?", (set_id,))


def get_wrong_notes() -> List[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT w.id AS note_id, w.user_answer, COALESCE(w.user_text_answer, '') AS user_text_answer,
                   COALESCE(w.wrong_count, 1) AS wrong_count, w.solved_at,
                   q.id AS question_id, COALESCE(q.question_type, 'mcq') AS question_type,
                   q.question, q.options_json, q.answer_index,
                   COALESCE(q.model_answer, '') AS model_answer, q.explanation, q.source_page,
                   s.pdf_name, COALESCE(s.context_text, '') AS context_text
            FROM wrong_notes w
            JOIN questions q ON w.question_id = q.id
            JOIN quiz_sets s ON q.set_id = s.id
            WHERE w.is_resolved = 0
            ORDER BY w.id DESC
            """
        ).fetchall()

    result = []
    for r in rows:
        item = dict(r)
        item["options"] = json.loads(item["options_json"])
        result.append(item)
    return result


def resolve_wrong_note(note_id: int) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE wrong_notes SET is_resolved = 1 WHERE id = ?", (note_id,))