"""Prepare only the pinned tokenizer and CPU graph. The serving process always loads offline."""
from huggingface_hub import hf_hub_download
import os

from ares.claim_review import MODEL, REVISION, ONNX, load


def main():
    cache = os.environ.get('ARES_CLAIM_MODEL_CACHE', 'state/claim-review')
    for filename in ('tokenizer.json', ONNX):
        hf_hub_download(MODEL, filename, revision=REVISION, cache_dir=cache, token=False)
    load()
    print('Verified offline claim-review model at revision', REVISION)


if __name__ == '__main__':
    main()
