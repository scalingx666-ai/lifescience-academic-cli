from paper_cli.config import Config
from paper_cli.sources import mesh


class FakeHttp:
    def __init__(self):
        self.calls = []

    def get_json(self, url, params=None, source=None, **kwargs):
        self.calls.append((url, params or {}))
        if "esearch.fcgi" in url:
            return {"esearchresult": {"idlist": ["68056731"]}}
        return {
            "result": {
                "uids": ["68056731"],
                "68056731": {
                    "ds_meshui": "D003920",
                    "ds_meshterms": ["Diabetes Mellitus"],
                    "ds_recordtype": "descriptor",
                    "ds_idxlinks": [{"treenum": "C18.452.394.750"}],
                },
            }
        }


def test_mesh_descriptor_ui_is_resolved_before_summary():
    http = FakeHttp()
    rows = mesh.summary(["D003920"], http, Config())

    assert rows[0]["ui"] == "D003920"
    assert rows[0]["name"] == "Diabetes Mellitus"
    assert rows[0]["tree_numbers"] == ["C18.452.394.750"]
    assert "esearch.fcgi" in http.calls[0][0]
    assert http.calls[0][1]["term"] == "D003920[UI]"
    assert "esummary.fcgi" in http.calls[1][0]
