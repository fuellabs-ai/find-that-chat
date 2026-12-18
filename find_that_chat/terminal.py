"""Terminal commands. Never execute a resume command or print raw chat controls."""
import argparse
import json
import os
import re
import sys
import unicodedata

from . import __version__
from .api import download_model, search, writer_lock
from .download import cached_model, remove_model, SCAN_NOTICE
from .errors import FindThatChatError


def terminal_text(value: str) -> str:
    """Remove ANSI/OSC sequences and Unicode/control characters before display."""
    value = re.sub(r'\x1b\][\s\S]*?(?:\x07|\x1b\\|$)', '', value)
    value = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', value)
    value = re.sub(r'\x1b(?:[@-_]|.)', '', value)
    return ''.join(' ' if ch in '\n\r\t' else ch for ch in value
                   if ch in '\n\r\t' or not unicodedata.category(ch).startswith('C'))


class Progress:
    def __init__(self):
        self.previous = None

    def __call__(self, event):
        if 'label' in event:
            text = event['label']
        elif 'files_read' in event:
            text = f"Added {event['files_read']} / {event['of']} chats."
        elif 'pieces_embedded' in event:
            text = f"Embedded {event['pieces_embedded']} / {event['of']} passages; progress saved."
        elif event.get('files_to_read'):
            text = f"Updating {event['files_to_read']} chats."
        else:
            return
        if text != self.previous:
            print(terminal_text(text), file=sys.stderr, flush=True)
            self.previous = text


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog='ftc')
    parser.add_argument('--version', action='version', version=f'find-that-chat {__version__}')
    sub = parser.add_subparsers(dest='command', required=True)
    find = sub.add_parser('search', help='Search saved chats locally')
    find.add_argument('query')
    find.add_argument('--json', action='store_true', help='Write JSON only to stdout')
    find.add_argument('--by', choices=('auto', 'meaning', 'words'), default='auto')
    find.add_argument('--limit', type=int, default=5)
    find.add_argument('--app', choices=('claude', 'codex'))
    for name in ('project', 'after', 'before'):
        find.add_argument('--'+name)
    find.add_argument('--no-refresh', action='store_true')
    download = sub.add_parser('download-model', help='Download the optional 145 MB model')
    download.add_argument('--yes', action='store_true')
    download.add_argument('--scan', action='store_true', help='Explicitly start a background meaning scan after download')
    sub.add_parser('remove-model', help='Remove the model and partial downloads; keep chats')
    scan = sub.add_parser('scan', help='Finish the meaning scan, with saved progress')
    actions = scan.add_mutually_exclusive_group()
    for name in ('background', 'status', 'stop'):
        actions.add_argument('--'+name, action='store_true')
    args = parser.parse_args(argv)
    if args.command == 'search':
        if args.limit < 1:
            parser.error('--limit must be at least 1')
        try:
            matches = search(args.query, by=args.by, limit=args.limit, app=args.app,
                             project=args.project, after=args.after, before=args.before,
                             refresh=not args.no_refresh, progress=Progress())
        except ValueError as error:
            parser.error(str(error))
        line='Search by '+matches.mode+'.'
        if matches.note:
            if 'Search by meaning is ' in matches.note:
                readiness=matches.note.split('Search by meaning is ',1)[1].split(' ready.',1)[0]
                line+=f' Search by meaning is {readiness} ready; run ftc scan to finish.'
            elif 'storage limit' in matches.note.lower() or 'Low disk space' in matches.note:
                line+=' '+matches.note
            elif 'updating the index' in matches.note:
                line+=' Reading saved progress while a scan runs.'
            elif 'No chats are saved for search by meaning' in matches.note:
                line+=' No meaning scan is ready; run ftc scan.'
        print(line, file=sys.stderr)
        if args.json:
            # JSON escapes controls; strip them as well before sending chat data to a terminal.
            rows = [{key: terminal_text(value) if isinstance(value, str) else value
                     for key, value in row.to_dict().items()} for row in matches]
            print(json.dumps({'mode': matches.mode, 'results': rows}, ensure_ascii=False))
        else:
            for row in matches:
                print(terminal_text(row.title))
                print(terminal_text(f'  {row.app} | {row.project or "Project unavailable"} | {row.date or "Date unavailable"}'))
                excerpt = terminal_text(row.text)
                print('  '+excerpt[:240]+('…' if len(excerpt) > 240 else ''))
                print('  '+terminal_text(row.resume_command or 'Resume command unavailable'))
            if not matches:
                print('No matches.')
    elif args.command == 'download-model':
        if not args.yes:
            print('Download HobbyLM-Embed once (145 MB)? [y/N] ', end='', file=sys.stderr, flush=True)
            try:
                answer = input()
            except EOFError:
                answer = ''
            if answer.strip().lower() not in ('y', 'yes'):
                print('Kept search by words.', file=sys.stderr)
                return
        download_model(progress=Progress())
        print('The model is saved locally.', file=sys.stderr)
        print(SCAN_NOTICE, file=sys.stderr)
        begin=args.scan
        if not begin and not args.yes and sys.stdin.isatty():
            print('Start a low-priority background meaning scan now? You can stop it with ftc scan --stop. [y/N] ', end='', file=sys.stderr, flush=True)
            try:begin=input().strip().lower() in ('y','yes')
            except EOFError:pass
        if begin:
            from ._scan import start, describe
            print(describe(start()), file=sys.stderr)
    elif args.command == 'scan':
        from . import _scan
        if args.status:print(_scan.describe(_scan.status()), file=sys.stderr)
        elif args.stop:print(_scan.describe(_scan.stop()), file=sys.stderr)
        elif args.background:print(_scan.describe(_scan.start()), file=sys.stderr)
        else:
            previous=[None]
            def progress(value):
                line=_scan.describe(value)
                if line!=previous[0]:print(line,file=sys.stderr,flush=True);previous[0]=line
            _scan.foreground(progress)
    else:
        with writer_lock() as acquired:
            if not acquired:
                raise FindThatChatError('The web page or another search is running. Close it before removing the model.')
            remove_model()
        print('Model removed. Your chats and index were kept.', file=sys.stderr)
