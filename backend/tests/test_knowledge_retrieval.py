import pytest
from app.knowledge_retrieval import chunks, vector_literal


def test_chunks_preserve_text_and_overlap():
    result = chunks("abcdefghijklmnop", size=8, overlap=2)
    assert result == ["abcdefgh", "ghijklmn", "mnop"]
    assert result[0][-2:] == result[1][:2]


def test_invalid_vectors_and_chunk_settings_are_rejected():
    with pytest.raises(ValueError):
        vector_literal([1.0])
    with pytest.raises(ValueError):
        vector_literal([float("nan")] * 1536)
    with pytest.raises(ValueError):
        chunks("test", size=2, overlap=2)
