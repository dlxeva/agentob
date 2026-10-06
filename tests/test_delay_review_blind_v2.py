"""Exercise selectors against real markup and preserve the frozen renderer."""

import copy
from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("delay_review_blind_v2", ROOT / "player/build_delay_review_blind_v2.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
fixture_spec = importlib.util.spec_from_file_location("frozen_delay_review_tests", ROOT / "tests/test_delay_review.py")
fixtures = importlib.util.module_from_spec(fixture_spec)
fixture_spec.loader.exec_module(fixtures)
payloads = fixtures.payloads


class MarkupNodes(HTMLParser):
    def __init__(self):
        super().__init__()
        self.nodes, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        index = len(self.nodes)
        self.nodes.append({"tag":tag, "id":props.get("id"), "className":props.get("class", ""),
                           "parent":self.stack[-1] if self.stack else None})
        if tag not in {"input","meta","link","br","img","hr"}:
            self.stack.append(index)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.nodes[self.stack[i]]["tag"] == tag:
                del self.stack[i:]
                break


@pytest.mark.parametrize("blind", [False,True])
def test_real_selectors_hide_only_viewing_feedback_and_preserve_controls(payloads, blind):
    node = shutil.which("node")
    if not node: pytest.skip("Node required for controller behavior")
    study, _world, _ = builder.base_builder.prepare_study(*payloads)
    rendered = builder.render_review(study,builder.base_builder.blind_mapping(study))
    markup = MarkupNodes()
    markup.feed(rendered)
    script = builder.BLIND_UI_SCRIPT.replace("applyViewerBlinding(BLIND, document, $);", "")
    program = """
const nodes=DATA;
for(const n of nodes){n.hidden=false;n.style={};n.setAttribute=(k,v)=>n[k]=v;n.closest=(tag)=>{let p=n;while(p){if(p.tag===tag)return p;p=nodes[p.parent];}return null;};}
const get=id=>nodes.find(n=>n.id===id);
const doc={body:{dataset:{}},querySelectorAll:s=>nodes.filter(n=>s==='.result-card'&&n.className.split(' ').includes('result-card')),querySelector:s=>nodes.find(n=>n.tag===s)};
SCRIPT
applyViewerBlinding(BLIND,doc,get);
const hidden=n=>n.hidden||((n.parent!==null)&&hidden(nodes[n.parent]));
process.stdout.write(JSON.stringify({feedback:['resultMiss','resultPredict','resultKind','changes','decision'].map(id=>hidden(get(id))),controls:['target','screen','play','view','speed','timeline','rounds','clock'].map(id=>hidden(get(id))),inlineHidden:nodes.filter(n=>n.hidden).every(n=>n.style.display==='none'),title:doc.title??null}));
""".replace("DATA",json.dumps(markup.nodes)).replace("SCRIPT",script).replace("BLIND",str(blind).lower())
    result=json.loads(subprocess.run([node,"-e",program],check=True,text=True,capture_output=True).stdout)
    assert result["feedback"] == [blind]*5
    assert result["controls"] == [False]*8
    assert result["inlineHidden"] is True
    assert result["title"] == ("AgentOB · 匿名回放" if blind else None)


def test_payload_and_original_renderer_are_unchanged_and_future_reasons_removed(payloads):
    before=copy.deepcopy(payloads)
    study,world,_=builder.base_builder.prepare_study(*payloads)
    mapping=builder.base_builder.blind_mapping(study)
    original=builder.base_builder.render_review(study,mapping)
    rendered=builder.render_review(study,mapping)
    assert rendered.replace(builder.BLIND_UI_SCRIPT,"") == original
    assert builder.base_builder.render_review is builder._BASE_RENDER_REVIEW
    assert fixtures.embedded_data(rendered) == fixtures.embedded_data(original)
    assert payloads == before
    for secret in ("FUTURE_KILLER_SECRET","future death","future_cutoff_tick","model_score"):
        assert secret not in rendered and secret not in json.dumps(world)


def test_build_restores_original_renderer_and_binds_real_wrapper_receipt(tmp_path,monkeypatch):
    original_render=builder.base_builder.render_review
    def fake_build(study,world,out):
        assert builder.base_builder.render_review is builder.render_review
        out.mkdir()
        return {"builder":builder.base_builder.fingerprint(ROOT/"player/build_delay_review.py")}
    monkeypatch.setattr(builder.base_builder,"build",fake_build)
    out=tmp_path/"out"
    receipt=builder.build(tmp_path/"study.json",tmp_path/"world.json",out)
    assert builder.base_builder.render_review is original_render
    assert receipt["builder"]["path"] == str(ROOT/"player/build_delay_review.py")
    assert receipt["wrapper"] == builder.base_builder.fingerprint(ROOT/"player/build_delay_review_blind_v2.py")
    assert receipt["blind_ui_contract"]["human_blind_review_completed"] is False
    assert json.loads((out/"review-receipt.json").read_text()) == receipt


def test_failed_build_restores_original_renderer(monkeypatch,tmp_path):
    original=builder.base_builder.render_review
    def failure(*args):
        assert builder.base_builder.render_review is builder.render_review
        raise ValueError("fixture build fails")
    monkeypatch.setattr(builder.base_builder,"build",failure)
    with pytest.raises(ValueError,match="fixture build fails"):
        builder.build(tmp_path/"study.json",tmp_path/"world.json",tmp_path/"out")
    assert builder.base_builder.render_review is original
