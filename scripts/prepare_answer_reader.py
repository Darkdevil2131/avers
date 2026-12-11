"""Fetch pinned redistributable model artifacts; never execute remote code."""

import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from scripts.answer_span_candidate import check_file, REPO, REVISION, SOURCE_FILES


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('directory', type=Path)
    args = cli.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    for remote, local, digest, size in SOURCE_FILES:
        dest = args.directory / local
        if dest.exists():
            check_file(dest, digest, size)
            continue
        url = f'https://huggingface.co/{REPO}/resolve/{REVISION}/{remote}?download=true'
        with NamedTemporaryFile(dir=args.directory, delete=False) as temporary:
            path = Path(temporary.name)
            try:
                with urlopen(url, timeout=60) as response:
                    remaining = size
                    while remaining:
                        data = response.read(min(remaining, 1_048_576))
                        if not data:
                            break
                        temporary.write(data)
                        remaining -= len(data)
                    if response.read(1):
                        raise ValueError('Oversized answer reader artifact')
                temporary.flush()
                check_file(path, digest, size)
                path.replace(dest)
            finally:
                path.unlink(missing_ok=True)
        print(f'Verified pinned {local}')


if __name__ == '__main__':
    main()
