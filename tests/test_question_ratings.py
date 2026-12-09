import sqlite3
from contextlib import closing

from sqlalchemy import create_engine

from mathbank.database import Base, Question
from mathbank.db_migrations import migrate_database
from mathbank.question_difficulty import RATINGS, canonical_rating, normalize_import_ratings, rating_options


def test_star_labels_and_invalid_ai_suggestions():
    assert [option["label"] for option in rating_options()] == [
        "★ 1", "★★ 2", "★★★ 3", "★★★☆ 3.5", "★★★★ 4", "★★★★☆ 4.5", "★★★★★ 5",
    ]
    for value in (None, "", True, "2.5", "6", "legacy-local"):
        assert canonical_rating(value) is None
    parsed = {"difficulty": "4.5", "is_error_prone": True, "comprehension_difficulty": 2}
    normalize_import_ratings(parsed)
    assert parsed == {"difficulty": "4.5", "is_error_prone": True, "comprehension_difficulty": 2}
    parsed = {"difficulty": "3.5", "is_error_prone": False, "comprehension_difficulty": 3.5}
    normalize_import_ratings(parsed)
    assert parsed == {"difficulty": "3.5", "is_error_prone": None, "comprehension_difficulty": None}
    parsed = {}
    normalize_import_ratings(parsed)
    assert all(value is None for value in parsed.values())


def test_migration_preserves_historical_labels_in_snapshot_and_maps_live_rows(monkeypatch, tmp_path):
    from mathbank import db_migrations

    monkeypatch.setattr(db_migrations, "SCHEMA_SNAPSHOT_DIR", tmp_path / "snapshots")
    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    old = ["normal", "easy_error", "challenge", "easy", "medium", "hard", "qiangji", "本地级别"]
    try:
        Base.metadata.create_all(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE questions DROP COLUMN is_error_prone")
            connection.exec_driver_sql("ALTER TABLE questions DROP COLUMN comprehension_difficulty")
            connection.exec_driver_sql("PRAGMA user_version=16")
            connection.exec_driver_sql(
                "INSERT INTO questions (content, difficulty) VALUES (?, ?)",
                [("original", value) for value in old],
            )
        result = migrate_database(engine)
        assert result["to_version"] == 17
        with closing(sqlite3.connect(result["backup"])) as backup:
            assert backup.execute("PRAGMA user_version").fetchone() == (16,)
            assert [row[0] for row in backup.execute("SELECT difficulty FROM questions ORDER BY id")] == old
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT difficulty, is_error_prone, comprehension_difficulty FROM questions ORDER BY id"
            ).all()
        assert rows == [
            ("3", None, None), ("3", 1, None), ("5", None, None), ("1", None, None),
            ("3", None, None), ("4.5", None, None), ("5", None, None), ("本地级别", None, None),
        ]
    finally:
        engine.dispose()


