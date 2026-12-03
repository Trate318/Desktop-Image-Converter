"""Edge cases for core.py. Run from the repo root: python -m unittest discover tests"""
import os
import shutil
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image, ImageCms  # noqa: E402

import core as core_module  # noqa: E402
from core import UserFacingError, clean_stem, encode, open_image, write_unique  # noqa: E402

FORMATS = ['jpg', 'png', 'heic']


class FakeGui:
    def __init__(self):
        self.name, self.type = '', None
        self.status, self.kind, self.shown = '', None, None
        self.field, self.reveal = None, False
        self.name_field = object()

    def display_image_name(self, filename):
        self.name = os.path.splitext(filename)[0]

    def display_image(self, img):
        assert img.mode in ('RGB', 'RGBA'), img.mode
        self.shown = img

    def get_filename_text(self):
        return self.name

    def get_current_type(self):
        return self.type

    def set_format(self, ext):
        self.type = ext

    def show_status(self, message, kind='info', busy=False, field=None, reveal=False):
        self.status, self.kind, self.field, self.reveal = message, kind, field, reveal

    def clear_status(self):
        self.show_status('')

    def split_drop_data(self, data):
        import tkinter
        return list(tkinter.Tcl().splitlist(data))

    def is_name_field(self, widget):
        return widget is self.name_field


class Fixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.dir = cls.tmp.name
        cls.downloads = os.path.join(d, 'Downloads')
        os.makedirs(cls.downloads)

        def path(name):
            return os.path.join(d, name)

        # 40x20 stored sideways with EXIF orientation 6, like a portrait iPhone JPEG
        rotated = Image.new('RGB', (40, 20), (200, 30, 30))
        exif = Image.Exif()
        exif[0x0112] = 6
        rotated.save(path('rotated.jpg'), exif=exif.tobytes())

        alpha = Image.new('RGBA', (20, 20), (0, 128, 0, 0))
        alpha.paste((0, 128, 0, 255), (5, 5, 15, 15))
        alpha.save(path('alpha.png'))

        palette = Image.new('P', (20, 20), 0)
        palette.putpalette([255, 0, 0, 0, 0, 255] + [0] * 762)
        palette.save(path('palette.png'), transparency=0)

        Image.new('LA', (20, 20), (120, 128)).save(path('gray-alpha.png'))
        Image.new('I;16', (20, 20), 32768).save(path('gray16.png'))
        Image.new('CMYK', (20, 20), (0, 100, 100, 0)).save(path('cmyk.jpg'))
        Image.new('RGBA', (20, 20), (250, 40, 40, 100)).save(path('alpha.heic'))

        cls.icc = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        Image.new('RGB', (20, 20), (250, 40, 40)).save(path('profiled.heic'), icc_profile=cls.icc)

        with open(path('notes.txt'), 'w') as f:
            f.write('not an image')
        open(path('empty.png'), 'wb').close()
        with open(path('rotated.jpg'), 'rb') as f:
            data = f.read()
        with open(path('truncated.jpg'), 'wb') as f:
            f.write(data[: len(data) // 3])
        os.makedirs(path('a folder'))

        cls.images = ['rotated.jpg', 'alpha.png', 'palette.png', 'gray-alpha.png',
                      'gray16.png', 'cmyk.jpg', 'alpha.heic', 'profiled.heic']

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def path(self, name):
        return os.path.join(self.dir, name)

    def roundtrip(self, name, ext):
        data, notes = encode(open_image(self.path(name)), ext)
        out = os.path.join(self.dir, f'out-{name}.{ext}')
        with open(out, 'wb') as f:
            f.write(data)
        img = Image.open(out)
        img.load()
        return img, notes


class OpeningFiles(Fixtures):
    def test_unreadable_inputs_explain_themselves(self):
        cases = {
            'notes.txt': 'isn’t an image',
            'empty.png': 'isn’t an image',
            'truncated.jpg': 'damaged or incomplete',
            'a folder': 'is a folder',
            'missing.png': 'moved or deleted',
        }
        for name, expected in cases.items():
            with self.subTest(name=name), self.assertRaises(UserFacingError) as caught:
                open_image(self.path(name))
            self.assertIn(expected, str(caught.exception))

    def test_exif_rotated_photo_opens_upright(self):
        self.assertEqual(open_image(self.path('rotated.jpg')).size, (20, 40))


class Converting(Fixtures):
    def test_every_mode_converts_to_every_format(self):
        for name in self.images:
            for ext in FORMATS:
                with self.subTest(source=name, target=ext):
                    self.roundtrip(name, ext)

    def test_png_to_png_keeps_transparency(self):
        img, _ = self.roundtrip('alpha.png', 'png')
        self.assertEqual(img.mode, 'RGBA')
        self.assertEqual(img.getpixel((0, 0))[3], 0)

    def test_jpeg_flattens_transparency_onto_white_and_says_so(self):
        # Check pixels before compression; JPEG blocks blur a 20px fixture's edges.
        prepared, notes = core_module.prepare_for_format(open_image(self.path('alpha.png')), 'JPEG')
        self.assertEqual(prepared.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(prepared.getpixel((10, 10)), (0, 128, 0))
        self.assertEqual(notes, ['Transparent areas became white'])
        self.assertEqual(self.roundtrip('palette.png', 'jpg')[1], ['Transparent areas became white'])

    def test_sixteen_bit_gray_is_scaled_not_clipped(self):
        img, _ = self.roundtrip('gray16.png', 'jpg')
        self.assertTrue(100 < img.convert('L').getpixel((0, 0)) < 156)

    def test_color_profile_survives_heic_to_jpeg(self):
        img, _ = self.roundtrip('profiled.heic', 'jpg')
        self.assertEqual(img.info.get('icc_profile'), self.icc)


class FileNames(unittest.TestCase):
    def test_typed_extension_is_dropped(self):
        self.assertEqual(clean_stem('  photo.JPG '), 'photo')
        self.assertEqual(clean_stem('v1.2 final'), 'v1.2 final')

    def test_unicode_names_are_fine(self):
        self.assertEqual(clean_stem('café 写真 🌅'), 'café 写真 🌅')

    def test_bad_names_are_rejected_with_a_reason(self):
        cases = [
            ('', 'darwin', 'Type a file name'),
            ('   ', 'darwin', 'Type a file name'),
            ('.png', 'darwin', 'start with a dot'),
            ('a/b', 'darwin', 'can’t contain /'),
            ('12:30', 'darwin', 'can’t contain :'),
            ('what?', 'win32', 'can’t contain ?'),
            ('con', 'win32', 'Windows reserves'),
            ('tab\there', 'linux', 'hidden characters'),
            ('x' * 300, 'darwin', 'too long'),
            ('😀' * 70, 'darwin', 'too long'),  # 280 bytes in 70 characters
        ]
        for raw, platform, expected in cases:
            with self.subTest(raw=raw[:12], platform=platform), self.assertRaises(UserFacingError) as caught:
                clean_stem(raw, platform)
            self.assertIn(expected, str(caught.exception))

    def test_question_mark_is_fine_off_windows(self):
        self.assertEqual(clean_stem('what?', 'darwin'), 'what?')

    def test_never_overwrites(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [write_unique(folder, 'photo', 'jpg', bytes([i])) for i in range(3)]
            self.assertEqual([os.path.basename(p) for p in paths],
                             ['photo.jpg', 'photo (1).jpg', 'photo (2).jpg'])
            with open(paths[0], 'rb') as f:
                self.assertEqual(f.read(), b'\x00')


class UserFlows(Fixtures):
    def setUp(self):
        self.gui = FakeGui()
        self.clip = types.SimpleNamespace(copied=None, contents=None)
        self.clip.copy = lambda img: setattr(self.clip, 'copied', img)
        self.clip.paste = lambda: self.clip.contents
        self.saved_settings = []
        self.patches = {
            'downloads_folder': lambda: self.downloads,
            'clipboard_module': lambda: self.clip,
            'clipboard_file_paths': lambda pasteboard=None: [],
            'copy_encoded': self.fake_copy,
            'load_settings': lambda: {},
            'save_settings': lambda settings: self.saved_settings.append(dict(settings)),
        }
        self.originals = {k: getattr(core_module, k) for k in self.patches}
        for k, v in self.patches.items():
            setattr(core_module, k, v)
        for f in os.listdir(self.downloads):
            os.remove(os.path.join(self.downloads, f))
        self.app = core_module.core(self.gui)

    def tearDown(self):
        for k, v in self.originals.items():
            setattr(core_module, k, v)

    def fake_copy(self, data, stem, ext, pasteboard=None, folder=None):
        self.clip.copied = (data, stem, ext)
        return f'{stem}.{ext}'

    def drop(self, *names):
        data = ' '.join('{%s}' % self.path(n) for n in names)
        self.app.drop_file(types.SimpleNamespace(data=data))

    def test_actions_without_an_image_say_what_to_do(self):
        self.app.download_image()
        self.assertEqual((self.gui.kind, self.gui.status), ('error', core_module.NO_IMAGE_YET))
        self.app.copy_image_to_clipboard()
        self.assertEqual(self.gui.kind, 'error')
        self.assertEqual(os.listdir(self.downloads), [])

    def test_jpeg_is_the_default_unless_it_would_lose_transparency(self):
        self.assertEqual(self.gui.type, 'jpg')
        self.drop('cmyk.jpg')
        self.assertEqual(self.gui.type, 'jpg')
        self.drop('alpha.png')
        self.assertEqual(self.gui.type, 'png')
        self.drop('rotated.jpg')
        self.assertEqual(self.gui.type, 'jpg')

    def test_a_chosen_format_is_remembered(self):
        self.app.choose_format('heic')
        self.assertEqual(self.saved_settings, [{'format': 'heic'}])
        self.drop('cmyk.jpg')
        self.assertEqual(self.gui.type, 'heic')
        core_module.load_settings = lambda: {'format': 'heic'}
        self.assertEqual((core_module.core(FakeGui()).gui.type), 'heic')

    def test_a_broken_settings_file_falls_back_to_jpeg(self):
        core_module.load_settings = lambda: {'format': 'tiff'}
        self.assertEqual(core_module.core(FakeGui()).gui.type, 'jpg')

    def test_save_reports_the_real_file_name(self):
        self.drop('alpha.png')
        self.gui.type = 'png'
        self.app.download_image()
        self.assertEqual((self.gui.kind, self.gui.status), ('success', 'Saved “alpha.png” to Downloads.'))
        self.assertTrue(self.gui.reveal)

    def test_a_taken_name_is_explained(self):
        self.drop('alpha.png')
        self.app.download_image()
        self.drop('alpha.png')
        self.app.download_image()
        self.assertEqual(self.gui.status, 'Saved as “alpha (1).png”. “alpha.png” was taken.')

    def test_show_in_finder_selects_the_saved_file(self):
        launched = []
        original, core_module.subprocess.Popen = core_module.subprocess.Popen, launched.append
        try:
            self.app.reveal_last_save()
            self.assertEqual((self.gui.kind, launched), ('error', []))  # nothing saved yet
            self.drop('alpha.png')
            self.app.download_image()
            self.app.reveal_last_save()
        finally:
            core_module.subprocess.Popen = original
        path = os.path.join(self.downloads, 'alpha.png')
        expected = {'darwin': ['open', '-R', path], 'win32': ['explorer', '/select,', path]}
        self.assertEqual(launched, [expected.get(sys.platform, ['xdg-open', self.downloads])])

    def test_name_errors_point_at_the_name_field(self):
        self.drop('alpha.png')
        self.gui.name = 'x' * 250
        self.app.download_image()
        self.assertEqual((self.gui.field, self.gui.status),
                         ('name', 'That file name is too long. Remove 10 characters.'))
        self.gui.name = 'fine'
        self.app.download_image()
        self.assertIsNone(self.gui.field)

    def test_repeated_clicks_do_not_pile_up_copies(self):
        self.drop('alpha.png')
        self.gui.type = 'png'
        for _ in range(5):
            self.app.download_image()
        self.assertEqual(os.listdir(self.downloads), ['alpha.png'])
        self.assertIn('Already saved', self.gui.status)

    def test_second_image_with_same_name_gets_a_new_name(self):
        self.gui.type = 'png'
        self.drop('alpha.png')
        self.app.download_image()
        self.drop('alpha.png')  # a fresh load is a fresh image
        self.app.download_image()
        self.assertEqual(sorted(os.listdir(self.downloads)), ['alpha (1).png', 'alpha.png'])

    def test_failed_load_keeps_the_current_image(self):
        self.drop('alpha.png')
        before = self.app.current_img
        self.drop('notes.txt')
        self.assertIs(self.app.current_img, before)
        self.assertEqual(self.gui.kind, 'error')

    def test_dropping_several_files_opens_the_first_and_says_so(self):
        self.drop('a folder/../alpha.png', 'cmyk.jpg')
        self.assertEqual(self.gui.name, 'alpha')
        self.assertEqual(self.gui.status, '2 files dropped. Opened “alpha.png” only.')

    def test_paste_with_empty_clipboard(self):
        self.app.paste_image_from_clipboard(types.SimpleNamespace(widget=None))
        self.assertIn('No image on the clipboard', self.gui.status)

    def test_text_paste_into_name_field_stays_quiet(self):
        self.app.paste_image_from_clipboard(types.SimpleNamespace(widget=self.gui.name_field))
        self.assertEqual(self.gui.status, '')

    def test_paste_of_copied_files_opens_the_file(self):
        self.clip.contents = [self.path('rotated.jpg')]  # what Windows returns
        self.app.paste_image_from_clipboard()
        self.assertEqual((self.gui.name, self.app.current_img.size), ('rotated', (20, 40)))

    def test_paste_prefers_finder_file_over_its_icon(self):
        core_module.clipboard_file_paths = lambda pasteboard=None: [self.path('cmyk.jpg')]
        self.clip.contents = Image.new('RGB', (512, 512))  # the icon Finder also puts there
        self.app.paste_image_from_clipboard()
        self.assertEqual(self.gui.name, 'cmyk')

    def test_copy_uses_the_chosen_format(self):
        self.drop('cmyk.jpg')
        for ext, fmt in (('jpg', 'JPEG'), ('png', 'PNG'), ('heic', 'HEIF')):
            with self.subTest(ext=ext):
                self.gui.type = ext
                self.app.copy_image_to_clipboard()
                data, stem, copied_ext = self.clip.copied
                self.assertEqual((stem, copied_ext, Image.open(core_module.io.BytesIO(data)).format),
                                 ('cmyk', ext, fmt))
                self.assertEqual((self.gui.kind, self.gui.status),
                                 ('success', f'Copied “cmyk.{ext}” to the clipboard.'))

    def test_copy_uses_the_typed_name_and_its_rules(self):
        self.drop('cmyk.jpg')
        self.gui.name = 'Beach day'
        self.app.copy_image_to_clipboard()
        self.assertEqual(self.clip.copied[1:], ('Beach day', 'jpg'))
        self.gui.name = 'a/b'
        self.clip.copied = None
        self.app.copy_image_to_clipboard()
        self.assertEqual((self.gui.kind, self.gui.field, self.clip.copied), ('error', 'name', None))

    def test_copy_says_what_jpeg_gave_up(self):
        self.drop('alpha.png')
        self.gui.type = 'jpg'
        self.app.copy_image_to_clipboard()
        self.assertEqual(self.gui.status, 'Copied “alpha.jpg”. Transparent areas became white.')

    def test_copy_without_a_file_names_the_format(self):
        core_module.copy_encoded = lambda data, stem, ext, pasteboard=None, folder=None: None
        self.drop('cmyk.jpg')
        self.app.copy_image_to_clipboard()
        self.assertEqual(self.gui.status, 'Copied as JPEG.')

    def test_unexpected_errors_still_reach_the_user(self):
        core_module.downloads_folder = lambda: (_ for _ in ()).throw(RuntimeError('boom'))
        self.drop('alpha.png')
        self.gui.type = 'png'
        stderr, sys.stderr = sys.stderr, open(os.devnull, 'w')
        try:
            self.app.download_image()
        finally:
            sys.stderr.close()
            sys.stderr = stderr
        self.assertEqual((self.gui.kind, self.gui.status), ('error', 'Something went wrong while saving.'))


@unittest.skipUnless(sys.platform == 'darwin', 'macOS pasteboard')
class FinderPasteboard(Fixtures):
    def test_reads_file_urls_from_a_private_pasteboard(self):
        from AppKit import NSPasteboard, NSURL
        board = NSPasteboard.pasteboardWithUniqueName()
        try:
            board.clearContents()
            board.writeObjects_([NSURL.fileURLWithPath_(self.path('alpha.png')),
                                 NSURL.URLWithString_('https://example.com/x.png')])
            paths = core_module.clipboard_file_paths(board)
            self.assertEqual([os.path.realpath(p) for p in paths], [os.path.realpath(self.path('alpha.png'))])
        finally:
            board.releaseGlobally()

    def test_copied_jpeg_goes_up_as_a_named_file_with_its_bytes_and_a_png(self):
        from AppKit import NSPasteboard
        board = NSPasteboard.pasteboardWithUniqueName()
        folder = tempfile.mkdtemp()
        try:
            data, _ = encode(open_image(self.path('cmyk.jpg')), 'jpg')
            self.assertEqual(core_module.copy_encoded(data, 'Beach day', 'jpg', board, folder), 'Beach day.jpg')
            types = list(board.types())  # macOS adds TIFF and legacy names on its own
            for kind in ('public.file-url', 'public.jpeg', 'public.png'):
                self.assertIn(kind, types)
            # The file is what browsers and chat apps paste; our own paste opens it too.
            [path] = core_module.clipboard_file_paths(board)
            self.assertEqual(os.path.basename(path), 'Beach day.jpg')
            with open(path, 'rb') as f:
                self.assertEqual(f.read(), data)
            self.assertEqual(bytes(board.dataForType_('public.jpeg')), data)
            png = Image.open(core_module.io.BytesIO(bytes(board.dataForType_('public.png'))))
            self.assertEqual((png.format, png.size), ('PNG', (20, 20)))

            # The next copy replaces the file instead of piling up copies.
            png_data, _ = encode(open_image(self.path('alpha.png')), 'png')
            core_module.copy_encoded(png_data, 'Beach day', 'png', board, folder)
            [new_path] = core_module.clipboard_file_paths(board)
            self.assertFalse(os.path.exists(path))
            self.assertEqual(len(os.listdir(folder)), 1)
            self.assertEqual(bytes(board.dataForType_('public.png')), png_data)
        finally:
            board.releaseGlobally()
            shutil.rmtree(folder, ignore_errors=True)

    def test_copy_still_works_when_the_file_cant_be_written(self):
        from AppKit import NSPasteboard
        board = NSPasteboard.pasteboardWithUniqueName()
        blocker = tempfile.NamedTemporaryFile()  # a file where the folder should be
        try:
            data, _ = encode(open_image(self.path('cmyk.jpg')), 'jpg')
            self.assertIsNone(core_module.copy_encoded(data, 'x', 'jpg', board, blocker.name))
            self.assertEqual(bytes(board.dataForType_('public.jpeg')), data)
            self.assertEqual(core_module.clipboard_file_paths(board), [])
        finally:
            board.releaseGlobally()
            blocker.close()


if __name__ == '__main__':
    unittest.main()
