import json
import signal
from pathlib import Path
from tempfile import TemporaryDirectory

from waitress import create_server

from leadweave.demo import example
from leadweave.store import Store
from leadweave.web import app_for


def stop(_signal, _frame):
    raise KeyboardInterrupt


def main():
    signal.signal(signal.SIGTERM, stop)
    with TemporaryDirectory(prefix="leadweave-browser-") as root:
        store = Store(Path(root) / "test.sqlite")
        store.init()
        store.put_training(example())
        server = create_server(app_for(store), host="127.0.0.1", port=0, threads=3)
        try:
            print(json.dumps({"url": f"http://127.0.0.1:{server.effective_port}"}), flush=True)
            server.run()
        except KeyboardInterrupt:
            pass
        finally:
            server.close()


if __name__ == "__main__":
    main()
