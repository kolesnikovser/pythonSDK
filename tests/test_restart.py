from demo.runner import Stand


def test_separate_processes_and_reopened_database(tmp_path):
    with Stand(tmp_path) as stand:
        first = stand.step("save", "list")
    with Stand(tmp_path) as stand:
        hit = stand.step("recall")
        assert hit["revision"] == first["revision"] and hit["style"] == "list"
        assert hit["task_count"] == 3 and "- Написать отчёт" in hit["report"]
        assert "preference" not in hit
        assert stand.step("control")["matches"] == 0
        second = stand.step("save", "table")
        assert second["history"] == [first["revision"], second["revision"]]
        assert "| Написать отчёт |" in stand.step("recall")["report"]
        assert (tmp_path / "report.md").is_file()
