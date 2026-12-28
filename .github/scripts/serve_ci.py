"""로컬 CI 서버. 실제 키와 외부 모델 없이 HTTP 경계까지 확인한다."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def mock_reply(**kwargs):
    # tests/test_http.py의 고정 예시만 취급한다. 낯선 발화에는 성공을 돌려주지 않는다.
    message = json.loads(kwargs["messages"][-1]["content"])
    sample = json.loads((ROOT / "examples/korail-ai/ok01-intent-new.request.json").read_text(encoding="utf-8"))
    if any(message.get(k) != v for k, v in sample.items()):
        raise ValueError("No offline fixture for this request")
    slots = {"departure": "서울", "arrival": "대전", "passengers": "2", "date": "2026-12-05"}
    result = {
        "kind": "new", "change_target": None, "notices": [], "candidates": [], "out_of_scope": None, "open_only": False,
        "goal": {"package": "com.korail.talk", "app_name": None, "task": "book_ticket",
                 "slots": [{"name": k, "value": v} for k, v in slots.items()]},
    }
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(result))],
                           usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
                                                 cache_creation_input_tokens=0))


def start():
    import main
    uvicorn.run(main.app, host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    os.environ.update(PYTHON_DOTENV_DISABLED="1", ANTHROPIC_API_KEY="offline-test-only")
    with patch("dotenv.load_dotenv"), patch("anthropic.Anthropic") as client:
        client.return_value.with_options.return_value.messages.create.side_effect = mock_reply
        start()
