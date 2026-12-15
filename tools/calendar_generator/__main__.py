"""Command-line entry point; no firmware or global environment operations."""
import argparse
import json
from pathlib import Path
import sys

from .batch import copy_to_sd, generate, verify
from .core import initialize_exif, preflight, render_entry, resolve_config


def main(argv=None):
    parser = argparse.ArgumentParser(description='PhotoPainter 照片日历生成工具')
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve', help='打开本地预览界面')
    serve.add_argument('--port', type=int, default=8765)
    serve.add_argument('--photo-dir', default='')
    serve.add_argument('--start-date', default='')
    serve.add_argument('--end-date', default='')
    serve.add_argument('--mapping-mode', choices=['strict', 'cycle', 'hold', 'manual'], default='strict')
    serve.add_argument('--open', action='store_true')
    serve.add_argument('--test-mode', action='store_true', help='向界面传递测试标记，仍会实际读写文件')
    for name in ('check', 'generate', 'preview', 'initialize-exif'):
        command = commands.add_parser(name)
        command.add_argument('config', type=Path)
        if name != 'check':
            command.add_argument('--output', type=Path, required=True)
        if name == 'preview':
            command.add_argument('--date', required=True)
            command.add_argument('--index', type=int, default=1)
    check = commands.add_parser('verify')
    check.add_argument('output', type=Path)
    copy = commands.add_parser('copy-sd')
    copy.add_argument('output', type=Path)
    copy.add_argument('--card-root', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'serve':
            from .server import serve
            serve(args.port, args.photo_dir, args.start_date, args.end_date, args.mapping_mode, args.open, args.test_mode)
            return 0
        if args.command == 'verify':
            result = verify(args.output)
        elif args.command == 'copy-sd':
            result = copy_to_sd(args.output, args.card_root)
        else:
            config = json.loads(args.config.expanduser().read_text(encoding='utf-8'))
            if args.command == 'initialize-exif':
                from .batch import write_json
                result = initialize_exif(config)
                write_json(args.output.expanduser(), result['config'])
                result = {'config': str(args.output.resolve()), 'report': result['report'],
                          'empty_dates': result['empty_dates'], 'warnings': result['warnings']}
            elif args.command == 'generate':
                result = generate(config, args.output)
            else:
                resolved = resolve_config(config, allow_empty=args.command == 'preview')
                if args.command == 'check':
                    result = {'files': len(resolved['entries']), 'days': len({e['date'] for e in resolved['entries']}),
                              'warnings': resolved['warnings'] + preflight(resolved)}
                else:
                    entry = next((e for e in resolved['entries'] if e['date'] == args.date and e['index'] == args.index), None)
                    if entry is None:
                        raise ValueError('该日期或照片编号不存在')
                    image = render_entry(entry, resolved['config']['orientation'], resolved['config']['font'])
                    with args.output.expanduser().open('xb') as stream:
                        image.save(stream, format='BMP')
                    result = {'preview': str(args.output.resolve()), 'filename': entry['filename']}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f'错误：{exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
