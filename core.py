"""Image loading, conversion, clipboard, and saving. No widgets live here.

Every user action either succeeds and says so, or raises UserFacingError with a
message written for the person using the app. The GUI only renders the result.
"""
import errno
import functools
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

from PIL import Image, ImageOps, UnidentifiedImageError
import pillow_heif
from tkinter import filedialog

pillow_heif.register_heif_opener()

FILE_TYPE_DICT = {
    'jpeg': 'JPEG',
    'jpg': 'JPEG',
    'png': 'PNG',
    'heic': 'HEIF',
    'heif': 'HEIF',
}

# What the format picker offers, in order: the name people know, and the extension
# saved files get. FILE_TYPE_DICT also covers the spellings people type or open.
OUTPUT_FORMATS = (('JPEG', 'jpg'), ('PNG', 'png'), ('HEIC', 'heic'))
FORMAT_LABELS = {ext: label for label, ext in OUTPUT_FORMATS}
DEFAULT_FORMAT = 'jpg'

SHORTCUT_PREFIX = '⌘' if sys.platform == 'darwin' else 'Ctrl+'
PASTE_SHORTCUT = f'{SHORTCUT_PREFIX}V'
REVEAL_LABEL = {'darwin': 'Show in Finder', 'win32': 'Show in Explorer'}.get(sys.platform, 'Show in Folder')

# macOS, Windows, and Linux all cap a single file name at 255 bytes. Leave room
# for the extension and a " (99)" suffix when the name is already taken.
MAX_STEM_BYTES = 240

WINDOWS_RESERVED_NAMES = {
    'CON', 'PRN', 'AUX', 'NUL',
    *(f'COM{i}' for i in range(1, 10)),
    *(f'LPT{i}' for i in range(1, 10)),
}

HIGH_BIT_DEPTH_MODES = ('I', 'I;16', 'I;16L', 'I;16B', 'I;16N', 'F')

NO_IMAGE_YET = 'Add an image first: drop or paste one, or click the box above.'


class UserFacingError(Exception):
    """A failure whose message is meant to be shown as-is. `field` names the input
    the message is about, so the GUI can mark it there too."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


def short_name(name, limit=28):
    """Shorten long file names from the middle so the extension stays visible."""
    if len(name) <= limit:
        return name
    head = (limit - 1) - (limit - 1) // 2
    tail = (limit - 1) // 2
    return f'{name[:head]}…{name[-tail:]}'


# ---------------------------------------------------------------- loading

def open_image(path):
    """Open and fully decode an image file, upright, or raise UserFacingError."""
    name = short_name(os.path.basename(path.rstrip('/\\')) or path)
    if os.path.isdir(path):
        raise UserFacingError(f'“{name}” is a folder. Use an image file instead.')
    try:
        img = Image.open(path)
        img.load()  # decode now, so a damaged file fails here and not mid-save
    except FileNotFoundError:
        raise UserFacingError(f'“{name}” was moved or deleted.') from None
    except PermissionError:
        raise UserFacingError(f'No permission to open “{name}”.') from None
    except UnidentifiedImageError:
        raise UserFacingError(f'“{name}” isn’t an image. Try a JPEG, PNG, or HEIC.') from None
    except Image.DecompressionBombError:
        raise UserFacingError(f'“{name}” is too large to open safely.') from None
    except MemoryError:
        raise UserFacingError(f'Not enough memory to open “{name}”.') from None
    except (OSError, SyntaxError, ValueError, EOFError, RuntimeError):
        raise UserFacingError(f'“{name}” is damaged or incomplete.') from None
    return upright(img)


def upright(img):
    """Apply the EXIF orientation tag, so phone photos don't come out sideways."""
    try:
        if img.getexif().get(0x0112, 1) == 1:
            return img
        return ImageOps.exif_transpose(img)
    except Exception:
        return img  # malformed EXIF should never block opening the image


# ---------------------------------------------------------------- conversion

def has_alpha(img):
    return img.mode in ('RGBA', 'LA', 'PA', 'RGBa', 'La') or 'transparency' in img.info


def suggested_format(img, preferred):
    """The format to offer for a newly opened image: the person's usual choice,
    unless that choice would throw away transparency."""
    if FILE_TYPE_DICT.get(preferred) == 'JPEG' and has_alpha(img):
        return 'png'
    return preferred


