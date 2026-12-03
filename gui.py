"""Windows and widgets. Nothing here opens, converts, or saves an image: core.py does
that and reports back through the methods at the bottom of the class."""
import os
import re
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from PIL import ImageTk
from tkinterdnd2 import COPY, DND_FILES, TkinterDnD

# Color roles. Light keeps the window's green-gray and the green accent; dark is
# composed for macOS Dark Mode rather than inverted. Text is at least 4.5:1 on the
# surfaces it sits on; borders, focus rings, and the selected format at least 3:1.
LIGHT = {
    'window': '#edf0ee',
    'surface': '#ffffff',        # text field, secondary button, unselected format
    'well': '#f6f8f7',           # drop zone
    'border': '#7c8882',
    'text': '#1b201d',
    'muted': '#56615b',          # hints that support rather than lead
    'accent': '#1e7f46',         # the one green: Save, and the selected format
    'accent_hover': '#1a7140',
    'accent_pressed': '#155d34',
    'on_accent': '#ffffff',
    'accent_text': '#1b6e3e',    # success messages and the reveal link
    'focus': '#1e7f46',
    'error': '#b42318',
    'hover': '#f2f5f3',
    'pressed': '#e3e8e5',
    'disabled_fill': '#e1e5e3',
    'disabled_text': '#7d8781',
    'drop_tint': '#e2f1e8',      # drop zone while a file is dragged over it
}
DARK = {
    'window': '#1e2220',
    'surface': '#2a2f2c',
    'well': '#252a27',
    'border': '#7b8680',
    'text': '#e8ecea',
    'muted': '#a6b0aa',
    'accent': '#3fb871',
    'accent_hover': '#4cc47e',
    'accent_pressed': '#36a463',
    'on_accent': '#07140c',
    'accent_text': '#6fd09a',
    'focus': '#3fb871',
    'error': '#ff8b80',
    'hover': '#323834',
    'pressed': '#3a413c',
    'disabled_fill': '#2e3330',
    'disabled_text': '#7b847f',
    'drop_tint': '#1f3a2a',
}
STATUS_ROLES = {'info': 'text', 'hint': 'muted', 'success': 'accent_text', 'error': 'error'}

# One 4-based spacing scale. Rows that belong together sit closer than groups.
EDGE, GROUP, RELATED, ROW = 24, 16, 12, 8
DROP_W, DROP_H = 552, 236
PREVIEW_INSET = 12
# Padding that makes the name field, the format group, and the buttons all 28px tall
# once each adds its own border (the format group's frame adds 2px).
ENTRY_PAD, BUTTON_PAD, SEGMENT_PAD = (6, 4), (14, 3), (10, 2)


