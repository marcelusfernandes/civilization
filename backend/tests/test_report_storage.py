from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

from app import create_app
from app.services import report_agent
from app.services.report_agent import Report, ReportAgent, ReportManager, ReportOutline, ReportStatus


def test_report_endpoint_reads_complete_snapshots_during_save(tmp_path, monkeypatch):
    monkeypatch.setattr(ReportManager, "REPORTS_DIR", str(tmp_path))
    report = Report(
        report_id="report_fixture", simulation_id="sim_fixture", graph_id="local_fixture",
        simulation_requirement="Synthetic report", status=ReportStatus.PLANNING,
    )
    app = create_app()
    client = app.test_client()
    url = f"/api/report/{report.report_id}"
    original_dump = report_agent.json.dump
    paused, resume = Event(), Event()

    def paused_dump(data, stream, **kwargs):
        if data.get("report_id") == report.report_id:
            data_text = report_agent.json.dumps(data, **kwargs)
            split = len(data_text) // 2
            stream.write(data_text[:split])
            stream.flush()
            paused.set()
            assert resume.wait(10)
            stream.write(data_text[split:])
        else:
            original_dump(data, stream, **kwargs)

    monkeypatch.setattr(report_agent.json, "dump", paused_dump)
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(ReportManager.save_report, report)
        try:
            assert paused.wait(10)
            assert client.get(url).status_code == 404
        finally:
            resume.set()
        first.result(timeout=10)

        paused.clear()
        resume.clear()
        report.status = ReportStatus.COMPLETED
        report.outline = ReportOutline(title="Findings", summary="", sections=[])
        report.markdown_content = "The project fact."
        final = executor.submit(ReportManager.save_report, report)
        try:
            assert paused.wait(10)
            standby = client.get(url)
            assert standby.status_code == 200
            assert standby.json["data"]["status"] == "planning"
        finally:
            resume.set()
        final.result(timeout=10)

    response = client.get(url)
    assert response.status_code == 200
    assert response.json["data"]["status"] == "completed"
    assert response.json["data"]["markdown_content"] == "The project fact."
    report_folder = tmp_path / report.report_id
    assert (report_folder / "full_report.md").read_text(encoding="utf-8") == "The project fact."
    assert {path.name for path in report_folder.iterdir()} == {"meta.json", "outline.json", "full_report.md"}

def test_followup_uses_archived_report_and_conversation_verbatim(tmp_path, monkeypatch):
    monkeypatch.setattr(ReportManager, "REPORTS_DIR", str(tmp_path))
    archived = '# 联合研究\n\n> "我们将共同发布研究结果。"'
    report_path = tmp_path / "report_archived.json"
    report_path.write_text(report_agent.json.dumps({
        "report_id": "report_archived",
        "status": "completed",
        "simulation_id": "sim_archived",
        "graph_id": "local_archived",
        "simulation_requirement": "Summarize the research collaboration.",
        "markdown_content": archived,
    }, ensure_ascii=False), encoding="utf-8")
    original = report_path.read_bytes()
    history = [{"role": "assistant", "content": "双方同意继续合作。"}]

    def followup(*, messages, **kwargs):
        prompt = messages[0]["content"]
        assert archived in prompt
        assert "Answer questions about this simulation in English." in prompt
        assert "Preserve the original wording" in prompt
        assert messages[1] == history[0]
        return "The teams plan to publish their findings together."

    agent = ReportAgent(
        "local_archived", "sim_archived", "Summarize the research collaboration.",
        llm_client=SimpleNamespace(chat=followup), graph_tools=SimpleNamespace(),
    )
    result = agent.chat("What did they agree on?", history)
    assert result["response"] == "The teams plan to publish their findings together."
    assert report_path.read_bytes() == original
