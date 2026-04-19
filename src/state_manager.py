import os
import json
from datetime import datetime, timedelta

class StateManager:
    def __init__(self, file_path):
        self.file_path = file_path
        self._state = self._load()

    def _load(self):
        if os.path.exists(self.file_path):
            try:
                with open(self.file_path, 'r') as f:
                    return json.load(f)
            except:
                pass
        return {"last_run": None, "boot_count": 0}

    def _save(self):
        with open(self.file_path, 'w') as f:
            json.dump(self._state, f)

    def increment_boot(self):
        self._state["boot_count"] = self._state.get("boot_count", 0) + 1
        self._save()
        return self._state["boot_count"]

    def get_last_run(self, default_days_ago=1, formatted=False):
        val = self._state.get("last_run")

        if not val:
            val = (datetime.now() - timedelta(days=default_days_ago)).isoformat()

        if formatted:
            d = datetime.fromisoformat(val)
            return d.strftime("%d/%m/%Y %H:%M:%S")

        return val

    def update_last_run(self):
        self._state["last_run"] = (datetime.now().isoformat())
        self._save()