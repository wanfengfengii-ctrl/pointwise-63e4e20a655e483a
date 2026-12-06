import argparse
from pathlib import Path

from output.service import RadioService, serve


def main():
    parser = argparse.ArgumentParser(description="Community radio HTTP service")
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1",))
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--db", required=True, type=Path)
    args = parser.parse_args()
    with serve(RadioService(args.db), args.port) as server:
        original = server.RequestHandlerClass

        class ReadyHandler(original):
            def do_GET(self):
                if self.path == "/health":
                    self._send(200, {"status": "ready"})
                else:
                    self._send(404, {"error": "operation_not_found", "message": "operation_not_found"})

        server.RequestHandlerClass = ReadyHandler
        print(f"Listening on {args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
