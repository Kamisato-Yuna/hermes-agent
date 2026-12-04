"""Tests for TTS entry-point safety gates."""

from unittest.mock import patch

from tools import tts_tool
from speech.synthesis import speaker as tts_tool_speaker


def test_stream_tts_returns_without_speaking_when_semantic_rewrite_enabled():
    import queue
    import threading

    from speech.synthesis.speaker import stream_tts_to_speaker

    done = threading.Event()
    q = queue.Queue()
    q.put(None)

    with patch.object(
        tts_tool,
        "_load_tts_config",
        return_value={"spoken_rewrite": {"enabled": True}},
    ), patch("speech.synthesis.streaming.resolve_streaming_provider") as resolve:
        stream_tts_to_speaker(q, threading.Event(), done)

    resolve.assert_not_called()
    assert done.is_set()


def test_stream_tts_keeps_legacy_path_when_semantic_rewrite_disabled():
    import queue
    import threading

    from speech.synthesis.speaker import stream_tts_to_speaker

    done = threading.Event()
    q = queue.Queue()
    q.put(None)

    with patch.object(
        tts_tool,
        "_load_tts_config",
        return_value={"spoken_rewrite": {"enabled": False}},
    ), patch("speech.synthesis.streaming.resolve_streaming_provider", return_value=None), patch.object(
        tts_tool_speaker, "_SyncSentencePipeline"
    ) as pipeline:
        stream_tts_to_speaker(q, threading.Event(), done)

    pipeline.assert_called_once()
    assert done.is_set()