def _color_family(mode):
    if mode == 'CMYK':
        return 'cmyk'
    if mode in ('RGB', 'RGBA', 'RGBa', 'RGBX', 'P', 'PA'):
        return 'rgb'
    return 'gray'


def _to_8bit(img):
    """16-bit and float grayscale become 8-bit by scaling, not by clipping to white."""
    if img.mode == 'F':
        return img.convert('L')
    return img.convert('I').point(lambda v: v * (1 / 256)).convert('L')


def as_rgb(img):
    """RGB or RGBA: what HEIF, the clipboard, and the preview all handle reliably."""
    if img.mode in HIGH_BIT_DEPTH_MODES:
        img = _to_8bit(img)
    target = 'RGBA' if has_alpha(img) else 'RGB'
    return img if img.mode == target else img.convert(target)


def _flatten_on_white(img):
    rgba = img.convert('RGBA')
    base = Image.new('RGB', rgba.size, (255, 255, 255))
    base.paste(rgba, mask=rgba.getchannel('A'))
    return base


def prepare_for_format(img, fmt):
    """Return (image, notes): an image `fmt` can store, plus anything the format
    forced us to give up, phrased for the status line."""
    notes = []
    if img.mode in HIGH_BIT_DEPTH_MODES:
        if fmt == 'PNG' and img.mode != 'F':
            return img, notes  # PNG stores 16-bit grayscale natively
        img = _to_8bit(img)

    if fmt == 'JPEG':
        if has_alpha(img):
            img = _flatten_on_white(img)
            notes.append('Transparent areas became white')
        elif img.mode not in ('RGB', 'L', 'CMYK'):
            img = img.convert('RGB')
    elif fmt == 'PNG':
        if img.mode == 'CMYK':
            img = img.convert('RGB')
    else:  # HEIF
        img = as_rgb(img)
    return img, notes


def encode(img, ext):
    """Encode in memory, so a failed conversion never leaves a half-written file."""
    fmt = FILE_TYPE_DICT[ext]
    prepared, notes = prepare_for_format(img, fmt)
    options = {}
    icc = img.info.get('icc_profile')
    # Keep the color profile (iPhone photos are Display P3) unless the pixels
    # changed color space, where the old profile would now be wrong.
    if icc and _color_family(prepared.mode) == _color_family(img.mode):
        options['icc_profile'] = icc
    buffer = io.BytesIO()
    try:
        prepared.save(buffer, format=fmt, **options)
    except MemoryError:
        raise UserFacingError('Not enough memory to convert this image.') from None
    except (OSError, ValueError, KeyError, TypeError) as err:
        label = FORMAT_LABELS.get(ext, ext.upper())
        raise UserFacingError(f'This image can’t be converted to {label}.') from err
    return buffer.getvalue(), notes


# ---------------------------------------------------------------- saving

def clean_stem(raw, platform=sys.platform):
    """Validate the typed file name (without extension) for the current OS."""
    stem = raw.strip()
    root, ext = os.path.splitext(stem)
    if root and ext[1:].lower() in FILE_TYPE_DICT:
        stem = root.rstrip()  # "photo.jpg" typed with PNG chosen saves photo.png
    def reject(message):
        return UserFacingError(message, field='name')

    if not stem:
        raise reject('Type a file name first.')

    forbidden = {'win32': '<>:"/\\|?*', 'darwin': '/:'}.get(platform, '/')
    found = sorted({c for c in stem if c in forbidden})
    if found:
        raise reject(f'File names can’t contain {" ".join(found)}.')
    if any(ord(c) < 32 or ord(c) == 127 for c in stem):
        raise reject('The file name has hidden characters. Retype it.')
    if stem.startswith('.'):
        raise reject('File names can’t start with a dot.')
    if platform == 'win32':
        if stem.endswith('.'):
            raise reject('File names can’t end with a dot.')
        if stem.split('.')[0].upper() in WINDOWS_RESERVED_NAMES:
            raise reject(f'Windows reserves “{short_name(stem)}”. Pick another name.')
    if len(stem.encode('utf-8')) > MAX_STEM_BYTES:
        keep = len(stem)
        while len(stem[:keep].encode('utf-8')) > MAX_STEM_BYTES:
            keep -= 1
        extra = len(stem) - keep
        raise reject(f'That file name is too long. Remove {extra} character{"" if extra == 1 else "s"}.')
    return stem