def test_rating_round_trip_filters_and_stats(client):
    from main import LOCAL_TOKEN

    headers = {"X-Local-Token": LOCAL_TOKEN}
    ids = []
    for index, rating in enumerate(RATINGS, 1):
        payload = {"content": f"分类验收，设 x={index}，求 2x。",
                   "question_type": "detailed_answer", "difficulty": rating}
        if index == 4:
            payload.update(is_error_prone="true", comprehension_difficulty="1")
        response = client.post("/api/questions", data=payload, headers=headers)
        assert response.status_code == 200, response.text
        ids.append(response.json()["question"]["id"])
    target = ids[3]
    detail = client.get(f"/api/questions/{target}", headers=headers).json()
    assert (detail["difficulty"], detail["is_error_prone"], detail["comprehension_difficulty"]) == ("3.5", True, 1)
    assert [row["id"] for row in client.get("/api/questions?difficulty=3.5&is_error_prone=true", headers=headers).json()] == [target]
    response = client.get("/api/questions", params={
        "difficulty": "3.5", "comprehension_difficulty": 1, "is_error_prone": True,
        "page": 1, "page_size": 2,
    }, headers=headers)
    assert response.json()["total"] == 1
    assert [row["id"] for row in response.json()["items"]] == [target]
    assert client.get("/api/questions?comprehension_difficulty=2", headers=headers).json() == []
    assert client.get("/api/questions?comprehension_difficulty=6", headers=headers).status_code == 422
    unmarked = client.get("/api/questions?is_error_prone=false", headers=headers).json()
    assert {row["id"] for row in unmarked} == set(ids) - {target}
    assert client.get("/api/questions?is_error_prone=false&comprehension_difficulty=1", headers=headers).json() == []
    assert client.get("/api/stats", headers=headers).json()["easy_error_count"] == 1
    assert client.get("/api/stats", headers=headers).json()["difficulty_counts"] == dict.fromkeys(RATINGS, 1)
    payload = {"content": detail["content"], "question_type": detail["question_type"], "difficulty": "4.5"}
    response = client.put(f"/api/questions/{target}", data=payload, headers=headers)
    assert response.json()["question"]["is_error_prone"] is True
    for invalid in ({"difficulty": "2.5"}, {"is_error_prone": "invalid"}, {"comprehension_difficulty": "2.5"}):
        response = client.put(f"/api/questions/{target}", data={**payload, **invalid}, headers=headers)
        assert response.status_code == 400
    response = client.put(f"/api/questions/{target}", data={
        **payload, "is_error_prone": "unset", "comprehension_difficulty": "unset"
    }, headers=headers)
    result = response.json()["question"]
    assert (result["difficulty"], result["is_error_prone"], result["comprehension_difficulty"]) == ("4.5", None, None)
    assert client.get("/api/questions?is_error_prone=true", headers=headers).json() == []
    assert len(client.get("/api/questions?is_error_prone=false", headers=headers).json()) == len(ids)
    assert client.get("/api/questions?comprehension_difficulty=1", headers=headers).json() == []
    assert client.get("/api/stats", headers=headers).json()["easy_error_count"] == 0


def test_rating_thresholds_include_the_boundary_and_exclude_unrated(client, db_session):
    questions = [
        Question(content="lower", difficulty="3", comprehension_difficulty=2),
        Question(content="boundary", difficulty="3.5", comprehension_difficulty=3),
        Question(content="higher", difficulty="4", comprehension_difficulty=4),
        Question(content="no comprehension", difficulty="3.5"),
        Question(content="custom difficulty", difficulty="历史自定义", comprehension_difficulty=3),
    ]
    db_session.add_all(questions)
    db_session.commit()

    def contents(params):
        response = client.get("/api/questions", params={**params, "page": 1, "page_size": 20})
        assert response.status_code == 200, response.text
        return {item["content"] for item in response.json()["items"]}

    assert contents({"difficulty": "3.5", "difficulty_mode": "at_most"}) == {
        "lower", "boundary", "no comprehension",
    }
    assert contents({"difficulty_max": "3.5"}) == {"lower", "boundary", "no comprehension"}
    assert contents({"difficulty_min": "3.5"}) == {"boundary", "higher", "no comprehension"}
    assert contents({"difficulty_min": "3.5", "difficulty_max": "3.5"}) == {"boundary", "no comprehension"}
    assert contents({"comprehension_difficulty_max": 3}) == {"lower", "boundary", "custom difficulty"}
    assert contents({"comprehension_difficulty_min": 3}) == {"boundary", "higher", "custom difficulty"}
    assert contents({
        "difficulty_min": "3", "difficulty_max": "3.5",
        "comprehension_difficulty_min": 3, "comprehension_difficulty_max": 4,
    }) == {"boundary"}
    assert contents({"difficulty": "3.5", "difficulty_mode": "at_least"}) == {
        "boundary", "higher", "no comprehension",
    }
    assert contents({"comprehension_difficulty": 3, "comprehension_difficulty_mode": "at_most"}) == {
        "lower", "boundary", "custom difficulty",
    }
    assert contents({
        "difficulty": "3.5", "difficulty_mode": "at_most",
        "comprehension_difficulty": 3, "comprehension_difficulty_mode": "at_least",
    }) == {"boundary"}
    assert client.get("/api/questions?difficulty=2.5&difficulty_mode=at_most").status_code == 422
    assert client.get("/api/questions?difficulty_min=4.5&difficulty_max=3.5").status_code == 422
    assert client.get("/api/questions?comprehension_difficulty_min=4&comprehension_difficulty_max=3").status_code == 422
