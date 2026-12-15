from pathlib import Path
import subprocess
import sys

from PIL import Image
import pytest

from tools.calendar_generator.core import validate_bmp


SCRIPT = Path(__file__).resolve().parents[1] / 'tools/image-converter/convert.py'


def run(source, *options, check=True):
    return subprocess.run([sys.executable, SCRIPT, source, *options], cwd=source.parent,
                          capture_output=True, text=True, check=check)


@pytest.mark.parametrize('size,options,expected', [
    ((121, 90), [], (800, 480)),
    ((90, 121), [], (480, 800)),
    ((90, 90), [], (480, 800)),
    ((90, 121), ['--dir', 'landscape'], (800, 480)),
    ((121, 90), ['--dir', 'portrait'], (480, 800)),
])
def test_scale_is_centered_and_preserves_original(tmp_path, size, options, expected):
    source = tmp_path / 'test image.01.png'
    image = Image.new('RGB', size, 'red')
    image.paste('blue', (size[0] // 3, 0, size[0] * 2 // 3, size[1]))
    image.save(source)
    before = source.read_bytes()
    output = tmp_path / 'test image.01_scale_output.bmp'
    output.write_bytes(b'old output')
    run(source, *options)
    info = validate_bmp(output)
    assert (info['width'], info['height']) == expected
    with Image.open(output) as result:
        assert result.getpixel((result.width // 2, result.height // 2)) == (0, 0, 255)
        assert (255, 255, 255) not in {color for _, color in result.getcolors()}
    assert source.read_bytes() == before


def test_cut_pads_white_and_dither_is_optional(tmp_path):
    source = tmp_path / 'sample.png'
    Image.new('RGB', (100, 100), '#808080').save(source)
    output = tmp_path / 'sample_cut_output.bmp'
    run(source, '--dir', 'landscape', '--mode', 'cut', '--dither', '0')
    validate_bmp(output)
    with Image.open(output) as result:
        assert result.getpixel((0, 240)) == (255, 255, 255)
        assert len(result.crop((160, 0, 640, 480)).getcolors()) == 1
    run(source, '--dir', 'landscape', '--mode', 'cut', '--dither', '3')
    validate_bmp(output)
    with Image.open(output) as result:
        assert len(result.crop((160, 0, 640, 480)).getcolors()) > 1


def test_output_cannot_overwrite_source_through_link(tmp_path):
    source = tmp_path / 'sample.png'
    Image.new('RGB', (5, 5)).save(source)
    before = source.read_bytes()
    output = tmp_path / 'sample_scale_output.bmp'
    output.hardlink_to(source)
    assert run(source, check=False).returncode != 0
    assert source.read_bytes() == before
