"""多语 E5 在本机生成向量，Chroma 只保留当前服务的内存集合。"""

from functools import lru_cache

import numpy as np

from app.config import BACKEND_ROOT

MODEL = BACKEND_ROOT / "var" / "e5"


@lru_cache(maxsize=1)
def runtime():
    """可选依赖延迟加载。禁止自动下载模型，也不上传任何源码片段。"""
    import chromadb
    import onnxruntime as ort
    from chromadb.config import Settings
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    model = ort.InferenceSession(str(MODEL / "model_quantized.onnx"), options,
                                 providers=["CPUExecutionProvider"])
    db = chromadb.EphemeralClient(Settings(anonymized_telemetry=False))
    return tokenizer, model, db


def embed(texts: list[str]) -> list[list[float]]:
    """按注意力掩码平均池化，再归一化，避免补齐字符影响相似度。"""
    tokenizer, model, _ = runtime()
    batch = tokenizer.encode_batch(texts)
    ids = np.array([item.ids for item in batch], dtype=np.int64)
    mask = np.array([item.attention_mask for item in batch], dtype=np.int64)
    hidden = model.run(None, {"input_ids": ids, "attention_mask": mask,
                              "token_type_ids": np.zeros_like(ids)})[0]
    vectors = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
    return (vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)).tolist()


def nearest(key: str, passages: dict[str, str], query: str) -> list[str]:
    """仅存向量与符号编号。中途失败时下次重建，避免使用半份集合。"""
    if not (MODEL / "model_quantized.onnx").is_file() or not (MODEL / "tokenizer.json").is_file():
        raise FileNotFoundError("本机未安装语义模型")
    _, _, db = runtime()
    collection = db.get_or_create_collection(key, embedding_function=None, metadata={"hnsw:space": "cosine"})
    ids = list(passages)
    if collection.count() != len(ids):
        for start in range(0, len(ids), 12):
            chunk = ids[start:start + 12]
            collection.upsert(ids=chunk, embeddings=embed(["passage: " + passages[i] for i in chunk]))
    # 多个切片可命中同一父函数。按首个命中去重后再分配名次。
    vector = embed(["query: " + query])
    size = min(40, len(ids))
    while True:
        hits = collection.query(query_embeddings=vector, n_results=size, include=[])["ids"][0]
        parents = list(dict.fromkeys(hit.split(":")[0] for hit in hits))
        if len(parents) >= 20 or size == len(ids):
            return parents[:20]
        size = min(size * 2, len(ids))
