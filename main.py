import sys

from core import OUTPUT_FORMATS, REVEAL_LABEL, SHORTCUT_PREFIX, core
from gui import gui

# Tk names the macOS Command key "Command"; it doesn't exist on Windows or Linux.
MODIFIER = 'Command' if sys.platform == 'darwin' else 'Control'

class Main:
    def __init__(self):
        self.app_gui = gui(OUTPUT_FORMATS, SHORTCUT_PREFIX, REVEAL_LABEL)
        self.app_core = core(self.app_gui)
        g, c = self.app_gui, self.app_core

        g.bind_choose(c.browse_file)
        g.bind_drop(c.drop_file)
        g.bind_format_change(c.choose_format)
        g.save_button.configure(command=c.download_image)
        g.copy_button.configure(command=c.copy_image_to_clipboard)
        g.reveal_button.configure(command=c.reveal_last_save)

        # Keyboard paths for everything the mouse can do; Caps Lock sends the uppercase keysym.
        shortcuts = {
            'v': c.paste_image_from_clipboard,
            'o': c.browse_file,
            's': c.download_image,
            'c': self.copy_shortcut,
        }
        for key, action in shortcuts.items():
            for keysym in (key, key.upper()):
                g.root.bind(f'<{MODIFIER}-{keysym}>', action)
        for key in ('<Return>', '<KP_Enter>'):
            g.root.bind(key, self.press_return)

    def copy_shortcut(self, event):
        # In the name field, Copy copies the selected text, which the field has already done.
        if not self.app_gui.is_name_field(event.widget):
            self.app_core.copy_image_to_clipboard(event)

    def press_return(self, event):
        # Return presses the focused button, like Space does; anywhere else it saves.
        if self.app_gui.is_button(event.widget):
            event.widget.invoke()
        else:
            self.app_core.download_image(event)

    def run(self):
        self.app_gui.root.mainloop()

if __name__ == "__main__":
    app = Main()
    app.run()
