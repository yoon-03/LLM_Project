import json
import hashlib
import sqlite3
from typing import Dict, List, Optional, Set, Tuple
from schemas import ConceptCard, QuizItem, StudyMaterial

DB_PATH = "study_helper.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    _init_db()


def _init_db() -> None:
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

            CREATE TABLE IF NOT EXISTS question_progress (
                question_id INTEGER PRIMARY KEY REFERENCES questions(id),
                answer_json TEXT NOT NULL,
                is_unknown INTEGER NOT NULL DEFAULT 0,
                is_correct INTEGER,
                graded INTEGER NOT NULL DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS document_files (
                digest TEXT PRIMARY KEY,
                content BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS study_documents (
                set_id INTEGER NOT NULL REFERENCES quiz_sets(id),
                name TEXT NOT NULL,
                digest TEXT NOT NULL REFERENCES document_files(digest),
                password TEXT NOT NULL DEFAULT '',
                page_count INTEGER NOT NULL,
                unit TEXT NOT NULL,
                PRIMARY KEY (set_id, name)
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

            CREATE TABLE IF NOT EXISTS study_chat_turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                set_id INTEGER NOT NULL REFERENCES quiz_sets(id),
                question TEXT NOT NULL,
                answer TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS study_chat_turns_by_set ON study_chat_turns(set_id, id);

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

            CREATE TABLE IF NOT EXISTS saved_questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                preset_name TEXT NOT NULL DEFAULT '중요',
                question_id INTEGER NOT NULL,
                saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(preset_name, question_id),
                FOREIGN KEY (question_id) REFERENCES questions(id)
            );

            CREATE TABLE IF NOT EXISTS weak_concepts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                concept_title TEXT NOT NULL,
                source_type TEXT DEFAULT '오답/중요 기반',
                summary_explanation TEXT NOT NULL,
                key_points_json TEXT NOT NULL,
                common_mistake TEXT DEFAULT '',
                related_sources TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

        migrations = [
            "ALTER TABLE quiz_sets ADD COLUMN room_id INTEGER",
            "ALTER TABLE weak_concepts ADD COLUMN room_id INTEGER",
            "ALTER TABLE weak_concepts ADD COLUMN mastered INTEGER DEFAULT 0",
            "ALTER TABLE quiz_sets ADD COLUMN difficulty TEXT DEFAULT '기본'",
            "ALTER TABLE quiz_sets ADD COLUMN context_text TEXT DEFAULT ''",
            "ALTER TABLE quiz_sets ADD COLUMN last_score TEXT DEFAULT NULL",
            "ALTER TABLE quiz_sets ADD COLUMN last_solved_at TIMESTAMP DEFAULT NULL",
            "ALTER TABLE questions ADD COLUMN question_type TEXT DEFAULT 'mcq'",
            "ALTER TABLE questions ADD COLUMN model_answer TEXT DEFAULT ''",
            "ALTER TABLE wrong_notes ADD COLUMN wrong_count INTEGER DEFAULT 1",
            "ALTER TABLE wrong_notes ADD COLUMN user_text_answer TEXT DEFAULT ''",
            "ALTER TABLE wrong_notes ADD COLUMN was_unknown INTEGER DEFAULT 0",
        ]
        for sql in migrations:
            try:
                conn.execute(sql)
            except sqlite3.OperationalError:
                pass
        conn.execute("UPDATE quiz_sets SET room_id = id WHERE room_id IS NULL")
        legacy = conn.execute("SELECT w.question_id, w.user_answer, w.user_text_answer, w.was_unknown, q.question_type "
                              "FROM wrong_notes w JOIN questions q ON q.id=w.question_id "
                              "LEFT JOIN question_progress p ON p.question_id=w.question_id "
                              "WHERE p.question_id IS NULL AND w.is_resolved=0").fetchall()
        for note in legacy:
            answer = None if note["was_unknown"] else note["user_text_answer"] if note["question_type"] == "essay" else note["user_answer"]
            conn.execute("INSERT OR IGNORE INTO question_progress (question_id,answer_json,is_unknown,is_correct,graded) VALUES (?,?,?,0,?)",
                         (note["question_id"],json.dumps(answer,ensure_ascii=False),int(note["was_unknown"]),int(not note["was_unknown"])))


def save_study_material(
    pdf_name: str,
    page_range: str,
    difficulty: str,
    context_text: str,
    material: StudyMaterial,
    documents=(),
    room_id=None,
    generation_job_id=None,
    generation_metadata=None,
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
        room = get_room_id(room_id, conn) if room_id is not None else set_id
        if room is None:
            raise ValueError("대화가 존재하지 않습니다.")
        cur.execute("UPDATE quiz_sets SET room_id = ? WHERE id = ?", (room, set_id))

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
                    "pdf_name": pdf_name,
                    "context_text": context_text,
                }
            )
        _store_documents(conn, set_id, documents)
        if generation_job_id is not None:
            conn.execute("UPDATE generation_jobs SET status='complete',set_id=?,request_json=? WHERE id=?",
                         (set_id, json.dumps(generation_metadata, ensure_ascii=False), generation_job_id))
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
        conn.execute("DELETE FROM question_progress WHERE question_id = ?", (question_id,))
        row = conn.execute(
            """
            SELECT s.pdf_name, COALESCE(s.context_text, '') AS context_text
            FROM questions q JOIN quiz_sets s ON q.set_id = s.id
            WHERE q.id = ?
            """,
            (question_id,),
        ).fetchone()

    return {
        "id": question_id,
        "question_type": new_quiz.question_type,
        "question": new_quiz.question,
        "options": new_quiz.options,
        "answer_index": new_quiz.answer_index,
        "model_answer": new_quiz.model_answer,
        "explanation": new_quiz.explanation,
        "source_page": new_quiz.source_page,
        "pdf_name": row["pdf_name"] if row else "",
        "context_text": row["context_text"] if row else "",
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
            is_unknown = qid in user_answers and ans is None

            if qtype == "essay":
                user_text = str(ans or "").strip()
                eg = ({"score": 0, "is_correct": False, "feedback": "모르겠음으로 표시한 문제예요. 모범 답안과 해설을 확인해 보세요."}
                      if is_unknown else essay_grades.get(qid, {"score": 0, "is_correct": False, "feedback": ""}))
                is_correct = bool(eg["is_correct"])
                chosen_idx = -1
                if is_correct:
                    correct_count += 1
                    cur.execute("UPDATE wrong_notes SET is_resolved = 1 WHERE question_id = ? AND was_unknown = 1 AND is_resolved = 0", (qid,))
                else:
                    if is_unknown:
                        _record_unknown(cur, qid)
                    else:
                        _upsert_wrong_note(cur, qid, chosen_idx, user_text)
                details.append(
                    {
                        **q,
                        "user_answer": chosen_idx,
                        "is_unknown": is_unknown,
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
                    cur.execute("UPDATE wrong_notes SET is_resolved = 1 WHERE question_id = ? AND was_unknown = 1 AND is_resolved = 0", (qid,))
                else:
                    if is_unknown:
                        _record_unknown(cur, qid)
                    else:
                        _upsert_wrong_note(cur, qid, chosen_idx, "")
                details.append(
                    {
                        **q,
                        "user_answer": chosen_idx,
                        "is_unknown": is_unknown,
                        "user_text_answer": "",
                        "is_correct": is_correct,
                    }
                )

        for detail in details:
            cur.execute("INSERT INTO question_progress (question_id, answer_json, is_unknown, is_correct, graded) "
                        "VALUES (?, ?, ?, ?, 1) ON CONFLICT(question_id) DO UPDATE SET "
                        "answer_json=excluded.answer_json, is_unknown=excluded.is_unknown, "
                        "is_correct=excluded.is_correct, graded=1, updated_at=CURRENT_TIMESTAMP",
                        (detail["id"], json.dumps(user_answers.get(detail["id"]), ensure_ascii=False),
                         int(detail["is_unknown"]), int(detail["is_correct"])))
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
            SET user_answer = ?, user_text_answer = ?, was_unknown = 0,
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
                "pdf_name": set_row["pdf_name"],
                "context_text": set_row["context_text"] or "",
            }
        )

    data = dict(set_row)
    data["questions"] = questions
    return data


def get_study_chat(set_id: int) -> list[tuple[str, str]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT question, answer FROM study_chat_turns WHERE set_id IN "
            "(SELECT id FROM quiz_sets WHERE room_id=?) ORDER BY id", (get_room_id(set_id, conn),),
        ).fetchall()
    return [(row["question"], row["answer"]) for row in rows]


def save_study_chat_turn(set_id: int, question: str, answer: str) -> None:
    with get_conn() as conn:
        cursor = conn.execute(
            "INSERT INTO study_chat_turns(set_id, question, answer) "
            "SELECT ?, ?, ? WHERE EXISTS (SELECT 1 FROM quiz_sets WHERE id = ?)",
            (get_room_id(set_id, conn), question, answer, set_id),
        )
        if cursor.rowcount != 1:
            raise sqlite3.IntegrityError("The study room no longer exists.")


def delete_study_room(set_id: int) -> None:
    with get_conn() as conn:
        room = get_room_id(set_id, conn)
        if room is None:
            return
        question_ids = "SELECT id FROM questions WHERE set_id IN (SELECT id FROM quiz_sets WHERE room_id=?)"
        for table in ("saved_questions", "wrong_notes", "question_progress"):
            conn.execute(f"DELETE FROM {table} WHERE question_id IN ({question_ids})", (room,))
        conn.execute("DELETE FROM questions WHERE set_id IN (SELECT id FROM quiz_sets WHERE room_id=?)", (room,))
        for table in ("study_chat_turns", "study_documents"):
            conn.execute(f"DELETE FROM {table} WHERE set_id IN (SELECT id FROM quiz_sets WHERE room_id=?)", (room,))
        conn.execute("DELETE FROM weak_concepts WHERE room_id=?", (room,))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='generation_jobs' AND type='table'").fetchone():
            conn.execute("DELETE FROM generation_jobs WHERE set_id IN (SELECT id FROM quiz_sets WHERE room_id=?)", (room,))
        conn.execute("DELETE FROM quiz_sets WHERE room_id=?", (room,))
        conn.execute("DELETE FROM document_files WHERE digest NOT IN (SELECT digest FROM study_documents)")


def delete_quiz_set(set_id: int) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            DELETE FROM saved_questions
            WHERE question_id IN (SELECT id FROM questions WHERE set_id = ?)
            """,
            (set_id,),
        )
        conn.execute(
            """
            DELETE FROM wrong_notes
            WHERE question_id IN (SELECT id FROM questions WHERE set_id = ?)
            """,
            (set_id,),
        )
        conn.execute("DELETE FROM question_progress WHERE question_id IN (SELECT id FROM questions WHERE set_id = ?)", (set_id,))
        conn.execute("DELETE FROM questions WHERE set_id = ?", (set_id,))
        conn.execute("DELETE FROM study_chat_turns WHERE set_id = ?", (set_id,))
        conn.execute("DELETE FROM study_documents WHERE set_id = ?", (set_id,))
        conn.execute("DELETE FROM document_files WHERE digest NOT IN (SELECT digest FROM study_documents)")
        conn.execute("DELETE FROM quiz_sets WHERE id = ?", (set_id,))


def get_wrong_notes(set_id=None) -> List[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT w.id AS note_id, w.user_answer, COALESCE(w.user_text_answer, '') AS user_text_answer,
                   COALESCE(w.wrong_count, 1) AS wrong_count, COALESCE(w.was_unknown, 0) AS was_unknown, w.solved_at,
                   q.id AS question_id, COALESCE(q.question_type, 'mcq') AS question_type,
                   q.question, q.options_json, q.answer_index,
                   COALESCE(q.model_answer, '') AS model_answer, q.explanation, q.source_page,
                   s.id AS set_id, s.pdf_name, COALESCE(s.context_text, '') AS context_text
            FROM wrong_notes w
            JOIN questions q ON w.question_id = q.id
            JOIN quiz_sets s ON q.set_id = s.id
            WHERE w.is_resolved = 0 AND (? IS NULL OR s.room_id = ?)
            ORDER BY w.id DESC
            """,
            (set_id, get_room_id(set_id, conn)),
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


# ================= 중요 표시 문제 토글·조회 =================

def toggle_star_question(question_id: int) -> bool:
    """중요 표시 토글: 등록되면 True, 해제되면 False 반환"""
    with get_conn() as conn:
        cur = conn.cursor()
        exists = cur.execute(
            "SELECT 1 FROM saved_questions WHERE question_id = ?",
            (question_id,),
        ).fetchone()
        if exists:
            cur.execute("DELETE FROM saved_questions WHERE question_id = ?", (question_id,))
            return False
        cur.execute(
            "INSERT INTO saved_questions (preset_name, question_id) VALUES ('중요', ?)",
            (question_id,),
        )
        return True


def get_starred_question_ids() -> Set[int]:
    with get_conn() as conn:
        rows = conn.execute("SELECT DISTINCT question_id FROM saved_questions").fetchall()
    return {int(r["question_id"]) for r in rows}


def get_starred_questions() -> List[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT MAX(sq.id) AS saved_id,
                   q.id, COALESCE(q.question_type, 'mcq') AS question_type,
                   q.question, q.options_json, q.answer_index,
                   COALESCE(q.model_answer, '') AS model_answer,
                   q.explanation, q.source_page,
                   s.id AS set_id, s.pdf_name, s.page_range, COALESCE(s.difficulty, '기본') AS difficulty,
                   COALESCE(s.context_text, '') AS context_text
            FROM saved_questions sq
            JOIN questions q ON sq.question_id = q.id
            JOIN quiz_sets s ON q.set_id = s.id
            GROUP BY q.id, s.id
            ORDER BY saved_id DESC
            """
        ).fetchall()

    result = []
    for r in rows:
        item = dict(r)
        item["options"] = json.loads(item["options_json"])
        result.append(item)
    return result


# ================= 부족한 개념 카드 저장·조회·삭제 =================

def get_target_questions_for_concepts(
    include_wrong: bool = True, include_starred: bool = True
) -> List[dict]:
    merged: Dict[int, dict] = {}

    with get_conn() as conn:
        if include_wrong:
            w_rows = conn.execute(
                """
                SELECT q.id, q.question, q.explanation, COALESCE(q.model_answer, '') AS model_answer,
                       q.source_page, s.pdf_name, COALESCE(s.context_text, '') AS context_text,
                       MAX(COALESCE(w.wrong_count, 1)) AS wrong_count
                FROM wrong_notes w
                JOIN questions q ON w.question_id = q.id
                JOIN quiz_sets s ON q.set_id = s.id
                WHERE w.is_resolved = 0
                GROUP BY q.id
                ORDER BY wrong_count DESC
                """
            ).fetchall()
            for r in w_rows:
                item = dict(r)
                item["is_starred"] = False
                merged[item["id"]] = item

        if include_starred:
            s_rows = conn.execute(
                """
                SELECT DISTINCT q.id, q.question, q.explanation, COALESCE(q.model_answer, '') AS model_answer,
                       q.source_page, s.pdf_name, COALESCE(s.context_text, '') AS context_text
                FROM saved_questions sq
                JOIN questions q ON sq.question_id = q.id
                JOIN quiz_sets s ON q.set_id = s.id
                """
            ).fetchall()
            for r in s_rows:
                qid = r["id"]
                if qid not in merged:
                    item = dict(r)
                    item["wrong_count"] = 0
                    item["is_starred"] = True
                    merged[qid] = item
                else:
                    merged[qid]["is_starred"] = True

    items = list(merged.values())
    items.sort(
        key=lambda x: (x["wrong_count"] > 0 and x["is_starred"], x["wrong_count"], x["is_starred"]),
        reverse=True,
    )
    return items


def save_weak_concepts(concepts: List[ConceptCard], replace_existing: bool = False, set_id=None) -> int:
    with get_conn() as conn:
        cur = conn.cursor()
        room = get_room_id(set_id, conn) if set_id is not None else None
        if replace_existing:
            if set_id is None:
                cur.execute("DELETE FROM weak_concepts WHERE room_id IS NULL")
            else:
                cur.execute("DELETE FROM weak_concepts WHERE room_id = ?", (room,))

        inserted = 0
        for c in concepts:
            cur.execute(
                """
                INSERT INTO weak_concepts (
                    concept_title, source_type, summary_explanation,
                    key_points_json, common_mistake, related_sources, room_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    c.concept_title,
                    c.source_type,
                    c.summary_explanation,
                    json.dumps(c.key_points, ensure_ascii=False),
                    c.common_mistake,
                    c.related_sources,
                    room,
                ),
            )
            inserted += 1
        return inserted


def get_all_weak_concepts(set_id=None) -> List[dict]:
    with get_conn() as conn:
        if set_id is None:
            rows = conn.execute("SELECT * FROM weak_concepts ORDER BY id DESC").fetchall()
        else:
            rows = conn.execute("SELECT * FROM weak_concepts WHERE room_id = ? ORDER BY id DESC",
                                (get_room_id(set_id, conn),)).fetchall()

    result = []
    for r in rows:
        item = dict(r)
        item["key_points"] = json.loads(item["key_points_json"])
        result.append(item)
    return result


def delete_weak_concept(concept_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM weak_concepts WHERE id = ?", (concept_id,))


def _store_documents(conn, set_id, documents):
    for document in documents:
        digest = hashlib.sha256(document.content).hexdigest()
        content = document.content
        conn.execute("INSERT OR IGNORE INTO document_files (digest, content) VALUES (?, ?)",
                     (digest, content))
        conn.execute("INSERT OR REPLACE INTO study_documents "
                     "(set_id, name, digest, password, page_count, unit) VALUES (?, ?, ?, ?, ?, ?)",
                     (set_id, document.name, digest, document.password, document.page_count, document.unit))


def save_study_documents(set_id, documents):
    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM quiz_sets WHERE id = ?", (set_id,)).fetchone():
            raise ValueError("학습방이 없습니다.")
        _store_documents(conn, set_id, documents)


def get_study_documents(set_id):
    from study_documents import StudyDocument
    with get_conn() as conn:
        rows = conn.execute("SELECT d.name, f.content, f.digest, d.password, d.page_count, d.unit "
                            "FROM study_documents d JOIN document_files f ON d.digest = f.digest "
                            "JOIN quiz_sets s ON s.id = d.set_id WHERE s.room_id = ? ORDER BY d.rowid",
                            (get_room_id(set_id, conn),)).fetchall()
    documents = {}
    for row in rows:
        item = dict(row)
        item.pop("digest")
        item["content"] = bytes(item["content"])
        documents[item["name"]] = StudyDocument(**item)
    return documents


def _record_unknown(cur, question_id):
    existing = cur.execute("SELECT id FROM wrong_notes WHERE question_id = ? AND is_resolved = 0", (question_id,)).fetchone()
    if existing:
        cur.execute("UPDATE wrong_notes SET was_unknown = 1, user_answer = -1, user_text_answer = '' WHERE id = ?", (existing["id"],))
    else:
        cur.execute("INSERT INTO wrong_notes (question_id, user_answer, user_text_answer, was_unknown) VALUES (?, -1, '', 1)", (question_id,))


def record_unknown_question(question_id):
    with get_conn() as conn:
        _record_unknown(conn.cursor(), question_id)
        _save_progress(conn, question_id, None)


def get_room_id(set_id, conn=None):
    if set_id is None:
        return None
    if conn is None:
        with get_conn() as connection:
            return get_room_id(set_id, connection)
    row = conn.execute("SELECT COALESCE(room_id,id) AS room_id FROM quiz_sets WHERE id = ?", (set_id,)).fetchone()
    return row["room_id"] if row else None


def get_recent_rooms():
    with get_conn() as conn:
        rows = conn.execute("SELECT latest.id, COALESCE(root.pdf_name, latest.pdf_name) AS pdf_name, latest.room_id FROM quiz_sets latest "
                            "JOIN (SELECT room_id, MAX(id) AS id FROM quiz_sets GROUP BY room_id) pick ON latest.id = pick.id "
                            "LEFT JOIN quiz_sets root ON root.id = latest.room_id ORDER BY latest.id DESC").fetchall()
    return [dict(row) for row in rows]


def _save_progress(conn, question_id, answer):
    encoded = json.dumps(answer, ensure_ascii=False)
    conn.execute("INSERT INTO question_progress (question_id, answer_json, is_unknown) VALUES (?, ?, ?) "
                 "ON CONFLICT(question_id) DO UPDATE SET "
                 "is_correct=CASE WHEN question_progress.answer_json=excluded.answer_json THEN question_progress.is_correct ELSE NULL END, "
                 "graded=CASE WHEN question_progress.answer_json=excluded.answer_json THEN question_progress.graded ELSE 0 END, "
                 "answer_json=excluded.answer_json, is_unknown=excluded.is_unknown, updated_at=CURRENT_TIMESTAMP",
                 (question_id, encoded, int(answer is None)))


def save_question_progress(question_id, answer):
    with get_conn() as conn:
        _save_progress(conn, question_id, answer)


def get_room_questions(set_id):
    with get_conn() as conn:
        rows = conn.execute("SELECT q.*, s.pdf_name, s.context_text, s.difficulty, "
                            "p.question_id IS NOT NULL AS attempted, COALESCE(p.is_unknown,0) AS is_unknown, "
                            "p.is_correct, COALESCE(p.graded,0) AS graded, "
                            "EXISTS(SELECT 1 FROM saved_questions saved WHERE saved.question_id=q.id) AS is_starred "
                            "FROM questions q JOIN quiz_sets s ON q.set_id=s.id "
                            "LEFT JOIN question_progress p ON p.question_id=q.id "
                            "WHERE s.room_id=? ORDER BY q.id", (get_room_id(set_id, conn),)).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["options"] = json.loads(item["options_json"])
        items.append(item)
    return items


def get_room_contexts(set_id):
    with get_conn() as conn:
        rows = conn.execute("SELECT pdf_name, context_text FROM quiz_sets WHERE room_id=? ORDER BY id",
                            (get_room_id(set_id, conn),)).fetchall()
    return [dict(row) for row in rows]


def set_concept_mastered(concept_id, mastered):
    with get_conn() as conn:
        conn.execute("UPDATE weak_concepts SET mastered=? WHERE id=?", (int(mastered), concept_id))


def get_room_document_metadata(set_id):
    with get_conn() as conn:
        rows=conn.execute("SELECT d.name, d.page_count, d.unit FROM study_documents d "
                          "JOIN quiz_sets s ON s.id=d.set_id WHERE s.room_id=? ORDER BY d.rowid",
                          (get_room_id(set_id, conn),)).fetchall()
    return [dict(row) for row in rows]


def get_room_summary(set_id):
    with get_conn() as conn:
        row=conn.execute("SELECT summary FROM quiz_sets WHERE id=?", (get_room_id(set_id, conn),)).fetchone()
    return row["summary"] if row else ""


def clear_question_progress(question_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM question_progress WHERE question_id=?", (question_id,))