def downloads_folder():
    path = os.path.join(os.path.expanduser('~'), 'Downloads')
    os.makedirs(path, exist_ok=True)
    return path


def write_unique(folder, stem, ext, data):
    """Write data to stem.ext, or "stem (1).ext" and so on. Never overwrites."""
    for n in range(1000):
        name = f'{stem}.{ext}' if n == 0 else f'{stem} ({n}).{ext}'
        path = os.path.join(folder, name)
        try:
            handle = open(path, 'xb')
        except FileExistsError:
            continue
        try:
            with handle:
                handle.write(data)
        except BaseException:
            try:
                os.remove(path)  # don't leave a truncated file behind
            except OSError:
                pass
            raise
        return path
    raise UserFacingError(f'Too many files named “{short_name(stem)}”. Rename it.')


def _save_error_message(err):
    if isinstance(err, PermissionError):
        return 'No permission to save in Downloads.'
    if err.errno in (errno.ENOSPC, getattr(errno, 'EDQUOT', None)):
        return 'Not enough disk space to save.'
    if err.errno == errno.ENAMETOOLONG:
        return 'That file name is too long. Shorten it.'
    if err.errno == errno.EROFS:
        return 'Downloads is read-only, so nothing was saved.'
    return f'Couldn’t save: {err.strerror or "unknown error"}.'


def reveal_in_file_manager(path):
    """Select the file in Finder or Explorer; elsewhere, open its folder."""
    if sys.platform == 'darwin':
        command = ['open', '-R', path]
    elif sys.platform == 'win32':
        command = ['explorer', '/select,', path]
    else:
        command = ['xdg-open', os.path.dirname(path)]
    try:
        subprocess.Popen(command)
    except OSError:
        raise UserFacingError('Couldn’t open the Downloads folder.') from None


# ---------------------------------------------------------------- settings

def settings_path():
    if sys.platform == 'darwin':
        base = os.path.expanduser('~/Library/Application Support')
    elif sys.platform == 'win32':
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    return os.path.join(base, 'Image Converter', 'settings.json')


def load_settings():
    try:
        with open(settings_path(), encoding='utf-8') as handle:
            settings = json.load(handle)
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


def save_settings(settings):
    """Best effort: a preference that can't be written isn't worth an error message."""
    path = settings_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as handle:
            json.dump(settings, handle)
        os.replace(path + '.tmp', path)
    except OSError:
        pass


# ---------------------------------------------------------------- clipboard

def clipboard_module():
    """pyperclipimg fails at import on systems it can't drive, so load it lazily."""
    try:
        import pyperclipimg
    except NotImplementedError:
        raise UserFacingError('Clipboard images need xclip or wl-clipboard installed.') from None
    except Exception:
        raise UserFacingError('Clipboard images aren’t supported on this system.') from None
    return pyperclipimg


def clipboard_file_paths(pasteboard=None):
    """Files copied in Finder. Their pasteboard image is only the file's icon, so
    the real file has to be opened from its path."""
    if sys.platform != 'darwin':
        return []  # Windows returns copied files from paste() directly
    try:
        from AppKit import NSPasteboard, NSPasteboardURLReadingFileURLsOnlyKey, NSURL
    except ImportError:
        return []
    board = pasteboard or NSPasteboard.generalPasteboard()
    urls = board.readObjectsForClasses_options_(
        [NSURL], {NSPasteboardURLReadingFileURLsOnlyKey: True}
    ) or []
    return [str(url.path()) for url in urls]


PASTEBOARD_TYPES = {'JPEG': 'public.jpeg', 'PNG': 'public.png', 'HEIF': 'public.heic'}


def clipboard_folder():
    """Where copied files wait to be pasted. A cache: macOS may clear it, and each
    copy clears the one before."""
    return os.path.expanduser('~/Library/Caches/Image Converter/Clipboard')


