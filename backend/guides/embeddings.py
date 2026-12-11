"""
다국어 문장 임베딩 (ONNX Runtime, CPU).

한국어 질문으로 영문 문서를 찾아야 하므로 다국어 모델만 쓴다. 모델은 HuggingFace 저장소가 함께 배포하는
ONNX 파일(onnx/model.onnx)과 토크나이저(tokenizer.json)를 처음 쓸 때 한 번 내려받아(HuggingFace 캐시)
프로세스 안에 두고 재사용한다. PyTorch·sentence-transformers 없이 sentence-transformers와 같은 순서로 계산한다:
토큰화(최대 길이에서 자름) → 모델 → 풀링(평균 또는 CLS) → 길이 1로 정규화. 벡터는 코사인 유사도로 비교한다.
"""

import os
from dataclasses import dataclass
from functools import lru_cache

from django.conf import settings


@dataclass(frozen=True)
class EmbeddingModel:
    name: str
    dimensions: int
    # E5 계열은 질의·문서 앞에 정해진 접두어를 붙여야 성능이 나온다.
    query_prefix: str = ""
    passage_prefix: str = ""
    # sentence-transformers 설정(1_Pooling/config.json, sentence_bert_config.json)과 같은 값
    pooling: str = "mean"  # mean: 패딩을 뺀 토큰 평균 / cls: 첫 토큰
    max_length: int = 512
    # 내려받을 저장소 판. 저장된 벡터를 만든 모델과 같은 판을 쓰도록 고정한다(None이면 최신).
    revision: str | None = None


MODELS = {
    model.name: model
    for model in (
        EmbeddingModel(
            "intfloat/multilingual-e5-small", 384, "query: ", "passage: ",
            revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
        ),
        EmbeddingModel("intfloat/multilingual-e5-base", 768, "query: ", "passage: "),
        EmbeddingModel("BAAI/bge-m3", 1024, pooling="cls", max_length=8192),
        EmbeddingModel("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", 384, max_length=128),
    )
}


def current_model():
    """서비스가 쓰는 모델 (settings.GUIDES_EMBEDDING_MODEL). 저장된 벡터와 같은 모델이어야 한다."""
    return MODELS[settings.GUIDES_EMBEDDING_MODEL]


@dataclass
class _Runtime:
    session: object
    tokenizer: object
    input_names: tuple


@lru_cache(maxsize=2)
def _load(name):
    # 실제로 쓸 때만 불러온다(테스트·관리 명령 대부분은 모델이 필요 없다).
    import onnxruntime
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError
    from tokenizers import Tokenizer

    model = MODELS[name]
    # 큰 모델은 가중치를 onnx/model.onnx_data로 나눠 두므로 함께 받는다.
    # 이미 받아 둔 파일이 있으면 네트워크에 묻지 않고 캐시(hf-cache 볼륨)에서 바로 연다.
    files = {"repo_id": name, "revision": model.revision,
             "allow_patterns": ["onnx/model.onnx", "onnx/model.onnx_data", "tokenizer.json"]}
    try:
        folder = snapshot_download(**files, local_files_only=True)
    except LocalEntryNotFoundError:
        folder = None
    # 같은 판의 다른 파일(예: 예전 PyTorch 가중치)만 받아 둔 폴더일 수 있어 필요한 파일이 있는지 확인한다.
    if not folder or not all(os.path.exists(f"{folder}/{path}") for path in ("onnx/model.onnx", "tokenizer.json")):
        folder = snapshot_download(**files)
    tokenizer = Tokenizer.from_file(f"{folder}/tokenizer.json")
    tokenizer.enable_truncation(max_length=model.max_length)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
    options = onnxruntime.SessionOptions()
    # 가중치를 연산용으로 한 번 더 복사해 두는 사전 패킹과, 한 번 커진 뒤 줄지 않는 메모리 풀을 끈다.
    # 측정 결과 로딩이 빨라지고(약 6초 → 1초) 긴 문서 묶음을 처리할 때 최대 메모리가 약 0.5GB 줄었다. 결과 벡터는 같다.
    options.add_session_config_entry("session.disable_prepacking", "1")
    options.enable_cpu_mem_arena = False
    session = onnxruntime.InferenceSession(f"{folder}/onnx/model.onnx", options, providers=["CPUExecutionProvider"])
    return _Runtime(session, tokenizer, tuple(item.name for item in session.get_inputs()))


def _encode(runtime, texts, pooling, batch_size=32):
    import numpy as np

    vectors = []
    for start in range(0, len(texts), batch_size):
        # sentence-transformers(transformers 토크나이저)는 끝 공백에 토큰을 만들지 않는다. 같은 토큰을 만들도록 끝 공백을 뗀다.
        encodings = runtime.tokenizer.encode_batch([text.rstrip() for text in texts[start:start + batch_size]])
        ids = np.array([e.ids for e in encodings], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in runtime.input_names:
            feeds["token_type_ids"] = np.zeros_like(ids)
        hidden = runtime.session.run(None, {key: feeds[key] for key in runtime.input_names})[0]
        if pooling == "cls":
            pooled = hidden[:, 0]
        else:
            weights = mask[:, :, None].astype(hidden.dtype)
            pooled = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        vectors.extend(pooled / np.clip(norms, 1e-12, None))
    return vectors


def embed_passages(texts, model=None, batch_size=32):
    model = model or current_model()
    vectors = _encode(_load(model.name), [model.passage_prefix + text for text in texts], model.pooling, batch_size)
    return [vector.tolist() for vector in vectors]


def embed_query(text, model=None):
    model = model or current_model()
    return _encode(_load(model.name), [model.query_prefix + text], model.pooling)[0].tolist()
