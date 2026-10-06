"""Isolated viewing-only anonymity wrapper; no human blind review is implied."""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("agentob_frozen_delay_review_base", HERE / "build_delay_review.py")
base_builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base_builder)
_BASE_RENDER_REVIEW = base_builder.render_review


BLIND_UI_SCRIPT = """// BEGIN_VIEWING_ONLY_BLIND_V2
function applyViewerBlinding(blind, doc, get){
 if(!blind)return;
 function hide(node){if(node){node.hidden=true;node.style.display='none';node.setAttribute('aria-hidden','true');}}
 for(const card of doc.querySelectorAll('.result-card'))hide(card);
 hide(get('resultKind')?.closest('section'));
 hide(get('changes')?.closest('section'));
 hide(get('decision'));
 doc.title='AgentOB · 匿名回放';
 doc.querySelector('h1').textContent='AgentOB · 匿名回放';
 doc.body.dataset.viewingOnlyAnonymized='true';
}
applyViewerBlinding(BLIND, document, $);
// END_VIEWING_ONLY_BLIND_V2
"""


def render_review(study: dict, mapping: dict) -> str:
    rendered = _BASE_RENDER_REVIEW(study, mapping)
    return base_builder.replace_once(rendered, "screen.onload=()=>", BLIND_UI_SCRIPT + "screen.onload=()=>")


def build(study_path: Path, world_path: Path, out: Path) -> dict:
    """Temporarily bind this renderer, restore it even when the build fails."""

    wrapper = base_builder.fingerprint(Path(__file__))
    previous = base_builder.render_review
    try:
        base_builder.render_review = render_review
        receipt = base_builder.build(study_path, world_path, out)
    finally:
        base_builder.render_review = previous
    base_builder.check_source(wrapper)
    receipt["wrapper"] = wrapper
    receipt["blind_ui_contract"] = {
        "version": "viewing_only_blind_v2", "enabled_by": "blind=1",
        "hidden": [".result-card", "#resultKind.closest(section)",
                   "#changes.closest(section)", "#decision"],
        "preserved": ["current_target", "camera", "playback_controls", "speed",
                      "timeline", "round_controls", "current_clock", "child_live_identity"],
        "scope": "display_anonymization_hide_scores_reasons_labels_and_recent_changes",
        "nonblind": "unchanged_original_renderer_behavior",
        "payload_remains_inspectable": True, "cryptographic_concealment": False,
        "unknown_outcomes_restored": False, "human_blind_review_completed": False,
    }
    receipt_path = out.resolve() / "review-receipt.json"
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--world", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.study, args.world, args.out)