def _write_clipboard_file(folder, stem, ext, data):
    """Write the copy to its own new subfolder, so it keeps its exact name, and drop
    earlier copies. None when it can't be written."""
    try:
        os.makedirs(folder, exist_ok=True)
        fresh = tempfile.mkdtemp(dir=folder)
        path = os.path.join(fresh, f'{stem}.{ext}')
        with open(path, 'wb') as handle:
            handle.write(data)
    except OSError:
        return None
    for entry in os.listdir(folder):
        if os.path.join(folder, entry) != fresh:
            shutil.rmtree(os.path.join(folder, entry), ignore_errors=True)
    return path


def copy_encoded(data, stem, ext, pasteboard=None, folder=None):
    """Put a converted file on the clipboard; returns the file name pasted copies get,
    or None when only pixels could go.

    On macOS the clipboard gets the file itself, which is what browsers, chat apps,
    Mail, and Finder paste: they ignore image data and paste a PNG named image.png
    unless a file is there. Its bytes also go up under their own type (public.jpeg
    and so on), next to a PNG of the same pixels for apps that only paste plain
    images. Elsewhere only the converted pixels can go."""
    fmt = FILE_TYPE_DICT[ext]

    def pixels():  # decoded from the converted bytes, so they show what conversion did
        return as_rgb(Image.open(io.BytesIO(data)))

    try:
        from AppKit import NSPasteboard, NSPasteboardItem, NSURL
        from Foundation import NSData
    except ImportError:
        clipboard_module().copy(pixels())
        return None
    path = _write_clipboard_file(folder or clipboard_folder(), stem, ext, data)
    item = NSPasteboardItem.alloc().init()
    if path:
        item.setString_forType_(NSURL.fileURLWithPath_(path).absoluteString(), 'public.file-url')
    item.setData_forType_(NSData.dataWithBytes_length_(data, len(data)), PASTEBOARD_TYPES[fmt])
    if fmt != 'PNG':
        png = io.BytesIO()
        pixels().save(png, format='PNG')
        item.setData_forType_(NSData.dataWithBytes_length_(png.getvalue(), len(png.getvalue())), 'public.png')
    board = pasteboard or NSPasteboard.generalPasteboard()
    board.clearContents()
    if not board.writeObjects_([item]):
        raise UserFacingError('Couldn’t copy the image to the clipboard.')
    return os.path.basename(path) if path else None


# ---------------------------------------------------------------- actions

def reports_errors(fallback):
    """Show every failure in the status line; nothing fails silently."""
    def decorate(method):
        @functools.wraps(method)
        def run(self, event=None):
            try:
                method(self, event)
            except UserFacingError as err:
                self.gui.show_status(str(err), 'error', field=err.field)
            except Exception:
                traceback.print_exc()
                self.gui.show_status(fallback, 'error')
        return run
    return decorate


