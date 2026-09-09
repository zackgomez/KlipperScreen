import logging
import os

import gi

gi.require_version("Gtk", "3.0")


class KlippyFiles:
    def __init__(self, screen):
        self._screen = screen
        self.callbacks = []
        self.files = {}
        self.directories = []
        self.gcodes_path = None

    def reinit(self):
        self.callbacks.clear()
        self.files.clear()
        self.directories.clear()
        self.gcodes_path = None

    def set_gcodes_path(self):
        virtual_sdcard = self._screen.printer.get_config_section("virtual_sdcard")
        if virtual_sdcard and "path" in virtual_sdcard:
            self.gcodes_path = os.path.expanduser(virtual_sdcard["path"])
        logging.info(f"Gcodes path: {self.gcodes_path}")

    def _callback(self, result, method, params):
        if "error" in result:
            logging.debug(result["error"])
            return
        if method == "server.files.metadata":
            self.store_metadata(params["filename"], result["result"])
            self._screen.process_update("notify_metadata_update", params)
            self.run_callbacks(
                "modify_file", {"action": "modify_file", "item": self.files[params["filename"]]}
            )

    def store_metadata(self, filename, metadata):
        entry = self.files.setdefault(filename, {})
        entry.update(metadata)
        entry.setdefault("path", filename)
        if "thumbnails" in entry:
            entry["thumbnails"].sort(key=lambda y: y["size"], reverse=True)

    def ingest_directory(self, directory, files):
        # An extended listing carries each parsed gcode's metadata inline
        rel_dir = directory[len("gcodes/") :] if directory.startswith("gcodes/") else ""
        for item in files:
            if self.is_gcode(item["filename"]) and "slicer" in item:
                self.store_metadata(os.path.join(rel_dir, item["filename"]), item)

    def add_file(self, item):
        if "path" not in item:
            logging.info(f"Error adding item, unknown path: {item}")
            return
        self.files[item["path"]] = item
        self.request_metadata(item["path"])

    def remove_file(self, filename):
        if filename in self.files:
            self.files.pop(filename)

    def add_callback(self, callback):
        self.callbacks.append(callback)

    def remove_callback(self, callback):
        if callback in self.callbacks:
            self.callbacks.remove(callback)
            return
        logging.info(f"callback not found {callback}")

    def process_update(self, data):
        if (
            "item" in data
            and data["item"]["root"] != "gcodes"
            or data["action"].endswith("file")
            and not self.is_gcode(data["item"]["path"])
        ):
            return
        if data["action"] == "create_file":
            self.add_file(data["item"])
        elif data["action"] == "delete_file":
            self.remove_file(data["item"]["path"])
        elif data["action"] == "modify_file":
            self.request_metadata(data["item"]["path"])
        elif data["action"] == "move_file":
            self.files[data["item"]["path"]] = self.files.pop(data["source_item"]["path"])
            self.files[data["item"]["path"]].update(data["item"])
        self.run_callbacks(data["action"], data)

    @staticmethod
    def is_gcode(path):
        return os.path.splitext(path)[1] in {".gcode", ".gco", ".g"}

    def file_metadata_exists(self, filename):
        return filename in self.files and "slicer" in self.files[filename]

    def get_thumbnail_location(self, filename, small=False):
        # Path relative to the gcodes root, as Moonraker serves it
        thumbs = self.files[filename]["thumbnails"]
        thumb = thumbs[1] if small and len(thumbs) > 1 else thumbs[0]
        return os.path.join(os.path.dirname(filename), thumb["relative_path"])

    def has_thumbnail(self, filename):
        return filename in self.files and "thumbnails" in self.files[filename]

    def request_metadata(self, filename):
        if self.is_gcode(filename):
            self._screen._ws.api.get_file_metadata(filename, self._callback)
        else:
            logging.info("Not a gcode")

    def run_callbacks(self, action, item):
        for cb in self.callbacks:
            cb(action, item)

    def get_file_info(self, path):
        if path not in self.files:
            logging.info(f"Metadata not found {path}")
            self.request_metadata(path)
            return {}
        return self.files[path]
