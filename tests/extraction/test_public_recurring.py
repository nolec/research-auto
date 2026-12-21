from datetime import date

from src.extraction import domestic_web_discovery as web
from src.extraction import roblox_discovery as roblox


def test_recurring_profile_only_accepts_action_with_repetition():
    plan = web.build_search_plan(date(2026, 12, 16), profile="recurring")
    assert plan["window"] == ["2026-09-18", "2026-12-16"]
    assert all("매" in r["query"] for r in plan["requests"])
    assert web.recurring_signal("매일 저녁 가계부에 직접 입력합니다.")["frequency"] == "매일"
    assert web.recurring_signal("일주일에 3번 내역을 정리해요")["frequency"] == "일주일에 3번"
    assert not web.recurring_signal("한 번만 직접 입력했어요.")
    assert not web.recurring_signal("매일 피곤해요. 오늘 처음 입력했습니다.")


def test_recurring_gate_before_v2():
    plan = web.build_search_plan(date(2026, 12, 16), profile="recurring")
    hits = [dict(id=str(i), access="ORIGINAL", market="domestic", role="user",
                 url=f"https://www.82cook.com/entiz/read.php?num={100+i}",
                 summary=body, published_date="2026-12-02")
            for i, body in enumerate(["매주 파일을 정리합니다", "오늘 한번 정리합니다"])]
    obs = [dict(request_id="web-need", method="DIRECT_BROWSER", status="COMPLETE",
                search_url="https://www.82cook.com/", hits=hits)]
    packet, report = web.prepare_observations(plan, obs)
    assert [r["id"] for r in packet["records"]] == ["0"]
    assert report["recurring_signals"]["0"]["quote"] == hits[0]["summary"]
    assert report["requests"]["web-need"]["hits"][1]["reason"] == "NO_RECURRING_ACTION"


def test_live_devforum_reads_first_post_not_search_or_reply():
    def get(path):
        if path.startswith("/search.json"):
            return {"topics": [{"id": i} for i in [1, 1, 2, 3, 4]]}
        n = int(path.split("/")[-1].split(".")[0])
        if n == 4:
            raise OSError("unavailable")
        post = dict(topic_id=n, post_number=1, user_id=88, cooked="<p>Batch publish please.</p>",
                    created_at="2026-09-18T00:00:00Z" if n == 1 else "2026-09-17T00:00:00Z")
        return {"post_stream": {"posts": [dict(post, post_number=2, cooked="reply")] +
                                ([] if n == 3 else [post])}}
    spec, log = roblox.collect_public(date(2026, 12, 16), limit=5, fetch=get)
    packet, coverage = roblox.prepare(spec)
    assert len(packet["records"]) == 1
    assert packet["records"][0]["summary"] == "Batch publish please."
    assert not coverage["reviewed_source_ids"]
    assert log["status"] == "PARTIAL"
    assert len(log["attempts"]) == 4



def test_recurring_web_queries_target_readable_korean_boards():
    plan = web.build_search_plan(date(2026, 12, 16), profile="recurring")
    for row in plan["requests"]:
        if row["surface"] == "WEB":
            assert "site:" in row["query"] and ".com" in row["query"]


def test_daily_habits_without_complaint_or_fixed_count():
    for body in ("밤마다 영상을 찾아보느라 바빠요", "하루에 몇번씩 날씨앱을 보며 기다렸어요",
                 "매일 만보 이상 걷고 있어요", "연결 해제 될때마다 기기 지우기를 하고 싶어요"):
        assert web.recurring_signal(body), body
    assert not web.recurring_signal("아이마다 기록이 달라요")
