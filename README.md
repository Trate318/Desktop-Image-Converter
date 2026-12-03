# Desktop Image Converter

A lightweight desktop application for converting images between different formats with a simple drag-and-drop interface.

## Features

- **Multiple Input Methods**: Drag & drop, file browser, or paste images directly
- **Format Support**: Convert between JPEG, PNG, and HEIC
- **Image Preview**: View your image before conversion
- **Save or Copy**: Save to your Downloads folder, or copy to the clipboard, in the format you pick
- **Sensible Defaults**: Remembers your format, and switches to PNG for images with transparency
- **Custom Naming**: Rename your files before saving
- **Light and Dark Mode**: Follows the macOS appearance setting
- **Keyboard Friendly**: Every action has a shortcut, and every control is reachable with Tab

## Supported Formats

- **Input**: JPEG, JPG, PNG, HEIC, HEIF
- **Output**: JPEG (.jpg), PNG (.png), HEIC (.heic)

## Usage

1. Load an image using one of these methods:
   - **Drag & Drop**: Drag an image file onto the drop area
   - **Click to Browse**: Click the drop area to open a file browser
   - **Paste**: Paste an image from your clipboard

2. Edit the filename (optional)

3. Pick a format: JPEG, PNG, or HEIC

4. Choose an action:
   - **Save as …**: Save the converted image to your Downloads folder, then use **Show in Finder** to find it
   - **Copy as …**: Copy the converted image to your clipboard

## Keyboard Shortcuts

| Action | macOS | Windows / Linux |
|---|---|---|
| Choose a file | ⌘O | Ctrl+O |
| Paste an image | ⌘V | Ctrl+V |
| Save | ⌘S or Return | Ctrl+S or Enter |
| Copy the converted image | ⌘C | Ctrl+C |
| Change format | ← → on the format buttons | ← → on the format buttons |

## Running from Source

Tested with Python 3.13 and Tk 9.1. On macOS, use Homebrew's Python (`brew install python-tk@3.13`); the Tk that comes with Apple's Command Line Tools Python draws blank windows.

```sh
python3 -m pip install -r requirements.txt
python3 main.py
```

## Building the Mac App

```sh
./build.sh
```

The script creates a `.venv`, installs the pinned packages, runs the tests, and builds `dist/Image Converter.app` with PyInstaller. Drag the app to Applications to install it.

The app runs on the Mac it was built on, and on others with the same chip and macOS version or newer: Homebrew's Python targets the macOS it was installed on. It isn't signed with an Apple Developer ID or notarized, so macOS blocks a downloaded copy the first time. Open it once, then go to System Settings → Privacy & Security and click Open Anyway.

## How It Works

- **main.py**: Initializes the application and connects the GUI with core functionality
- **gui.py**: Handles all visual elements, window creation, and widget positioning
- **core.py**: Manages image processing, file operations, and format conversion

## Notes

- Converted images are saved to your Downloads folder and never overwrite an existing file
- On macOS, Copy puts the converted file itself on the clipboard, named after the Name field. Browsers, chat apps, Mail, and Finder paste that file (for example `Beach day.jpg`), and apps that only paste plain images get its pixels. The file waits in `~/Library/Caches/Image Converter/Clipboard` and is replaced by the next copy
- On Windows and Linux, Copy puts the converted pixels on the clipboard, so apps paste them in their own format
- Run the tests with `python -m unittest discover tests`