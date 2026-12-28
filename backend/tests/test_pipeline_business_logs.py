from __future__ import annotations

from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, UploadFile
from starlette.requests import Request

from api.crawl_schemas import CrawlTaskRequest
from api import pipeline_routes


def _request(path: str) -> Request:
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 8002),
            "scheme": "http",
        }
    )
    request.state.trace_id = "trc-business-log-test"
    request.state.user_id = 1
    request.state.username = "tester"
    return request


@pytest.mark.asyncio
async def test_upload_impl_parses_text_and_registers_completed_stage_one(tmp_path, monkeypatch):
    import kg_construction.etl.pipeline_config as pipeline_config

    monkeypatch.setattr(pipeline_config, "get_source_dir", lambda _source: str(tmp_path))
    pipeline_routes._pipeline_runs.clear()

    result = await pipeline_routes._upload_source_files_impl(
        [UploadFile(filename="risk-note.txt", file=BytesIO("监管处罚测试文本".encode("utf-8")))],
        source="uploaded_docs",
        clear_existing=False,
    )

    assert result["success"] is True
    assert result["records"] == 1
    assert result["totalChars"] == len("监管处罚测试文本")
    run = pipeline_routes._pipeline_runs[0]
    assert run["source"] == "uploaded_docs"
    assert run["stages"][0]["stage"] == "parse"
    assert run["stages"][0]["status"] == "completed"
    assert run["stages"][0]["stats"]["_records"][0]["text"] == "监管处罚测试文本"


@pytest.mark.asyncio
async def test_upload_impl_rejects_unsupported_extension(tmp_path, monkeypatch):
    import kg_construction.etl.pipeline_config as pipeline_config

    monkeypatch.setattr(pipeline_config, "get_source_dir", lambda _source: str(tmp_path))

    with pytest.raises(HTTPException) as exc_info:
        await pipeline_routes._upload_source_files_impl(
            [UploadFile(filename="malware.exe", file=BytesIO(b"not allowed"))],
            source="uploaded_docs",
            clear_existing=False,
        )

    assert exc_info.value.status_code == 400
    assert "Unsupported file type" in str(exc_info.value.detail)


@pytest.mark.asyncio
async def test_generic_upload_success_writes_file_count(monkeypatch):
    response = {
        "success": True,
        "saved": [{"name": "sample.txt", "status": "done"}],
        "count": 1,
        "records": 1,
        "totalChars": 12,
    }
    monkeypatch.setattr(
        pipeline_routes,
        "_upload_source_files_impl",
        AsyncMock(return_value=response),
    )
    log_writer = AsyncMock()
    monkeypatch.setattr(pipeline_routes, "_write_pipeline_operation_log", log_writer)

    result = await pipeline_routes.upload_source_files(
        _request("/api/v1/pipeline/uploads"),
        [UploadFile(filename="sample.txt", file=BytesIO(b"sample"))],
        "uploaded_docs",
        False,
    )

    assert result == response
    log_data = log_writer.await_args.kwargs
    assert log_data["operation_type"] == "FILE_UPLOAD"
    assert log_data["after_data"]["fileCount"] == 1
    assert log_data["after_data"]["successfulFileCount"] == 1


@pytest.mark.asyncio
async def test_regulation_upload_failure_writes_failure_log(monkeypatch):
    monkeypatch.setattr(
        pipeline_routes,
        "_upload_regulation_file_impl",
        AsyncMock(side_effect=HTTPException(status_code=400, detail="invalid file")),
    )
    log_writer = AsyncMock()
    monkeypatch.setattr(pipeline_routes, "_write_pipeline_operation_log", log_writer)

    with pytest.raises(HTTPException):
        await pipeline_routes.upload_regulation_file(
            _request("/api/v1/pipeline/regulations/upload"),
            UploadFile(filename="bad.exe", file=BytesIO(b"bad")),
            False,
        )

    log_data = log_writer.await_args.kwargs
    assert log_data["operation_type"] == "REGULATION_UPLOAD_FAILED"
    assert log_data["result"] == "FAILURE"
    assert log_data["after_data"]["fileCount"] == 0
    assert log_data["error_message"] == "invalid file"


@pytest.mark.asyncio
async def test_regulation_upload_success_writes_processing_counts(monkeypatch):
    response = {
        "success": True,
        "file": {"name": "law.txt", "size": 128},
        "nodes": 4,
        "edges": 3,
        "chunks": 2,
        "cypherStatements": 7,
        "importResult": None,
    }
    monkeypatch.setattr(
        pipeline_routes,
        "_upload_regulation_file_impl",
        AsyncMock(return_value=response),
    )
    log_writer = AsyncMock()
    monkeypatch.setattr(pipeline_routes, "_write_pipeline_operation_log", log_writer)

    result = await pipeline_routes.upload_regulation_file(
        _request("/api/v1/pipeline/regulations/upload"),
        UploadFile(filename="law.txt", file=BytesIO(b"law")),
        False,
    )

    assert result == response
    log_data = log_writer.await_args.kwargs
    assert log_data["operation_type"] == "REGULATION_UPLOAD"
    assert log_data["after_data"]["fileCount"] == 1
    assert log_data["after_data"]["nodeCount"] == 4
    assert log_data["after_data"]["edgeCount"] == 3


@pytest.mark.asyncio
async def test_crawl_complete_writes_downloaded_file_count(monkeypatch):
    class FakeOrchestrator:
        async def execute(self, _payload):
            yield {
                "event": "complete",
                "data": {
                    "task_id": "crawl-test-1",
                    "mode": "quick",
                    "total_sources": 1,
                    "total_files_downloaded": 3,
                    "total_records": 3,
                    "quality_score": 1.0,
                    "source_results": [
                        {
                            "source": "sse",
                            "files_downloaded": 3,
                            "records": 3,
                        }
                    ],
                },
            }

    import data_collection.orchestrator

    monkeypatch.setattr(data_collection.orchestrator, "CrawlOrchestrator", FakeOrchestrator)
    log_writer = AsyncMock()
    monkeypatch.setattr(pipeline_routes, "_write_pipeline_operation_log", log_writer)

    response = await pipeline_routes.trigger_crawl(
        CrawlTaskRequest(mode="quick", data_type="risk_event", sources=["sse"]),
        _request("/api/v1/pipeline/crawl/run"),
    )
    async for _chunk in response.body_iterator:
        pass

    log_data = log_writer.await_args.kwargs
    assert log_data["operation_type"] == "CRAWL_COMPLETE"
    assert log_data["resource_id"] == "crawl-test-1"
    assert log_data["after_data"]["fileCount"] == 3
    assert log_data["after_data"]["sources"][0]["fileCount"] == 3
