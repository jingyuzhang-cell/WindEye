import asyncio
import threading

from api import pipeline_routes
from data_collection.dify.dify_client import DifyClient


def setup_function():
    pipeline_routes._pipeline_runs.clear()


def teardown_function():
    pipeline_routes._pipeline_runs.clear()


def test_process_file_registers_selected_batch_and_keeps_sources(tmp_path):
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("第一份风险事件公告", encoding="utf-8")
    second.write_text("第二份风险事件公告", encoding="utf-8")

    first_result = asyncio.run(
        pipeline_routes.process_single_file(
            filePath=str(first),
            source="risk_event_bse",
            dry_run=False,
            reset_batch=True,
        )
    )
    second_result = asyncio.run(
        pipeline_routes.process_single_file(
            filePath=str(second),
            source="risk_event_bse",
            dry_run=False,
            reset_batch=False,
        )
    )

    assert first_result["success"] is True
    assert second_result["success"] is True
    assert first.is_file()
    assert second.is_file()
    assert second_result["data"]["file_deleted"] is False
    assert second_result["data"]["registered_records"] == 2

    run = pipeline_routes._pipeline_runs[0]
    records = run["stages"][0]["stats"]["_records"]
    assert run["manual_batch"] is True
    assert [record["file"] for record in records] == ["first.txt", "second.txt"]


def test_extract_stage_runs_blocking_dify_client_off_event_loop(monkeypatch, tmp_path):
    event_loop_thread = threading.get_ident()
    worker_threads: list[int] = []

    def fake_run_workflow(self, text, stage, source_name):
        worker_threads.append(threading.get_ident())
        return [{
            "type": "node",
            "id": "event-1",
            "labels": ["Event"],
            "properties": {"name": "测试风险事件"},
        }]

    monkeypatch.setattr(DifyClient, "run_workflow_for_stage", fake_run_workflow)
    monkeypatch.setattr(pipeline_routes, "KG_OUTPUT_DIR", tmp_path / "kg_outputs")
    pipeline_routes._pipeline_runs.insert(0, {
        "source": "risk_event_bse",
        "manual_batch": True,
        "stages": [{
            "stage": "parse",
            "stats": {"_records": [{"file": "event.txt", "text": "风险事件内容"}]},
        }],
    })

    result = asyncio.run(
        pipeline_routes.extract_stage(stage="event_extraction", source="risk_event_bse")
    )

    assert result["success"] is True
    assert result["node_count"] == 1
    assert worker_threads
    assert all(thread_id != event_loop_thread for thread_id in worker_threads)

