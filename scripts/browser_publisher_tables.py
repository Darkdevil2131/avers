"""Replay the draft-review table panel with pinned publisher PDFs in Chromium."""

import argparse
from hashlib import sha256
from pathlib import Path
import secrets
from socket import socket
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep

from playwright.sync_api import expect, sync_playwright
from uvicorn import Config, Server

from ares.api import create_app
from scripts.replay_publisher_tables import SOURCES

FIELD_LABELS = {
    'page': 'PDF file page (starting at 1)', 'table': 'Table label',
    'scope': 'Words from the caption', 'row': 'Exact row label', 'column': 'Exact column heading',
}


def replay(paths, chromium=None):
    for file, (_, _, digest, _, _, _) in zip(paths, SOURCES, strict=True):
        assert sha256(file.read_bytes()).hexdigest() == digest, f'Unexpected publisher bytes for {file.name}'
    token = secrets.token_hex(24)
    with TemporaryDirectory(prefix='ares-browser-originals-') as directory, socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
        app = create_app(Path(directory) / 'workspace.db', {'reviewer': token}, auto_process=False)
        server = Server(Config(app, log_level='warning'))
        thread = Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        try:
            wait_until = monotonic() + 10
            while not server.started and thread.is_alive() and monotonic() < wait_until:
                sleep(0.05)
            assert server.started, 'Disposable API did not start'
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chromium, args=['--enable-unsafe-swiftshader'])
                page = browser.new_page(accept_downloads=True, reduced_motion='reduce')
                page.set_default_timeout(20_000)
                page.goto(f'http://127.0.0.1:{port}', wait_until='domcontentloaded')
                page.get_by_label('Access token').fill(token)
                page.get_by_role('button', name='Open workspace', exact=False).click()
                page.get_by_role('button', name='Choose a project', exact=False).click()
                page.get_by_label('New project').fill('Original PDF table review')
                page.get_by_role('button', name='Create project').click()

                for file, (title, *_) in zip(paths, SOURCES, strict=True):
                    page.get_by_role('button', name='Add source', exact=False).click()
                    page.get_by_role('button', name='Upload a PDF', exact=True).click()
                    page.get_by_label('PDF file', exact=True).set_input_files(file)
                    page.get_by_label('Title', exact=True).fill(title)
                    page.get_by_label('License or permission').fill('Private lookup of publisher original')
                    page.get_by_role('button', name='Upload PDF', exact=True).click()
                    expect(page.get_by_role('heading', name='Review a draft claim')).to_be_visible(timeout=90_000)
                    page.get_by_role('button', name='Close dialog').click()

                # Reopen the second original as a draft; the first original is a separate project source.
                page.get_by_role('button', name='Source library', exact=False).click()
                draft = page.get_by_role('article').filter(has=page.get_by_role('heading', name='ELMo', exact=True))
                draft.get_by_role('button', name='Review draft claims').click()
                dialog = page.get_by_role('dialog')
                dialog.get_by_text('Check a value in an original PDF table', exact=True).click()
                result = dialog.get_by_role('region', name='Original PDF table cell')

                writes = []
                page.on('request', lambda req: writes.append(req.method)
                        if req.method in {'POST', 'PUT', 'PATCH', 'DELETE'} else None)
                button = dialog.get_by_role('button', name='Look up exact table cell')

                def lookup(query):
                    for field, label in FIELD_LABELS.items():
                        dialog.get_by_label(label, exact=True).fill(str(query[field]))
                    button.click()

                for path, (title, _, digest, target, expected, negatives) in zip(paths, SOURCES, strict=True):
                    label = title + (' (current draft)' if title == 'ELMo' else '')
                    dialog.get_by_label('PDF to inspect').select_option(label=label)
                    if title == 'ELMo':
                        expect(dialog.get_by_role('note')).to_contain_text('not independent evidence')
                    else:
                        expect(dialog.get_by_role('note')).to_have_count(0)
                    for column, value in expected.items():
                        lookup(target | {'column': column})
                        expect(result.get_by_role('status')).to_have_text(
                            f"{value} · PDF page {target['page']}, {target['table']}")
                        expect(result).to_contain_text('not a verdict')
                    result.get_by_text('Exact source location and provenance', exact=True).click()
                    expect(result.get_by_text(digest, exact=True)).to_be_visible()
                    with page.expect_download() as received:
                        dialog.get_by_role('button', name='Download selected original PDF').click()
                    assert received.value.path().read_bytes() == path.read_bytes()

                    for mismatch in negatives:
                        lookup(target | mismatch)
                        expect(dialog.get_by_text('Inconclusive: no unique cell', exact=False)).to_be_visible()
                        expect(result).to_have_count(0)
                assert not writes, 'The table inspection must not change the draft, queue, or report'
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=15)
    print('Browser verified four exact cells, ten inconclusive controls, two unchanged original downloads, and no writes.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('multinews', type=Path)
    parser.add_argument('elmo', type=Path)
    parser.add_argument('--chromium', help='Use an existing Chromium executable instead of the Playwright-managed browser.')
    args = parser.parse_args()
    replay([args.multinews, args.elmo], args.chromium)
