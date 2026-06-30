"""Optional lightweight semantic layer (model2vec static embeddings). Graceful if absent."""
import numpy as np
_MODEL = None
_OK = None

def available():
    global _OK, _MODEL
    if _OK is None:
        try:
            from model2vec import StaticModel
            _MODEL = StaticModel.from_pretrained("minishlab/potion-base-8M")
            _OK = True
        except Exception:
            _OK = False
    return _OK

def embed(texts):
    v = np.asarray(_MODEL.encode(list(texts)), dtype="float32")
    n = np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
    return v / n
