"""The Python examples of the README and of the skill run as they are printed."""

import re
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


def blocks(name):
    """The Python code of a document, without the indentation of a list."""
    found = re.findall(r"(?ms)^( *)```python\n(.*?)^ *```", (ROOT / name).read_text(encoding="utf-8"))
    return [re.sub(rf"(?m)^{indent}", "", code) for indent, code in found]


class OrderModel:
    """Stands in for a model of pydantic."""

    @staticmethod
    def model_json_schema():
        return {"type": "object", "properties": {"id": {"type": "string"}, "note": {"type": "string"}}, "required": ["id"]}


def test_the_examples_of_the_readme():
    asked = []

    def create(**request):
        asked.append(request)
        return SimpleNamespace(output_text='{"id": "A-1", "note": null}')

    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    names = {"OrderModel": OrderModel, "client": client, "MODEL": "a model", "messages": [], "block": SimpleNamespace(input={"id": "A-2", "note": "soon"})}
    first, second = blocks("README.md")
    answer, tool = first.split("\ntool, adapted")
    exec(answer, names)
    assert (names["order"], names["errors"]) == ({"id": "A-1"}, [])
    sent = asked[0]["text"]["format"]["schema"]
    assert sent["required"] == ["id", "note"] and sent["additionalProperties"] is False
    exec("tool, adapted" + tool, names)
    assert (names["order"], names["errors"]) == ({"id": "A-2", "note": "soon"}, []) and names["tool"]["name"] == "create_order"
    exec(second, names)
    assert names["adapted"].parse('{"id": "A-3", "note": {"absent": true}}') == ({"id": "A-3"}, [])


def test_the_example_of_the_skill():
    names = {"schema": OrderModel.model_json_schema(), "answer_text": '{"id": "A-1", "note": null}'}
    code, = blocks("skills/brillq-schema/SKILL.md")
    exec(code, names)
    assert (names["data"], names["errors"]) == ({"id": "A-1"}, [])
