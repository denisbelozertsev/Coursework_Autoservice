"""Локальный запуск учебной системы."""
import argparse
from pathlib import Path

from autoservice.server import serve
from autoservice.service import Workshop
from autoservice.storage import Database


def main():
    parser=argparse.ArgumentParser(description="Локальная информационная система автосервиса")
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--db",type=Path,default=Path(__file__).resolve().parent/"data"/"autoservice.sqlite3")
    args=parser.parse_args()
    db=Database(args.db)
    db.initialize()
    with serve(Workshop(db),"127.0.0.1",args.port) as server:
        print(f"Автосервис: http://127.0.0.1:{server.server_port}",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nСервер остановлен.")


if __name__=="__main__":
    main()