class core:
    def __init__(self, gui_instance):
        self.gui = gui_instance
        self.current_img = None
        self._last_save = None  # ((stem, ext), path) of the most recent save
        self.settings = load_settings()
        if self.settings.get('format') not in FORMAT_LABELS:
            self.settings['format'] = DEFAULT_FORMAT
        self.gui.set_format(self.settings['format'])

    def choose_format(self, ext):
        """The person picked a format: offer it first from now on, next launch too."""
        if ext in FORMAT_LABELS and ext != self.settings['format']:
            self.settings['format'] = ext
            save_settings(self.settings)
        self.gui.clear_status()

    def _chosen_format(self):
        ext = self.gui.get_current_type()
        if ext not in FORMAT_LABELS:
            raise UserFacingError('Choose a format first.')
        return ext

    @reports_errors('Something went wrong opening that image.')
    def browse_file(self, event=None):
        patterns = ' '.join(f'*.{ext} *.{ext.upper()}' for ext in FILE_TYPE_DICT)
        filepath = filedialog.askopenfilename(
            title="Choose an Image",
            initialdir=os.path.expanduser("~"),
            filetypes=[('Images', patterns), ('All files', '*')],
        )
        if filepath:
            self._open_paths([filepath], 'selected')

    @reports_errors('Something went wrong opening that image.')
    def drop_file(self, event):
        paths = self.gui.split_drop_data(event.data)
        if not paths:
            raise UserFacingError('Nothing to open there. Drag an image file from Finder.')
        self._open_paths(paths, 'dropped')

    @reports_errors('Something went wrong reading the clipboard.')
    def paste_image_from_clipboard(self, event=None):
        typing_a_name = self.gui.is_name_field(getattr(event, 'widget', None))

        paths = clipboard_file_paths()
        if paths:
            self._open_paths(paths, 'pasted')
            return
        try:
            pasted = clipboard_module().paste()
        except UserFacingError:
            raise
        except Exception:
            raise UserFacingError('Couldn’t read the image on the clipboard.') from None
        if isinstance(pasted, list):  # Windows hands back copied files as paths
            if pasted:
                self._open_paths(pasted, 'pasted')
                return
            pasted = None
        if pasted is None:
            if typing_a_name:
                return  # a plain text paste into the name field, not an image paste
            raise UserFacingError(f'No image on the clipboard. Copy one, then press {PASTE_SHORTCUT}.')
        try:
            pasted.load()
        except Exception:
            raise UserFacingError('Couldn’t read the image on the clipboard.') from None
        self._set_image(upright(pasted), 'image')

    @reports_errors('Something went wrong while saving.')
    def download_image(self, event=None):
        if self.current_img is None:
            raise UserFacingError(NO_IMAGE_YET)
        ext = self._chosen_format()
        stem = clean_stem(self.gui.get_filename_text())

        if self._last_save and self._last_save[0] == (stem, ext) and os.path.exists(self._last_save[1]):
            name = short_name(os.path.basename(self._last_save[1]))
            self.gui.show_status(f'Already saved as “{name}” in Downloads.', 'info', reveal=True)
            return

        self.gui.show_status('Saving…', 'info', busy=True)
        data, notes = encode(self.current_img, ext)
        try:
            path = write_unique(downloads_folder(), stem, ext, data)
        except OSError as err:
            field = 'name' if err.errno == errno.ENAMETOOLONG else None
            raise UserFacingError(_save_error_message(err), field=field) from None
        self._last_save = ((stem, ext), path)

        saved = os.path.basename(path)
        name = short_name(saved)
        if notes:
            message = f'Saved {"as " if saved != f"{stem}.{ext}" else ""}“{name}”. {notes[0]}.'
        elif saved != f'{stem}.{ext}':
            message = f'Saved as “{name}”. “{short_name(f"{stem}.{ext}")}” was taken.'
        else:
            message = f'Saved “{name}” to Downloads.'
        self.gui.show_status(message, 'success', reveal=True)

    @reports_errors('Something went wrong while copying.')
    def copy_image_to_clipboard(self, event=None):
        if self.current_img is None:
            raise UserFacingError(NO_IMAGE_YET)
        ext = self._chosen_format()
        stem = clean_stem(self.gui.get_filename_text())  # pasted files get this name
        label = FORMAT_LABELS[ext]
        self.gui.show_status(f'Copying as {label}…', 'info', busy=True)
        data, notes = encode(self.current_img, ext)
        try:
            name = copy_encoded(data, stem, ext)
        except UserFacingError:
            raise
        except Exception:
            raise UserFacingError('Couldn’t copy the image to the clipboard.') from None
        if notes:
            message = f'Copied{f" “{short_name(name)}”" if name else f" as {label}"}. {notes[0]}.'
        elif name:
            message = f'Copied “{short_name(name)}” to the clipboard.'
        else:
            message = f'Copied as {label}.'
        self.gui.show_status(message, 'success')

    @reports_errors('Something went wrong opening Downloads.')
    def reveal_last_save(self, event=None):
        if not (self._last_save and os.path.exists(self._last_save[1])):
            raise UserFacingError('That file was moved or deleted.')
        reveal_in_file_manager(self._last_save[1])

    def _open_paths(self, paths, how):
        first = paths[0]
        self._set_image(open_image(first), os.path.basename(first))
        if len(paths) > 1:
            name = short_name(os.path.basename(first))
            self.gui.show_status(f'{len(paths)} files {how}. Opened “{name}” only.', 'info')

    def _set_image(self, img, filename):
        self.current_img = img
        self._last_save = None
        self.gui.display_image_name(filename)
        self.gui.display_image(as_rgb(img))
        self.gui.set_format(suggested_format(img, self.settings['format']))
        self.gui.clear_status()