class gui:
    def __init__(self, formats, shortcut, reveal_label):
        self.labels = {ext: label for label, ext in formats}
        self.shortcut = shortcut
        self.preview_img = None
        self.has_image = False
        self._hover = self._drag_over = self._setting_name = False
        self._status = ('', 'info', False)  # message, kind, reveal link shown
        self._create_window()
        self._create_fonts()
        self._create_widgets(formats, reveal_label)
        self._position_widgets()
        self._setup_drag_drop()
        self._dark = None
        self._apply_palette()
        self.root.bind('<<AppearanceChanged>>', lambda event: self._apply_palette(), add='+')
        self._center_window()

    def _create_window(self):
        self.root = TkinterDnD.Tk()
        self.root.title("Image Converter")
        self.root.resizable(False, False)
        self.aqua = self.root.tk.call('tk', 'windowingsystem') == 'aqua'
        self.style = ttk.Style(self.root)
        # clam draws every state in our colors, the same way on every platform.
        self.style.theme_use('clam')

    def _create_fonts(self):
        # The platform's own UI font at its native size: SF 13px on macOS, Segoe UI on Windows.
        self.font = tkfont.nametofont('TkDefaultFont')
        size = self.font.cget('size')
        pixels = size * float(self.root.tk.call('tk', 'scaling')) if size > 0 else -size
        self.small_font = self.font.copy()
        self.small_font.configure(size=-round(pixels * 11 / 13))
        self.link_font = self.font.copy()
        self.link_font.configure(underline=True)

    def _create_widgets(self, formats, reveal_label):
        self.content = tk.Frame(self.root)

        self.hand = 'pointinghand' if self.aqua else 'hand2'
        self.drop_zone = tk.Canvas(self.content, width=DROP_W, height=DROP_H, highlightthickness=0,
                                   bd=0, takefocus=0, cursor=self.hand)

        # Created in reading order, which is also the Tab order.
        self.name_label = ttk.Label(self.content, text="Name:")
        self.name_var = tk.StringVar()
        self.name_var.trace_add('write', self._name_edited)
        self.name_entry = ttk.Entry(self.content, textvariable=self.name_var, font=self.font)
        self.name_entry.state(['disabled'])
        self.suffix_label = ttk.Label(self.content, style='Muted.TLabel')

        self.format_label = ttk.Label(self.content, text="Format:")
        self.format_var = tk.StringVar(value=formats[0][1])
        self.format_var.trace_add('write', lambda *args: self._show_format())
        self.segments = tk.Frame(self.content, bd=0, highlightthickness=1)
        self.format_buttons, self._dividers = [], []
        for i, (label, ext) in enumerate(formats):
            if i:
                divider = tk.Frame(self.segments, width=1)
                divider.pack(side='left', fill='y')
                self._dividers.append(divider)
            button = ttk.Radiobutton(self.segments, text=label, value=ext, variable=self.format_var,
                                     style='Segment.Toolbutton', width=6, takefocus=True)
            button.bind('<Left>', lambda event, i=i: self._step_format(i, -1))
            button.bind('<Right>', lambda event, i=i: self._step_format(i, 1))
            button.pack(side='left')
            self.format_buttons.append(button)

        self.status_frame = tk.Frame(self.content)
        self.status_label = ttk.Label(self.status_frame, style='Status.TLabel')
        self.reveal_button = ttk.Button(self.status_frame, text=reveal_label, style='Link.TButton')

        self.actions = tk.Frame(self.content)
        widest = max(len(f"Copy as {label}") for label, _ in formats)
        self.copy_button = ttk.Button(self.actions, style='Secondary.TButton', width=widest)
        self.save_button = ttk.Button(self.actions, style='Primary.TButton', width=widest)
        for button in (self.copy_button, self.save_button):
            button.state(['disabled'])
        self._show_format()

    def _position_widgets(self):
        c = self.content
        c.pack(padx=EDGE, pady=(20, 20))
        c.columnconfigure(1, weight=1)
        self.drop_zone.grid(row=0, column=0, columnspan=3)
        self.name_label.grid(row=1, column=0, sticky='e', padx=(0, ROW), pady=(GROUP, 0))
        self.name_entry.grid(row=1, column=1, sticky='ew', pady=(GROUP, 0))
        self.suffix_label.grid(row=1, column=2, sticky='w', padx=(4, 0), pady=(GROUP, 0))
        self.format_label.grid(row=2, column=0, sticky='e', padx=(0, ROW), pady=(ROW, 0))
        self.segments.grid(row=2, column=1, columnspan=2, sticky='w', pady=(ROW, 0))
        self.status_frame.grid(row=3, column=1, columnspan=2, sticky='ew', pady=(RELATED, 0))
        self.status_label.pack(side='left')
        self.actions.grid(row=4, column=0, columnspan=3, sticky='e', pady=(ROW, 0))
        self.copy_button.pack(side='left', padx=(0, ROW))
        self.save_button.pack(side='left')

    def _setup_drag_drop(self):
        z = self.drop_zone
        z.drop_target_register(DND_FILES)
        z.dnd_bind('<<DropEnter>>', lambda event: self._set_drag_over(True))
        z.dnd_bind('<<DropLeave>>', lambda event: self._set_drag_over(False))
        z.bind('<Enter>', lambda event: self._set_hover(True))
        z.bind('<Leave>', lambda event: self._set_hover(False))
        z.bind('<Map>', self._describe_drop_zone, add='+')

    def _center_window(self):
        self.root.withdraw()
        self.root.update_idletasks()
        # The status line never changes height, so the window never jumps.
        self.status_frame.configure(height=self.reveal_button.winfo_reqheight())
        self.status_frame.pack_propagate(False)
        self.root.update_idletasks()
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        x = (self.root.winfo_screenwidth() - width) // 2
        y = (self.root.winfo_screenheight() - height) // 2
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.deiconify()

    # ------------------------------------------------------------ appearance

    def _is_dark(self):
        if not self.aqua:
            return False  # light only off macOS for now
        r, g, b = self.root.winfo_rgb('systemWindowBackgroundColor')
        return (r + g + b) / 3 < 0x8000

    def _apply_palette(self):
        dark = self._is_dark()
        if dark == self._dark:
            return
        self._dark = dark
        p = self.palette = DARK if dark else LIGHT
        for frame in (self.root, self.content, self.status_frame, self.actions):
            frame.configure(bg=p['window'])
        self.segments.configure(bg=p['border'], highlightbackground=p['border'], highlightcolor=p['border'])
        for divider in self._dividers:
            divider.configure(bg=p['border'])

        s = self.style
        s.configure('.', background=p['window'], foreground=p['text'], font=self.font)
        s.configure('TLabel', background=p['window'], foreground=p['text'])
        s.configure('Muted.TLabel', foreground=p['muted'])
        s.configure('Status.TLabel', background=p['window'])

        s.configure('TEntry', fieldbackground=p['surface'], foreground=p['text'], bordercolor=p['border'],
                    lightcolor=p['surface'], insertcolor=p['text'], padding=ENTRY_PAD,
                    selectbackground=p['accent'], selectforeground=p['on_accent'])
        s.map('TEntry',
              bordercolor=[('invalid', p['error']), ('focus', p['focus'])],
              lightcolor=[('invalid', p['error']), ('focus', p['focus']), ('disabled', p['disabled_fill'])],
              fieldbackground=[('disabled', p['disabled_fill'])],
              foreground=[('disabled', p['disabled_text'])])

        def button(style, fill, hover, pressed, text, edge, ring):
            # clam's "raised" draws a 1px edge in bordercolor; matching light and dark
            # colors to the fill keeps it flat instead of bevelled.
            s.configure(style, background=fill, foreground=text, bordercolor=edge, lightcolor=fill,
                        darkcolor=fill, focuscolor=ring, focusthickness=1, focussolid=True,
                        relief='raised', shiftrelief=0, padding=BUTTON_PAD,
                        anchor='center', font=self.font)
            fills = [('disabled', p['disabled_fill']), ('pressed', pressed), ('active', hover)]
            s.map(style, background=fills, lightcolor=fills, darkcolor=fills,
                  bordercolor=[('disabled', p['disabled_fill'])] + ([] if edge != fill else fills),
                  foreground=[('disabled', p['disabled_text'])], relief=[('pressed', 'raised')])

        button('Primary.TButton', p['accent'], p['accent_hover'], p['accent_pressed'],
               p['on_accent'], p['accent'], p['on_accent'])
        button('Secondary.TButton', p['surface'], p['hover'], p['pressed'],
               p['text'], p['border'], p['focus'])

        s.configure('Segment.Toolbutton', background=p['surface'], foreground=p['text'],
                    bordercolor=p['surface'], lightcolor=p['surface'], darkcolor=p['surface'],
                    focuscolor=p['focus'], focusthickness=1, focussolid=True, relief='flat',
                    padding=SEGMENT_PAD, anchor='center', font=self.font)
        fills = [('selected', 'active', p['accent_hover']), ('selected', p['accent']),
                 ('pressed', p['pressed']), ('active', p['hover'])]
        s.map('Segment.Toolbutton', background=fills, lightcolor=fills, darkcolor=fills, bordercolor=fills,
              foreground=[('selected', p['on_accent'])], focuscolor=[('selected', p['on_accent'])],
              relief=[('selected', 'flat'), ('pressed', 'flat'), ('active', 'flat')])

        flat = [('pressed', p['window']), ('active', p['window']), ('disabled', p['window'])]
        s.configure('Link.TButton', background=p['window'], foreground=p['accent_text'],
                    bordercolor=p['window'], lightcolor=p['window'], darkcolor=p['window'],
                    focuscolor=p['focus'], focusthickness=1, focussolid=True, relief='flat',
                    padding=(2, 1), width=0, font=self.font)
        s.map('Link.TButton', background=flat, lightcolor=flat, darkcolor=flat, bordercolor=flat,
              font=[('active', self.link_font)], relief=[('pressed', 'flat')])

        self.status_label.configure(foreground=p[STATUS_ROLES[self._status[1]]])
        self._draw_drop_zone()

    # ------------------------------------------------------------ drop zone

    def _draw_drop_zone(self):
        p, z = self.palette, self.drop_zone
        z.delete('all')
        z.configure(bg=p['window'])
        hot = self._drag_over
        z.create_rectangle(1, 1, DROP_W - 1, DROP_H - 1, width=2 if hot else 1,
                           fill=p['drop_tint'] if hot else p['well'],
                           outline=p['accent'] if hot else p['border'],
                           dash=() if hot or self.has_image else (6, 4))
        cx, cy = DROP_W // 2, DROP_H // 2
        if not self.has_image:
            z.create_text(cx, cy - 10, text="Drop an image here", font=self.font, fill=p['text'])
            z.create_text(cx, cy + 12, text=f"or paste with {self.shortcut}V, or click to choose a file",
                          font=self.small_font, fill=p['muted'])
            return
        z.create_image(cx, cy, image=self.preview_img)
        if hot or self._hover:
            strip = 26
            z.create_rectangle(2, DROP_H - strip, DROP_W - 2, DROP_H - 2, width=0, fill=p['well'])
            z.create_line(2, DROP_H - strip, DROP_W - 2, DROP_H - strip, fill=p['border'])
            z.create_text(cx, DROP_H - strip // 2 - 1, font=self.small_font, fill=p['muted'],
                          text="Drop to replace" if hot else "Drop, paste, or click to replace")

    def _set_hover(self, hover):
        self._hover = hover
        self._draw_drop_zone()

    def _set_drag_over(self, over):
        self._drag_over = over
        self._draw_drop_zone()
        return COPY

    def _describe_drop_zone(self, event=None):
        # Tk 9.1 tells screen readers a canvas "is not accessible"; this one is a button.
        def describe():
            def call(command, *values):
                self.root.tk.call(f'::tk::accessible::{command}', self.drop_zone, *values)
            try:
                call('set_acc_role', 'Button')
                call('set_acc_name', 'Choose an image')
                call('set_acc_description', 'Drop an image here, paste one, or click to choose a file.')
                call('set_acc_help', '')
                if getattr(self, '_choose_command', None):
                    call('set_acc_action', self._choose_command)
            except tk.TclError:
                pass  # Tk before 9.1 has no accessibility layer
        self.root.after_idle(describe)

    # ------------------------------------------------------------ wiring (main.py)

    def bind_choose(self, callback):
        def release(event):
            if 0 <= event.x < DROP_W and 0 <= event.y < DROP_H:
                callback(event)
        self.drop_zone.bind('<ButtonRelease-1>', release)
        self._choose_command = self.root.register(lambda: callback(None))

    def bind_drop(self, callback):
        def drop(event):
            self._drag_over = False
            self._draw_drop_zone()
            callback(event)
            return COPY
        self.drop_zone.dnd_bind('<<Drop>>', drop)

    def bind_format_change(self, callback):
        for button in self.format_buttons:
            button.configure(command=lambda ext=button.cget('value'): callback(str(ext)))

    def _step_format(self, index, step):
        # Arrow keys move through the formats, like a native segmented control.
        button = self.format_buttons[(index + step) % len(self.format_buttons)]
        button.focus_set()
        button.invoke()
        return 'break'

    def _show_format(self):
        ext = self.format_var.get()
        label = self.labels.get(ext, '')
        self.save_button.configure(text=f"Save as {label}")
        self.copy_button.configure(text=f"Copy as {label}")
        self.suffix_label.configure(text=f".{ext}")

    def _name_edited(self, *args):
        if not self._setting_name:
            self.clear_status()  # a status about the old name is stale now

    def is_name_field(self, widget):
        return widget is self.name_entry

    def is_button(self, widget):
        return isinstance(widget, ttk.Button)

    # ------------------------------------------------------------ called by core.py

    def get_current_type(self):
        return self.format_var.get()

    def set_format(self, ext):
        self.format_var.set(ext)

    def get_filename_text(self):
        return self.name_var.get()

    def display_image(self, img):
        preview = img.copy()
        preview.thumbnail((DROP_W - 2 * PREVIEW_INSET, DROP_H - 2 * PREVIEW_INSET))
        self.preview_img = ImageTk.PhotoImage(preview)
        self.has_image = True
        for widget in (self.name_entry, self.copy_button, self.save_button):
            widget.state(['!disabled'])
        self._draw_drop_zone()

    def display_image_name(self, filename):
        self._setting_name = True
        self.name_var.set(os.path.splitext(filename)[0])
        self._setting_name = False

    def show_status(self, message, kind='info', busy=False, field=None, reveal=False):
        self._status = (message, kind, reveal)
        self.name_entry.state(['invalid' if field == 'name' else '!invalid'])
        if reveal:
            self.reveal_button.pack(side='left', padx=(ROW, 0))
        else:
            self.reveal_button.pack_forget()
        room = self.status_frame.winfo_width() - (self.reveal_button.winfo_reqwidth() + ROW if reveal else 0)
        self.status_label.configure(text=self._fit_status(message, room),
                                    foreground=self.palette[STATUS_ROLES[kind]])
        self.root.configure(cursor='watch' if busy else '')
        self.drop_zone.configure(cursor='watch' if busy else self.hand)
        if busy:
            self.root.update_idletasks()  # draw "Saving…" before the work blocks the loop

    def clear_status(self):
        if self.has_image:
            s = self.shortcut
            self.show_status(f"Saves to your Downloads folder · {s}S to save · {s}C to copy", 'hint')
        else:
            self.show_status("")

    def _fit_status(self, message, width):
        """Shorten quoted file names from the middle, longest first, until the message
        fits. Measured, not counted: one emoji or CJK glyph is several Latin ones wide."""
        names = re.findall(r"“([^”]*)”", message)
        keep = [len(name) for name in names]

        def build():
            out = message
            for name, k in zip(names, keep):
                short = name if k >= len(name) else f"{name[:k - k // 2]}…{name[len(name) - k // 2:]}"
                out = out.replace(f"“{name}”", f"“{short}”", 1)
            return out

        fitted = build()
        while width > 1 and self.font.measure(fitted) > width and max(keep, default=0) > 2:
            keep[keep.index(max(keep))] -= 1
            fitted = build()
        return fitted

    def split_drop_data(self, data):
        # Tk wraps paths containing spaces in braces and separates multiple files with spaces.
        return [path for path in self.root.tk.splitlist(data) if path]
