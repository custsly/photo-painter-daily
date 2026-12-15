"""Single-image PhotoPainter (B) CLI compatible with the Waveshare tool.

For the original utility and its provenance see docs/DEVELOPMENT.md.
"""
import argparse
from pathlib import Path

from PIL import Image, ImageOps


SIZES = {'portrait': (480, 800), 'landscape': (800, 480)}
# Keep yellow ahead of red for ties in the single-image converter.
COLORS = bytes.fromhex('000000 ffffff ffff00 ff0000 0000ff 00ff00')


def frame(image, size, mode):
    if mode == 'cut':
        # The original CLI calls its white letterbox mode "cut".
        return ImageOps.pad(image, size, color='white')

    width, height = size
    factor = max(width / image.width, height / image.height)
    scaled = image.resize((int(image.width * factor), int(image.height * factor)))
    # An odd extra pixel is cropped from the left or top.
    canvas = Image.new('RGB', size, 'white')
    canvas.paste(scaled, ((width - scaled.width) // 2, (height - scaled.height) // 2))
    return canvas


def convert(source: Path, direction: str | None, mode: str, dither: int) -> Path:
    target = source.with_name(f'{source.stem}_{mode}_output.bmp')
    if target.is_symlink() or (target.exists() and target.samefile(source)):
        raise ValueError('输出文件是符号链接或与原图指向同一文件')
    with Image.open(source) as image:
        if direction is None:
            direction = 'landscape' if image.width > image.height else 'portrait'
        picture = frame(image.convert('RGB'), SIZES[direction], mode)

    palette = Image.new('P', (1, 1))
    palette.putpalette(COLORS.ljust(256 * 3, b'\0'))
    pixels = picture.quantize(palette=palette, dither=Image.Dither(dither))
    pixels.convert('RGB').save(target, format='BMP')
    return target


def main():
    parser = argparse.ArgumentParser(description='将单张照片转换为六色 BMP，覆盖原图旁的同名转换结果')
    parser.add_argument('image_file', type=Path)
    parser.add_argument('--dir', choices=SIZES, help='默认按原图宽高选择方向')
    parser.add_argument('--mode', choices=('scale', 'cut'), default='scale',
                        help='scale 居中裁切，cut 完整显示并补白')
    parser.add_argument('--dither', type=int, choices=(0, 3), default=3,
                        help='0 关闭抖动，3 使用 Floyd–Steinberg 抖动')
    args = parser.parse_args()
    try:
        target = convert(args.image_file, args.dir, args.mode, args.dither)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f'Successfully converted {args.image_file} to {target}')


if __name__ == '__main__':
    main()
